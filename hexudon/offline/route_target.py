"""Search a recorded patrol's route and validate the remaining match before saving."""

import argparse
import json
import random
import time
from itertools import chain, combinations
from pathlib import Path

from ..model import AgentState, DayState, MatchConfig
from ..planner_contest.engine import make_context
from ..planner_contest.detours import _anchors
from ..simulator import run_day
from .replay_q import _insert_shop, _shorten_tour, _timed_walks, verify_reference


def quick_orders(ctx, start, end, count, eligible, groups, seed_order, seconds):
    """Destroy and rebuild a shop subset while retaining the mandatory brands."""
    table = ctx.dist_step
    size = count - len({start, end} & eligible)
    cells = sorted(eligible - {start, end})
    if not 0 <= size <= len(cells):
        return
    seed = [c for c in dict.fromkeys(seed_order) if c in cells][:size]
    rng = random.Random(start * 104729 + end)
    seen = set()
    best, best_cost = seed, float("inf")
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        route = list(best)
        for _ in range(rng.randint(1, max(1, len(route) // 3))):
            if route:
                route.pop(rng.randrange(len(route)))
        missing = [g for g in groups if not g.intersection([start, end, *route])]
        while len(route) < size:
            choices = [c for c in cells if c not in route and (not missing or c in missing[0])]
            if not choices:
                break
            options = sorted((_insert_shop(route, c, start, end, table), c) for c in choices)
            shortlist = options[:3] if rng.random() < .18 else options[:1]
            (_, route), cell = rng.choice(shortlist)
            missing = [g for g in missing if cell not in g]
        if len(route) != size or missing:
            best = []
            continue
        route = _shorten_tour(route, start, end, table)
        order = (start, *route, end)
        cost = sum(table.cost(a, b) for a, b in zip(order, order[1:]))
        if cost < best_cost:
            best, best_cost = route, cost
        if cost <= ctx.steps and order not in seen:
            seen.add(order)
            yield order


def route_orders(ctx, start, end, count, required, seconds, eligible=None, brand_groups=()):
    """Shortest fixed-end path through a given number of shops, with subtour cuts."""
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import csr_matrix

    shop_cells = set(ctx.spot_cells) if eligible is None else eligible
    table = ctx.dist_step
    shops = [s for s in ctx.spot_cells if s in shop_cells and s not in (start, end)
             and table.cost(start, s) + table.cost(s, end) <= ctx.steps]
    nodes = [start, *shops, end]
    middle = count - len({start, end} & shop_cells)
    if not 0 <= middle <= len(shops) or not set(required).issubset(nodes):
        return
    edges = list(combinations(range(len(nodes)), 2))
    m = len(edges)
    size = m + len(shops)
    rows = np.zeros((len(nodes) + 1, size))
    objective = np.zeros(size)
    w = ctx.step_cost_of
    for i, (a, b) in enumerate(edges):
        rows[a, i] = rows[b, i] = 1
        objective[i] = table.cost(nodes[a], nodes[b]) + (w[nodes[b]] - w[nodes[a]]) / 2
    lower = np.zeros(size)
    for i, cell in enumerate(shops):
        rows[i + 1, m + i] = -2
        rows[-1, m + i] = 1
        if cell in required:
            lower[m + i] = 1
    rhs = np.zeros(len(nodes) + 1)
    rhs[0] = rhs[-2] = 1
    rhs[-1] = middle
    constraints = [LinearConstraint(csr_matrix(rows), rhs, rhs)]
    for group in brand_groups:
        if start in group or end in group:
            continue
        row = np.zeros(size)
        for i, cell in enumerate(shops):
            if cell in group:
                row[m + i] = 1
        if not row.any():
            return
        constraints.append(LinearConstraint(csr_matrix([row]), 1, np.inf))
    deadline = time.monotonic() + seconds
    while (remaining := deadline - time.monotonic()) > .01:
        result = milp(objective, integrality=np.ones(size), bounds=Bounds(lower, 1),
                      constraints=constraints, options={"time_limit": remaining})
        if result.x is None:
            return
        dual = getattr(result, "mip_dual_bound", None)
        if dual is not None and dual + (w[start] - w[end]) / 2 > ctx.steps + 1e-5:
            return
        neighbors = [set() for _ in nodes]
        used = []
        for k, (a, b) in enumerate(edges):
            if result.x[k] > .5:
                neighbors[a].add(b)
                neighbors[b].add(a)
                used.append(k)
        route = [0]
        while route[-1] != len(nodes) - 1:
            route.append(next(v for v in neighbors[route[-1]] if v not in route))
        unseen = {i for i, ns in enumerate(neighbors) if ns}.difference(route)
        if not unseen:
            yield [nodes[i] for i in route]
            # Also try equal-length routes with different tanker encounters.
            cut = np.zeros(size)
            cut[used] = 1
            constraints.append(LinearConstraint(csr_matrix([cut]), -np.inf, len(used) - 1))
        while unseen:
            stack = [unseen.pop()]
            component = set(stack)
            while stack:
                more = neighbors[stack.pop()] & unseen
                unseen.difference_update(more)
                component.update(more)
                stack.extend(more)
            cut = [int(a in component and b in component) for a, b in edges] + [0] * len(shops)
            constraints.append(LinearConstraint(csr_matrix([cut]), -np.inf, len(component) - 1))


def timed_paths(ctx, order, tanker_ticks):
    walk, elapsed = [], 0
    for src, dst in zip(order, order[1:]):
        for cell in ctx.dist_step.path(src, dst):
            elapsed += ctx.step_cost_of[src]
            walk.append(ctx.config.dir_index[src][cell])
            src = cell
    if elapsed <= ctx.steps:
        yield from _timed_walks(ctx, walk, order[0], 0, ctx.steps - elapsed, tanker_ticks)


def target(reference, day, patrol, gain=1, seconds=2, next_gain=0, bridge=False, heuristic_only=False):
    cfg = MatchConfig.from_json(reference["config"])
    rows, kinds = reference["days"], reference["roles"]
    stocks = [s.stocks for s in cfg.spots]
    states = [DayState(i, [AgentState(*v) for v in zip(kinds, r["start_pos"], r["start_fuel"])],
                       {int(c): v for c, v in r["roads"].items()}) for i, r in enumerate(rows)]
    ctx = make_context(cfg, day, states[day].agents, states[day].road_status, stocks, set())
    if patrol not in ctx.patrols:
        raise ValueError("The selected agent must be a patrol")
    seed = rows[day]
    trace = []
    old = run_day(cfg, ctx.steps, ctx.agents, seed["plan"], stocks, ctx.road_status, trace=trace, strict_fuel=True)
    if not old.ok:
        raise ValueError("Invalid starting plan")
    # A serving contributes to the team only if the other fixed patrols
    # leave stock at that shop, regardless of collection order.
    peer_visits = [set() for _ in cfg.spots]
    for _, positions, _ in trace[1:]:
        for aid in ctx.patrols:
            spot = cfg.spot_index_at.get(positions[aid])
            if aid != patrol and spot is not None:
                peer_visits[spot].add(aid)
    peer_total = sum(min(n, len(peers)) for n, peers in zip(stocks, peer_visits))
    eligible = {s.pos for s, peers in zip(cfg.spots, peer_visits) if len(peers) < s.stocks}
    count = old.servings - peer_total + gain
    others = {s.brand for s, peers in zip(cfg.spots, peer_visits) if s.stocks and peers}
    required = {cfg.spots[indices[0]].pos for brand, indices in cfg.spots_by_brand.items()
                if brand in old.brands - others and len(indices) == 1}
    groups = [{cfg.spots[i].pos for i in indices} for brand, indices in cfg.spots_by_brand.items()
              if brand in old.brands - others and len(indices) > 1]
    seed_order = [cfg.spots[s].pos for _, aid, s in old.collections if aid == patrol]
    tanker_ticks = {}
    for t, positions, _ in trace[1:]:
        for tanker in ctx.cars:
            tanker_ticks.setdefault(positions[tanker], []).append(t)

    # Reconnect to a peer's recorded route on the next morning. Arriving
    # at the same token boundary also preserves the timing of later fills.
    next_ctx = None
    anchors = {}
    if bridge and ctx.days_left:
        following = states[day + 1]
        next_ctx = make_context(cfg, day + 1, following.agents, following.road_status, stocks, set())
        for aid in ctx.patrols:
            anchors[aid] = _anchors(next_ctx, aid, rows[day + 1]["plan"][aid])

    def reconnect(src, row):
        for aid, stops in anchors.items():
            for index, tick, dest in stops:
                duration = next_ctx.dist_step.cost(src, dest)
                if duration > tick:
                    continue
                cells = [src, *next_ctx.dist_step.path(src, dest)]
                prefix = [cfg.dir_index[a][b] for a, b in zip(cells, cells[1:])]
                if duration < tick:
                    prefix.append(duration - tick)
                candidate = row["plan"].copy()
                candidate[patrol] = prefix + row["plan"][aid][index:]
                yield candidate

    def finish(d, agents, plans):
        if d == len(rows):
            return []
        row = rows[d]
        for plan in plans:
            out = run_day(cfg, cfg.steps_of_day(d), agents, plan, stocks, states[d].road_status, strict_fuel=True)
            extra = {day: gain, day + 1: next_gain}.get(d, 0)
            if (not out.ok or out.servings < row["servings"] + extra
                    or not out.brands.issuperset(row["brands"])):
                continue
            updates = dict(plan=plan, servings=out.servings, brands=sorted(out.brands),
                           start_pos=[a.pos for a in agents], start_fuel=[a.fuel for a in agents],
                           end_pos=out.end_pos, end_fuel=out.end_fuel)
            if d + 1 == len(rows):
                return [updates]
            following = rows[d + 1]
            next_agents = [AgentState(*v) for v in zip(kinds, out.end_pos, out.end_fuel)]
            choices = []
            for peer in dict.fromkeys([patrol, *ctx.patrols]):
                if out.end_pos[patrol] != following["start_pos"][peer]:
                    continue
                next_plan = following["plan"].copy()
                next_plan[patrol] = following["plan"][peer]
                if next_plan not in choices:
                    choices.append(next_plan)
            tail = finish(d + 1, next_agents, choices)
            if tail is None and next_ctx is not None and d == day:
                tail = finish(d + 1, next_agents, reconnect(out.end_pos[patrol], following))
            if tail is not None:
                return [updates, *tail]
        return None

    ends = ([seed["end_pos"][a] for a in [patrol, *ctx.patrols]] if ctx.days_left
            else [seed["end_pos"][patrol], *ctx.spot_cells])
    if next_ctx is not None:
        ends.extend(cell for stops in anchors.values() for _, _, cell in stops[:5] if cell in eligible)
        ends.extend(s for s in ctx.spot_cells if s in eligible)
    for end in dict.fromkeys(ends):
        start = ctx.agents[patrol].pos
        quick = quick_orders(ctx, start, end, count, eligible, groups + [{c} for c in sorted(required)],
                             seed_order, seconds if heuristic_only else min(.75, seconds / 3))
        exact = () if heuristic_only else route_orders(ctx, start, end, count, required, seconds, eligible, groups)
        for order in chain(quick, exact):
            plans = []
            for sequence in timed_paths(ctx, order, tanker_ticks):
                plan = seed["plan"].copy()
                plan[patrol] = sequence
                plans.append(plan)
            updates = finish(day, ctx.agents, plans)
            if updates:
                rebuilt = [dict(row, **update) for row, update in zip(rows[day:], updates)]
                verify_reference(cfg, states, dict(reference, days=rows[:day] + rebuilt))
                rows[day:] = rebuilt
                return True
    return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--day", type=int, required=True, help="Day number starting at one")
    parser.add_argument("--patrol", type=int, required=True, help="Zero-based agent ID")
    parser.add_argument("--gain", type=int, default=1)
    parser.add_argument("--next-gain", type=int, default=0,
                        help="Minimum additional team servings required on the following day")
    parser.add_argument("--bridge", action="store_true", help="Try other overnight shops and rejoin a morning route")
    parser.add_argument("--heuristic-only", action="store_true", help="Use randomized route repair without SciPy")
    parser.add_argument("--seconds", type=float, default=2., help="Solver seconds per terminal cell")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    data = json.loads(args.reference.read_bytes())
    if not (1 <= args.day <= len(data["days"]) and min(args.gain, args.next_gain) >= 0
            and args.gain + args.next_gain > 0 and args.seconds > 0
            and (not args.next_gain or args.day < len(data["days"]))):
        parser.error("Invalid day, gain or time budget")
    if target(data, args.day - 1, args.patrol, args.gain, args.seconds, args.next_gain, args.bridge,
              args.heuristic_only):
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / args.reference.name).write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        print([r["servings"] for r in data["days"]])
    else:
        print("No verified improvement")
