"""Jointly cover daily brands with stock-rich patrol routes and verify the later days."""

from itertools import permutations, product

from ..model import AgentState, DayState, MatchConfig
from ..planner_contest.engine import make_context
from ..simulator import run_day
from .replay_q import verify_reference
from .route_target import quick_orders, timed_paths


def improve_team(reference, day, gain=1, seconds=.18):
    cfg = MatchConfig.from_json(reference["config"])
    kinds, rows = reference["roles"], reference["days"]
    stocks = [s.stocks for s in cfg.spots]
    states = [DayState(d, [AgentState(*v) for v in zip(kinds, r["start_pos"], r["start_fuel"])],
                       {int(c): v for c, v in r["roads"].items()}) for d, r in enumerate(rows)]
    state = states[day]
    ctx = make_context(cfg, day, state.agents, state.road_status, stocks, set())
    if min(stocks, default=0) < len(ctx.patrols):
        return False
    row = rows[day]
    trace = []
    old = run_day(cfg, ctx.steps, state.agents, row["plan"], stocks, state.road_status, trace=trace, strict_fuel=True)
    if not old.ok:
        raise ValueError("Invalid starting reference")
    ticks = {}
    for t, positions, _ in trace[1:]:
        for aid in ctx.cars:
            ticks.setdefault(positions[aid], []).append(t)
    bits = {b: 1 << i for i, b in enumerate(row["brands"])}
    required = sum(bits.values())
    eligible = set(ctx.spot_cells)
    pools = {}
    for aid in ctx.patrols:
        src = row["start_pos"][aid]
        seed = [cfg.spots[s].pos for _, a, s in old.collections if a == aid]
        for peer in ctx.patrols:
            end = row["end_pos"][peer]
            if (aid, end) in pools:
                continue
            options = pools[aid, end] = {}

            def admit(path):
                trial = list(row["plan"])
                trial[aid] = path
                result = run_day(cfg, ctx.steps, state.agents, trial, stocks, state.road_status, strict_fuel=True)
                if not result.ok or result.end_pos[aid] != end:
                    return
                shops = [cfg.spots[s] for _, a, s in result.collections if a == aid]
                mask = sum({bits[s.brand] for s in shops if s.brand in bits})
                candidate = len(shops), result.end_fuel[aid], path
                if mask not in options or candidate[:2] > options[mask][:2]:
                    options[mask] = candidate

            if end == row["end_pos"][aid]:
                admit(row["plan"][aid])
            for count in range(len(seed) + 3, max(0, len(seed) - 2), -1):
                for order in quick_orders(ctx, src, end, count, eligible, [], seed, seconds):
                    for path in timed_paths(ctx, order, ticks):
                        admit(path)

    for assignment in permutations(ctx.patrols):
        candidates = [pools[aid, row["end_pos"][peer]] for aid, peer in zip(ctx.patrols, assignment)]
        target = old.servings + gain
        feasible = []
        for selection in product(*(options.items() for options in candidates)):
            servings = sum(value[0] for _, value in selection)
            if servings < target:
                continue
            mask = 0
            for covered, _ in selection:
                mask |= covered
            if mask == required:
                feasible.append((servings, sum(value[1] for _, value in selection), selection))
        for _, _, selection in sorted(feasible, key=lambda item: item[:2], reverse=True):
            agents = state.agents
            updates = []
            for d in range(day, len(rows)):
                current = rows[d]
                plan = list(current["plan"])
                for i, (aid, peer) in enumerate(zip(ctx.patrols, assignment)):
                    plan[aid] = selection[i][1][2] if d == day else current["plan"][peer]
                out = run_day(cfg, cfg.steps_of_day(d), agents, plan, stocks, states[d].road_status, strict_fuel=True)
                if (not out.ok or not out.brands.issuperset(current["brands"])
                        or out.servings < (target if d == day else current["servings"])):
                    break
                updates.append(dict(current, plan=plan, servings=out.servings, brands=sorted(out.brands),
                                    start_pos=[a.pos for a in agents], start_fuel=[a.fuel for a in agents],
                                    end_pos=out.end_pos, end_fuel=out.end_fuel))
                agents = [AgentState(*v) for v in zip(kinds, out.end_pos, out.end_fuel)]
            else:
                verify_reference(cfg, states, dict(reference, days=rows[:day] + updates))
                rows[day:] = updates
                return True
    return False
