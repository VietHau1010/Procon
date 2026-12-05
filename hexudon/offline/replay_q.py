"""Measure contest Q polishing against every accepted day of a recorded match."""

import argparse
import json
import random
from bisect import bisect_left
from itertools import chain, combinations
from pathlib import Path

from ..model import AgentState, DayState, MatchConfig
from ..planner_contest.decoder import Decoded
from ..planner_contest.detours import _anchors, _suffixes, improve_between_stops, improve_detours, improve_final_team
from ..planner_contest.lookahead import parking_candidates
from ..planner_contest.engine import make_context
from ..planner_contest.objective import score_day
from ..planner_contest.strategy import MatchStrategist
from ..simulator import run_day


def _shorten_tour(route, start, end, table):
    """Directed 2-opt and one/two-shop relocation with fixed terminals."""
    def cost(a, b):
        return table.dist[a][b] if b is not None else 0

    while True:
        cells = [start, *route, end]
        n = len(route)
        delta = 0
        winner = None
        for i in range(1, n + 1):
            prev, first = cells[i - 1:i + 1]
            reversed_cost = 0
            for j in range(i + 1, n + 1):
                last, after = cells[j:j + 2]
                reversed_cost += cost(last, cells[j - 1]) - cost(cells[j - 1], last)
                change = (reversed_cost + cost(prev, last) + cost(first, after)
                          - cost(prev, first) - cost(last, after))
                if change < delta:
                    winner = cells[1:i] + cells[i:j + 1][::-1] + cells[j + 1:-1]
                    delta = change
            for j in range(i, min(n, i + 1) + 1):
                last, after = cells[j:j + 2]
                removed = cost(prev, after) - cost(prev, first) - cost(last, after)
                for k in range(n + 1):
                    if i - 1 <= k <= j:
                        continue
                    a, b = cells[k:k + 2]
                    change = removed + cost(a, first) + cost(last, b) - cost(a, b)
                    if change < delta:
                        piece = cells[i:j + 1]
                        rest = cells[1:i] + cells[j + 1:-1]
                        at = k if k < i else k - len(piece)
                        winner = rest[:at] + piece + rest[at:]
                        delta = change
        if winner is None:
            return route
        route = winner


def _timed_walks(ctx, walk, start, begin, slack, tanker_ticks):
    """Spend spare steps at an actual tanker encounter or at the endpoint."""
    yield walk + ([-slack] if slack else [])
    if not slack:
        return
    if begin == 0 and start in ctx.config.spot_index_at and walk:
        yield [-1] + walk + ([1 - slack] if slack > 1 else [])
    tick = begin
    cell = start
    for i, direction in enumerate(walk):
        times = tanker_ticks.get(cell, ())
        index = bisect_left(times, tick + 1)
        if index < len(times):
            wait = times[index] - tick
            if wait <= slack:
                yield walk[:i] + [-wait] + walk[i:] + ([wait - slack] if wait < slack else [])
        tick += ctx.step_cost_of[cell]
        cell = ctx.config.neighbors[cell][direction]


def _tour_variants(order, start, end, table, restarts, rng):
    route = _shorten_tour(order, start, end, table)
    yield route
    seen = {tuple(route)}
    if len(route) < 5:
        return
    for _ in range(restarts):
        a, b, c, d = sorted(rng.sample(range(len(route) + 1), 4))
        perturbed = route[:a] + route[c:d] + route[b:c] + route[a:b] + route[d:]
        route = _shorten_tour(perturbed, start, end, table)
        key = tuple(route)
        if key not in seen:
            seen.add(key)
            yield route


def _insert_shop(order, shop, start, end, table):
    def change(i):
        prev = order[i - 1] if i else start
        after = order[i] if i < len(order) else end
        delta = table.cost(prev, shop)
        if after is not None:
            delta += table.cost(shop, after) - table.cost(prev, after)
        return delta
    at = min(range(len(order) + 1), key=change)
    return change(at), order[:at] + [shop] + order[at:]


def _visit_candidates(order, shops, start, end, table, exchanges):
    singles = sorted((_insert_shop(order, s, start, end, table), s) for s in shops)
    yield from (trial for (_, trial), _ in singles)
    if not exchanges or len(shops) < 2:
        return
    def saving(i):
        prev = order[i - 1] if i else start
        after = order[i + 1] if i + 1 < len(order) else end
        cost = table.cost(prev, order[i])
        if after is not None:
            cost += table.cost(order[i], after) - table.cost(prev, after)
        return cost
    for drop in sorted(range(len(order)), key=saving, reverse=True)[:exchanges]:
        reduced = order[:drop] + order[drop + 1:]
        for (_, one), first in sorted((_insert_shop(reduced, s, start, end, table), s)
                                     for s in shops)[:exchanges]:
            for _, two in sorted(_insert_shop(one, s, start, end, table)
                                 for s in shops if s != first)[:exchanges]:
                yield two


def _reorder_visits(ctx, best, floor, restarts, exchanges):
    """Insert shops between refuelling stops and reorder the visits by travel time."""
    for aid in ctx.patrols:
        rng = random.Random(100 * ctx.day + aid)
        seed = best
        trace = []
        run_day(ctx.config, ctx.steps, ctx.agents, seed.plan, ctx.stocks,
                ctx.road_status, trace=trace, strict_fuel=True)
        seq = seed.plan[aid]
        tanker_ticks = {}
        for t, pos, _ in trace[1:]:
            for tanker in ctx.cars:
                tanker_ticks.setdefault(pos[tanker], []).append(t)
        ticks = {0: 0}
        tick = 0
        for i, action in enumerate(seq, 1):
            tick += -action if action < 0 else ctx.step_cost_of[trace[tick][1][aid]]
            ticks[tick] = i
        breaks = [0] + [t for t in ticks if 0 < t < ctx.steps
                         and trace[t][2][aid] > trace[t - 1][2][aid]] + [ctx.steps]
        collected = [(t, s) for t, a, s in seed.result.collections if a == aid]
        seen = {s for _, s in collected}
        extra = [ctx.spot_cells[s] for s, n in enumerate(seed.result.stocks_left) if n and s not in seen]
        for begin, finish in combinations(breaks, 2):
            start = trace[begin][1][aid]
            end = trace[finish][1][aid] if ctx.days_left or finish < ctx.steps else None
            table = ctx.dist_step
            if not table.has(start):
                continue
            visits = [ctx.spot_cells[s] for t, s in collected if begin < t <= finish
                      and ctx.spot_cells[s] not in (start, end)]
            order = _shorten_tour(visits, start, end, table)
            shops = [s for s in extra if s not in (start, end)]
            for trial in _visit_candidates(order, shops, start, end, table, exchanges):
                proposals = _tour_variants(trial, start, end, table, restarts, rng)
                for route in proposals:
                    best = _try_walk(ctx, aid, seed, best, floor, route, start, end, begin,
                                     finish, ticks, tanker_ticks)
    return best


def _try_walk(ctx, aid, seed, best, floor, route, start, end, begin, finish, ticks, tanker_ticks):
    seq = seed.plan[aid]
    table = ctx.dist_step
    if end is not None:
        route = route + [end]
    walk = []
    cell = start
    spent = 0
    for dest in route:
        spent += table.cost(cell, dest)
        if spent > finish - begin:
            return best
        for nxt in table.path(cell, dest):
            walk.append(ctx.config.dir_index[cell][nxt])
            cell = nxt
    for timed in _timed_walks(ctx, walk, start, begin, finish - begin - spent, tanker_ticks):
        plan = list(seed.plan)
        plan[aid] = seq[:ticks[begin]] + timed + seq[ticks[finish]:]
        result = run_day(ctx.config, ctx.steps, ctx.agents, plan, ctx.stocks,
                         ctx.road_status, strict_fuel=True)
        if (result.ok and result.servings > best.result.servings
                and best.result.brands <= result.brands
                and all(f >= lim for f, lim in zip(result.end_fuel, floor))):
            best = Decoded(plan, result, score_day(ctx, result))
    return best


def _morning_paths(ctx, src, dest, tick, pickups, extras):
    for leg in ctx.book.options(src, dest):
        if leg.steps <= tick:
            yield leg.steps, leg.path
    ordered = [cell for t, cell in pickups if t <= tick and cell not in (src, dest)]
    if len(ordered) > 8:
        return
    table = ctx.dist_step
    for extra in extras:
        if table.cost(src, extra) + table.cost(extra, dest) > tick:
            continue
        _, route = _insert_shop(ordered, extra, src, dest, table) if extra not in (src, dest) else (0, ordered)
        route = _shorten_tour(route, src, dest, table)
        cells = [src, *route, dest]
        legs = list(zip(cells, cells[1:]))
        duration = sum(table.cost(a, b) for a, b in legs)
        if duration <= tick:
            yield duration, list(chain.from_iterable(table.path(a, b) for a, b in legs))


def _refill_before_parking(ctx, best):
    """Use gaps in the tanker's schedule to carry extra fuel into tomorrow."""
    if not ctx.days_left or len(ctx.cars) != 1:
        return best
    tanker, = ctx.cars
    limit = ctx.config.fuel_limits
    trace = []
    run_day(ctx.config, ctx.steps, ctx.agents, best.plan, ctx.stocks, ctx.road_status, trace=trace)
    seq = best.plan[tanker]
    ticks = [0]
    for token in seq:
        t = ticks[-1]
        ticks.append(t + (-token if token < 0 else ctx.step_cost_of[trace[t][1][tanker]]))
    protected = {0, len(seq)}
    last_refuel = dict.fromkeys(ctx.patrols, 0)
    for t, pos, fuel in trace[1:]:
        for aid in ctx.patrols:
            if (pos[aid] == pos[tanker] and fuel[aid] == limit
                    and (trace[t-1][2][aid] < limit or pos[aid] != trace[t-1][1][aid])):
                i = bisect_left(ticks, t)
                protected.add(i)
                if ticks[i] != t:
                    protected.add(i - 1)
                last_refuel[aid] = t
    original = best
    table = ctx.dist_step
    fixed = sorted(protected)
    for i, j in zip(fixed, fixed[1:]):
        begin, finish = ticks[i], ticks[j]
        src, dst = trace[begin][1][tanker], trace[finish][1][tanker]
        table.add_source(src)
        table.add_source(dst)
        meetings = {}
        for t, pos, fuel in trace[begin + 1:finish + 1]:
            for aid in ctx.patrols:
                mid = pos[aid]
                if t <= last_refuel[aid] or fuel[aid] >= limit:
                    continue
                outward = table.cost(src, mid)
                # Reverse a shortest path. All edges charge the source cell.
                back = table.cost(dst, mid) + ctx.step_cost_of[mid] - ctx.step_cost_of[dst]
                if outward <= t - begin and back <= finish - t:
                    meetings[aid, mid] = (limit - fuel[aid], t, mid, outward, back)
        for _, t, mid, outward, back in sorted(meetings.values(), reverse=True)[:32]:
            cells = [src, *table.path(src, mid)]
            part = [ctx.config.dir_index[a][b] for a, b in zip(cells, cells[1:])]
            if outward < t - begin:
                part.append(outward - (t - begin))
            cells = [dst, *table.path(dst, mid)][::-1]
            part.extend(ctx.config.dir_index[a][b] for a, b in zip(cells, cells[1:]))
            if back < finish - t:
                part.append(back - (finish - t))
            plan = list(original.plan)
            plan[tanker] = seq[:i] + part + seq[j:]
            r = run_day(ctx.config, ctx.steps, ctx.agents, plan, ctx.stocks, ctx.road_status, strict_fuel=True)
            if (r.ok and r.end_pos == original.result.end_pos and r.servings == original.result.servings
                    and r.brands == original.result.brands
                    and sum(r.end_fuel) > sum(best.result.end_fuel)
                    and all(f >= prev for f, prev in zip(r.end_fuel, original.result.end_fuel))):
                best = Decoded(plan, r, score_day(ctx, r))
    return best


def _overnight_walks(ctx, today, aid, trace, targets):
    """Use time after the last portion or refill to approach a morning shop."""
    seq = today.plan[aid]
    last_pickup = max((t for t, a, _ in today.result.collections if a == aid), default=0)
    last_refill = max((t for t, _, fuel in trace[1:] if fuel[aid] > trace[t-1][2][aid]), default=0)
    stops = _anchors(ctx, aid, seq)
    starts = {next((s for s in stops if cutoff <= s[1] < ctx.steps), None)
              for cutoff in (last_pickup, max(last_pickup, last_refill))}
    for stop in sorted(s for s in starts if s):
        index, tick, src = stop
        ctx.dist_step.add_source(src)
        for target in targets:
            cell, elapsed = src, tick
            actions = list(seq[:index])
            for dest in ctx.dist_step.path(src, target):
                travel = ctx.step_cost_of[cell]
                if elapsed + travel > ctx.steps:
                    break
                actions.append(ctx.config.dir_index[cell][dest])
                elapsed += travel
                cell = dest
            if cell != src:
                yield actions + ([elapsed - ctx.steps] if elapsed < ctx.steps else [])


def _bridge_day(ctx, today, following, tomorrow, day_after_floor, width):
    """Try a different overnight parking spot and rejoin tomorrow's route on time."""
    cfg = ctx.config
    start = [AgentState(a.kind, p, f) for a, p, f in
             zip(ctx.agents, today.result.end_pos, today.result.end_fuel)]
    nxt = make_context(cfg, ctx.day + 1, start, tomorrow.road_status, ctx.stocks,
                       ctx.visited_brands | today.result.brands)
    old_trace = []
    run_day(cfg, ctx.steps, ctx.agents, today.plan, ctx.stocks, ctx.road_status,
            trace=old_trace, strict_fuel=True)
    best = today
    next_plan = following["plan"]
    morning = run_day(cfg, nxt.steps, start, next_plan, ctx.stocks, nxt.road_status, strict_fuel=True)
    best_sum = today.result.servings + following["servings"]
    for aid in ctx.patrols:
        anchors = _anchors(nxt, aid, following["plan"][aid])
        pickups = [(t, nxt.spot_cells[s]) for t, a, s in morning.collections if a == aid]
        seen = {c for _, c in pickups}
        extras = [c for c, n in zip(nxt.spot_cells, morning.stocks_left) if n and c not in seen]
        candidates = {}
        targets = sorted(set(extras) | {c for _, c in pickups[:4]})
        for route in chain((today.plan[aid],), _overnight_walks(ctx, today, aid, old_trace, targets),
                           _suffixes(ctx, today, aid, old_trace, None, width, False)):
            plan = list(today.plan)
            plan[aid] = route
            out = run_day(cfg, ctx.steps, ctx.agents, plan, ctx.stocks, ctx.road_status, strict_fuel=True)
            if not out.ok or out.servings < today.result.servings or not today.result.brands <= out.brands:
                continue
            key = (tuple(out.end_pos), tuple(out.end_fuel))
            if key not in candidates or out.servings > candidates[key][0].servings:
                candidates[key] = out, plan
        for out, plan in candidates.values():
            src = out.end_pos[aid]
            nxt.dist_step.add_source(src)
            nxt.book.dist_fuel.add_source(src)
            agents = [AgentState(a.kind, p, f) for a, p, f in zip(start, out.end_pos, out.end_fuel)]
            for index, tick, dest in anchors:
                for steps, path in _morning_paths(nxt, src, dest, tick, pickups, extras):
                    cells = [src, *path]
                    prefix = [cfg.dir_index[a][b] for a, b in zip(cells, cells[1:])]
                    if steps < tick:
                        prefix.append(steps - tick)
                    trial = list(following["plan"])
                    trial[aid] = prefix + trial[aid][index:]
                    res = run_day(cfg, nxt.steps, agents, trial, ctx.stocks, nxt.road_status, strict_fuel=True)
                    if (res.ok and res.servings >= following["servings"]
                            and out.servings + res.servings > best_sum
                            and res.brands.issuperset(following["brands"])
                            and res.end_pos == following["end_pos"]
                            and all(f >= lim for f, lim in zip(res.end_fuel, day_after_floor))):
                        best = Decoded(plan, out, score_day(ctx, out))
                        next_plan = trial
                        best_sum = out.servings + res.servings
    return best, next_plan


def polish_reference(reference, suffix_width=0, bridge_width=0, restarts=0, exchanges=0, refuel=False):
    """Keep every later day feasible while spending spare fuel on extra visits."""
    cfg = MatchConfig.from_json(reference["config"])
    roles = reference["roles"]
    rows = reference["days"]
    stocks = [s.stocks for s in cfg.spots]
    states = [DayState(d, [AgentState(k, p, f) for k, p, f in
                           zip(roles, row["start_pos"], row["start_fuel"])],
                       {int(c): v for c, v in row["roads"].items()})
              for d, row in enumerate(rows)]
    # A fixed legal route has monotone fuel requirements per patrol. Tanker
    # movements and shop collection do not depend on the initial fuel level.
    floor = [0] * len(roles)
    floors = {}
    for state, row in reversed(list(zip(states, rows))):
        floors[state.day] = floor
        required = [0] * len(roles)
        for i, a in enumerate(state.agents):
            if a.kind != 0:
                continue
            low, high = 0, a.fuel
            while low < high:
                mid = (low + high) // 2
                agents = list(state.agents)
                agents[i] = AgentState(a.kind, a.pos, mid)
                out = run_day(cfg, cfg.steps_of_day(state.day), agents, row["plan"],
                              stocks, state.road_status, strict_fuel=True)
                if out.ok and out.end_fuel[i] >= floor[i]:
                    high = mid
                else:
                    low = mid + 1
            required[i] = low
        floor = required
    agents = states[0].agents
    visited = set()
    for row, state in zip(rows, states):
        ctx = make_context(cfg, state.day, agents, state.road_status, stocks, visited)
        original = run_day(cfg, ctx.steps, agents, row["plan"], stocks, state.road_status,
                           strict_fuel=True)
        if not original.ok or original.servings < row["servings"] or not original.brands.issuperset(row["brands"]):
            raise ValueError(f"Reference drift on day {state.day + 1}")
        best = Decoded(row["plan"], original, score_day(ctx, original))
        while True:
            improved = improve_between_stops(ctx, best, fuel_floor=floors[state.day])
            if refuel:
                improved = _refill_before_parking(ctx, improved)
            improved = _reorder_visits(ctx, improved, floors[state.day], restarts, exchanges)
            if suffix_width:
                improved = improve_detours(ctx, improved, width=suffix_width,
                    continuation_ok=lambda r: all(f >= lim for f, lim in zip(r.end_fuel, floors[state.day])))
            if improved is best:
                break
            best = improved
        if bridge_width and state.day + 1 < len(rows):
            tomorrow = state.day + 1
            best, rows[tomorrow]["plan"] = _bridge_day(
                ctx, best, rows[tomorrow], states[tomorrow], floors[tomorrow], bridge_width)
        out = best.result
        row.update(plan=best.plan, servings=out.servings, brands=sorted(out.brands),
                   start_pos=[a.pos for a in agents], start_fuel=[a.fuel for a in agents],
                   end_fuel=out.end_fuel, end_pos=out.end_pos)
        agents = [AgentState(k, p, f) for k, p, f in zip(roles, out.end_pos, out.end_fuel)]
        visited.update(out.brands)
    verify_reference(cfg, states, reference)
    return reference


def verify_reference(config, states, reference):
    """Exercise role selection and the normal day submission callback, entirely offline."""
    bot = MatchStrategist(config, search_seconds=0, role_seconds=0)
    if not bot.load_reference(reference) or bot.select_roles() != reference["roles"]:
        raise ValueError("Planner rejected the generated reference")
    agents = list(states[0].agents)
    for day, row in enumerate(reference["days"]):
        sent = []
        state = DayState(day, agents, states[day].road_status)
        actual = bot.plan_day(state, submit=lambda plan: sent.append(plan) or True)
        if (sent != [row["plan"]] or not actual.result.ok or actual.result.servings != row["servings"]
                or actual.result.brands != set(row["brands"])):
            raise ValueError(f"Reference failed the planner submission check on day {day + 1}")
        agents = [AgentState(a.kind, p, f) for a, p, f in
                  zip(agents, actual.result.end_pos, actual.result.end_fuel)]


def improve_last_pair(ctx, today, tomorrow, next_plan, next_floor):
    """Move one patrol overnight and rebuild just its final-day tour."""
    cfg = ctx.config
    trace = []
    run_day(cfg, ctx.steps, ctx.agents, today.plan, ctx.stocks, ctx.road_status,
            trace=trace, strict_fuel=True)
    steps = cfg.steps_of_day(tomorrow.day)
    next_agents = [AgentState(a.kind, p, f) for a, p, f in
                   zip(ctx.agents, today.result.end_pos, today.result.end_fuel)]
    next_ctx = make_context(cfg, tomorrow.day, next_agents, tomorrow.road_status, ctx.stocks,
                            ctx.visited_brands | today.result.brands)
    best_total = today.result.servings + next_floor.servings
    chosen, following = today, next_plan
    parked = parking_candidates(ctx, today)
    for aid in ctx.patrols:
        seen = set()
        alternatives = [p.plan[aid] for p in parked if p.plan[aid] != today.plan[aid]]
        routes = _suffixes(ctx, today, aid, trace, None, 64, False)
        for seq in chain(alternatives, routes):
            plan = list(today.plan)
            plan[aid] = seq
            r = run_day(cfg, ctx.steps, ctx.agents, plan, ctx.stocks, ctx.road_status, strict_fuel=True)
            if (not r.ok or r.servings < today.result.servings or not r.brands.issuperset(today.result.brands)
                    or not next_ctx.dist_step.has(r.end_pos[aid])):
                continue
            key = (r.end_pos[aid], tuple(r.end_fuel), r.servings)
            if key in seen:
                continue
            seen.add(key)
            # Other agents' orders remain fixed. The wait is only a search
            # seed; both accepted days must independently clear their floors.
            next_ctx.agents = [AgentState(a.kind, p, f) for a, p, f in
                               zip(ctx.agents, r.end_pos, r.end_fuel)]
            idle = list(next_plan)
            idle[aid] = [-steps]
            next_trace = []
            start = run_day(cfg, steps, next_ctx.agents, idle, ctx.stocks, tomorrow.road_status,
                            trace=next_trace, strict_fuel=True)
            if not start.ok:
                continue
            seed = Decoded(idle, start, 0)
            for new_seq in _suffixes(next_ctx, seed, aid, next_trace, None, 64, False):
                trial = list(idle)
                trial[aid] = new_seq
                out = run_day(cfg, steps, next_ctx.agents, trial, ctx.stocks,
                              tomorrow.road_status, strict_fuel=True)
                if (out.ok and out.servings >= next_floor.servings and out.brands.issuperset(next_floor.brands)
                        and r.servings + out.servings > best_total):
                    best_total = r.servings + out.servings
                    chosen = Decoded(plan, r, score_day(ctx, r))
                    following = trial
            if len(seen) >= 24:
                break
    return chosen, following


def compare(log_path, output_dir=None):
    log_path = Path(log_path)
    states, plans = {}, {}
    config = None
    with log_path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            payload = row.get("response") or {}
            if (row.get("path") == "/api/game/config" and row.get("status") == 200
                    and (payload.get("map") or {}).get("cells")):
                config = MatchConfig.from_json(payload)
            if row.get("path") == "/api/game/day" and row.get("status") == 200:
                states[payload["day"]] = payload
            if row.get("ok") and "plan" in row:
                plans[row["day"]] = row["plan"]
    summary = json.loads(log_path.with_name(log_path.stem + "-summary.json").read_text(encoding="utf-8"))
    if config is None or set(states) != set(range(config.n_days)) or set(plans) != set(states):
        raise ValueError(f"Incomplete daily states or accepted plans in {log_path}")
    rows, visited, previous = [], set(), None
    stocks = [s.stocks for s in config.spots]
    states = [DayState.from_json(states[d], summary["roles"], config.width, config.fuel_limits)
              for d in range(config.n_days)]
    original_days = []
    for day, state in enumerate(states):
        steps = config.steps_of_day(day)
        original = run_day(config, steps, state.agents, plans[day], stocks, state.road_status, strict_fuel=True)
        if not original.ok:
            raise ValueError(f"Invalid historical plan on day {day + 1} in {log_path}")
        original_days.append(original)

    def remaining_days_ok(day, result):
        # Roads are the recorded scenario. Every later action, including all
        # tanker encounters, must remain feasible from the new end fuel.
        for next_day in range(day + 1, config.n_days):
            state = states[next_day]
            if result.end_pos != [a.pos for a in state.agents]:
                return False
            if all(f >= a.fuel for f, a in zip(result.end_fuel, state.agents)):
                return True  # Fixed actions are fuel-monotone with refills.
            agents = [AgentState(a.kind, a.pos, f) for a, f in zip(state.agents, result.end_fuel)]
            result = run_day(config, config.steps_of_day(next_day), agents, plans[next_day],
                             stocks, state.road_status, strict_fuel=True)
            if not result.ok:
                return False
        return True

    def repair_tomorrow(day, result, ctx):
        state = states[day]
        changed = [i for i, a in enumerate(state.agents) if a.pos != result.end_pos[i]]
        if not changed:
            return plans[day] if remaining_days_ok(day - 1, result) else None
        if len(changed) != 1:
            return None
        aid, = changed
        start = result.end_pos[aid]
        if not ctx.dist_step.has(start):
            return None
        agents = [AgentState(a.kind, p, f) for a, p, f in
                  zip(state.agents, result.end_pos, result.end_fuel)]
        seq = plans[day][aid]
        cell, tick = state.agents[aid].pos, 0
        # Rejoin the old walk by its original time, so the other patrols
        # and the tanker can keep their recorded orders.
        for index, token in enumerate(seq, 1):
            if token < 0:
                tick -= token
            else:
                tick += ctx.step_cost_of[cell]
                cell = config.neighbors[cell][token]
            if cell not in config.spot_index_at and index != len(seq):
                continue
            for leg in ctx.book.options(start, cell):
                if leg.steps > tick:
                    continue
                prefix, previous = [], start
                for dest in leg.path:
                    prefix.append(config.dir_index[previous][dest])
                    previous = dest
                if leg.steps < tick:
                    prefix.append(leg.steps - tick)
                trial = list(plans[day])
                trial[aid] = prefix + seq[index:]
                out = run_day(config, ctx.steps, agents, trial, stocks, state.road_status, strict_fuel=True)
                if (out.ok and out.servings >= original_days[day].servings
                        and original_days[day].brands.issubset(out.brands)
                        and remaining_days_ok(day, out)):
                    return trial
        return None

    reference_days = []
    for day, state in enumerate(states):
        steps = config.steps_of_day(day)
        original = original_days[day]
        if previous is not None:
            state.agents = [AgentState(a.kind, p, f) for a, p, f in
                            zip(state.agents, previous.end_pos, previous.end_fuel)]
        ctx = make_context(config, day, state.agents, state.road_status, stocks, visited)
        replayed = run_day(config, steps, state.agents, plans[day], stocks, state.road_status, strict_fuel=True)
        if not replayed.ok:
            raise ValueError(f"Historical incumbent became invalid on day {day + 1}")
        before = Decoded(plans[day], replayed, score_day(ctx, replayed))
        after = improve_detours(ctx, before, width=64,
                                continuation_ok=lambda result: remaining_days_ok(day, result))
        if day + 1 < config.n_days:
            tomorrow = states[day + 1]
            next_ctx = make_context(config, tomorrow.day, tomorrow.agents, tomorrow.road_status,
                                    stocks, visited)
            bridges = {}

            def can_rejoin(result):
                key = (tuple(result.end_pos), tuple(result.end_fuel))
                if key not in bridges:
                    bridges[key] = repair_tomorrow(day + 1, result, next_ctx)
                return bridges[key] is not None

            altered = improve_detours(ctx, after, width=64, continuation_ok=can_rejoin,
                                      allow_relocation=True)
            if altered is not after:
                plans[day + 1] = bridges[tuple(altered.result.end_pos), tuple(altered.result.end_fuel)]
                after = altered
            if day + 2 == config.n_days:
                agents = [AgentState(a.kind, p, f) for a, p, f in
                          zip(state.agents, after.result.end_pos, after.result.end_fuel)]
                floor = run_day(config, next_ctx.steps, agents, plans[day + 1], stocks,
                                tomorrow.road_status, strict_fuel=True)
                after, plans[day + 1] = improve_last_pair(ctx, after, tomorrow, plans[day + 1], floor)
        else:
            after = improve_final_team(ctx, after, width=128)
        previous = run_day(config, steps, state.agents, after.plan, stocks, state.road_status, strict_fuel=True)
        if (not previous.ok or not original.brands.issubset(previous.brands)
                or previous.servings < original.servings):
            raise ValueError(f"Daily regression on day {day + 1}")
        visited |= previous.brands
        rows.append((original.servings, previous.servings, len(previous.brands)))
        reference_days.append(dict(plan=after.plan, baseline_servings=original.servings,
                                   servings=previous.servings,
                                   brands=sorted(previous.brands),
                                   start_pos=[a.pos for a in state.agents],
                                   start_fuel=[a.fuel for a in state.agents],
                                   end_pos=previous.end_pos, end_fuel=previous.end_fuel,
                                   roads={str(c): v for c, v in state.road_status.items() if v}))
    score = summary["score"]
    measured = (len(set().union(*(r.brands for r in original_days))),
                sum(len(r.brands) for r in original_days), sum(r[0] for r in rows))
    if (measured != (score["L"], score["D"], score["Q"]) or len(visited) < score["L"]
            or sum(r[2] for r in rows) < score["D"]):
        raise ValueError(f"Score mismatch in {log_path}")
    reference = dict(config=config.to_json(), roles=summary["roles"],
                     source=log_path.name, days=reference_days)
    verify_reference(config, states, reference)
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / (summary["game_id"] + ".json")
        target.write_text(json.dumps(reference, separators=(",", ":")), encoding="utf-8")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--out-dir", type=Path, help="Write validated daily plans for reuse")
    parser.add_argument("--polish-reference", action="store_true", help="Improve existing reference JSON files")
    parser.add_argument("--suffix-width", type=int, default=0, help="Beam width for optional suffix search")
    parser.add_argument("--bridge-width", type=int, default=0, help="Try overnight moves at this beam width")
    parser.add_argument("--restarts", type=int, default=0, help="Tour perturbations per insertion")
    parser.add_argument("--exchanges", type=int, default=0, help="Shortlist for replacing one shop by two")
    parser.add_argument("--refuel", action="store_true", help="Refill patrols before overnight parking")
    args = parser.parse_args()
    for path in args.logs:
        if args.polish_reference:
            ref = json.loads(path.read_text(encoding="utf-8"))
            before = [r["servings"] for r in ref["days"]]
            polish_reference(ref, args.suffix_width, args.bridge_width, args.restarts, args.exchanges, args.refuel)
            print(path.stem, before, "->", [r["servings"] for r in ref["days"]], flush=True)
            if args.out_dir:
                args.out_dir.mkdir(parents=True, exist_ok=True)
                (args.out_dir / path.name).write_text(json.dumps(ref, separators=(",", ":")), encoding="utf-8")
            continue
        days = compare(path, args.out_dir)
        print(path.stem, "baseline", [r[0] for r in days], "candidate", [r[1] for r in days],
              "delta", sum(r[1] - r[0] for r in days), flush=True)
