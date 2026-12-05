"""Collect extra portions between two visits on an already decoded patrol walk."""

import time
from bisect import bisect_left
from itertools import chain, combinations

from .. import rules
from ..simulator import compact_plan, run_day
from .decoder import Decoded
from .objective import score_day


def _anchors(ctx, aid, actions):
    """Token boundaries at shops, waits, and the two ends of the walk."""
    cell = ctx.agents[aid].pos
    tick = 0
    stops = [(0, tick, cell)]
    for index, token in enumerate(actions, 1):
        if token < 0:
            tick -= token
        else:
            tick += ctx.dist_step.graph.step_cost[cell]
            cell = ctx.config.neighbors[cell][token]
        if token < 0 or cell in ctx.config.spot_index_at or index == len(actions):
            stops.append((index, tick, cell))
    return stops


def _same_state_gain(ctx, before, after):
    return (after.ok and after.servings > before.servings and after.brands == before.brands
            and after.end_pos == before.end_pos and after.end_fuel == before.end_fuel
            and all(after.stay.get(c, 0) == before.stay.get(c, 0)
                    for c in ctx.config.road_cells))


def _exchange_windows(ctx, decoded, deadline):
    """Swap equal-duration subwalks with matching endpoints, even at different times."""
    boundaries = {}
    for aid in ctx.patrols:
        cell, tick = ctx.agents[aid].pos, 0
        indices = {(tick, cell): 0}
        for index, token in enumerate(decoded.plan[aid], 1):
            if token < 0:
                tick -= token
            else:
                tick += ctx.step_cost_of[cell]
                cell = ctx.config.neighbors[cell][token]
            indices[tick, cell] = index
        boundaries[aid] = indices
    attempts = 0
    for a, b in combinations(ctx.patrols, 2):
        left, right = boundaries[a], boundaries[b]
        right_by_cell = {}
        for tick, cell in right:
            right_by_cell.setdefault(cell, []).append(tick)
        by_offset = {}
        for tick, cell in left:
            for other in right_by_cell.get(cell, ()):
                by_offset.setdefault(other - tick, []).append((tick, cell))
        for offset, meetings in by_offset.items():
            for i, start in enumerate(meetings):
                for k in range(len(meetings) - 1, i, -1):
                    if time.monotonic() >= deadline or attempts >= 16:
                        return decoded
                    end = meetings[k]
                    lo, hi = left[start], left[end]
                    rlo = right[start[0] + offset, start[1]]
                    rhi = right[end[0] + offset, end[1]]
                    sa, sb = decoded.plan[a], decoded.plan[b]
                    if sa[lo:hi] == sb[rlo:rhi]:
                        continue
                    trial = list(decoded.plan)
                    trial[a] = sa[:lo] + sb[rlo:rhi] + sa[hi:]
                    trial[b] = sb[:rlo] + sa[lo:hi] + sb[rhi:]
                    attempts += 1
                    result = run_day(ctx.config, ctx.steps, ctx.agents, trial, ctx.stocks,
                                     ctx.road_status, strict_fuel=True)
                    if _same_state_gain(ctx, decoded.result, result):
                        return Decoded(compact_plan(trial), result, score_day(ctx, result))
    return decoded


def _near_shop_windows(ctx, decoded, deadline):
    """Rejoin at an ordinary cell, including mid-leg on either side of a shop."""
    best = decoded
    table = ctx.dist_step
    cost = ctx.step_cost_of
    for aid in ctx.patrols:
        actions = best.plan[aid]
        cell, tick = ctx.agents[aid].pos, 0
        anchors = [(cell, tick)]
        for tok in actions:
            if tok < 0:
                tick -= tok
            else:
                tick += cost[cell]
                cell = ctx.config.neighbors[cell][tok]
            anchors.append((cell, tick))
        collected = {s for _, a, s in best.result.collections if a == aid}
        for s, stock in enumerate(best.result.stocks_left):
            if not stock or s in collected:
                continue
            shop = ctx.spot_cells[s]
            distances = table.dist[shop]
            for i, (src, begin) in enumerate(anchors[:-1]):
                if time.monotonic() >= deadline:
                    return best
                # Edge weight is the cost of the source cell. Reverse a
                # shortest shop->src path by adjusting just its two endpoints.
                there = distances[src] - cost[shop] + cost[src]
                if there > 8 or src == shop:
                    continue
                for j in range(i + 1, min(len(anchors), i + 10)):
                    dst, finish = anchors[j]
                    slack = finish - begin - there - distances[dst]
                    if slack < 0 or dst == shop:
                        continue
                    outward = reversed([shop] + table.path(shop, src)[:-1])
                    leg, cell = [], src
                    road_delta = {}
                    for nxt in chain(outward, table.path(shop, dst)):
                        if ctx.config.cells[cell] == rules.ROAD:
                            road_delta[cell] = road_delta.get(cell, 0) + cost[cell]
                        leg.append(ctx.config.dir_index[cell][nxt])
                        cell = nxt
                    if slack:
                        leg.append(-slack)
                        if ctx.config.cells[dst] == rules.ROAD:
                            road_delta[dst] = road_delta.get(dst, 0) + slack
                    # Both walks have identical endpoints, so arrival/departure
                    # boundary corrections cancel in the simulator's stay count.
                    for k in range(i, j):
                        old, t = anchors[k]
                        if ctx.config.cells[old] == rules.ROAD:
                            road_delta[old] = road_delta.get(old, 0) - (anchors[k+1][1] - t)
                    if any(road_delta.values()):
                        continue
                    trial = list(best.plan)
                    trial[aid] = actions[:i] + leg + actions[j:]
                    r = run_day(ctx.config, ctx.steps, ctx.agents, trial, ctx.stocks,
                                ctx.road_status, strict_fuel=True)
                    if _same_state_gain(ctx, best.result, r):
                        return Decoded(compact_plan(trial), r, score_day(ctx, r))
                    if time.monotonic() >= deadline:
                        return best
    return best


def polish_same_state(ctx, decoded, deadline=None):
    """Spend only remaining time on Q after the normal contest plan is selected."""
    start = time.monotonic()
    cap = 0.08 if deadline is None else 1.5
    stop = start + cap if deadline is None else min(deadline, start + cap)
    if start >= stop or not decoded.result.ok:
        return decoded
    if decoded.result.servings >= sum(min(q, ctx.n_patrols) for q in ctx.stocks):
        return decoded
    best = _near_shop_windows(ctx, decoded, start + 0.45 * (stop - start))
    best = _exchange_windows(ctx, best, start + 0.65 * (stop - start))
    max_evals = 256 if (stop - start) >= 0.3 else 48
    return improve_between_stops(ctx, best, deadline=stop, same_state=True, max_evaluations=max_evals)


def improve_between_stops(ctx, decoded, deadline=None, fuel_floor=None,
                          *, same_state=False, max_evaluations=None):
    """Visit a stocked shop inside an existing time window and rejoin on time."""
    best = decoded
    if not best.result.ok or (deadline is not None and time.monotonic() >= deadline):
        return best
    evaluations = 0
    for aid in ctx.patrols:
        current = best
        actions = current.plan[aid]
        anchors = _anchors(ctx, aid, actions)
        taken = {s for _, a, s in current.result.collections if a == aid}
        targets = [ctx.spot_cells[i] for i, stock in enumerate(current.result.stocks_left)
                   if stock > 0 and i not in taken]
        for left, (i, start, src) in enumerate(anchors):
            if not ctx.dist_step.has(src):
                continue
            for j, end, dst in anchors[left + 1:left + 5]:
                for shop in targets:
                    if deadline is not None and time.monotonic() >= deadline:
                        return best
                    if shop in (src, dst) or (ctx.dist_step.cost(src, shop)
                            + ctx.dist_step.cost(shop, dst) > end - start):
                        continue
                    for there in ctx.book.options(src, shop):
                        for back in ctx.book.options(shop, dst):
                            slack = end - start - there.steps - back.steps
                            if slack < 0:
                                continue
                            leg = []
                            cell = src
                            for nxt in chain(there.path, back.path):
                                leg.append(ctx.config.dir_index[cell][nxt])
                                cell = nxt
                            if slack:
                                leg.append(-slack)
                            if max_evaluations is not None and evaluations >= max_evaluations:
                                return best
                            evaluations += 1
                            plan = list(current.plan)
                            plan[aid] = actions[:i] + leg + actions[j:]
                            r = run_day(ctx.config, ctx.steps, ctx.agents, plan,
                                        ctx.stocks, ctx.road_status, strict_fuel=True)
                            if same_state and not _same_state_gain(ctx, best.result, r):
                                continue
                            if (r.ok and r.servings > best.result.servings
                                    and best.result.brands <= r.brands
                                    and (not ctx.days_left or all(f >= minimum for f, minimum
                                         in zip(r.end_fuel, fuel_floor if fuel_floor is not None
                                                else decoded.result.end_fuel)))):
                                best = Decoded(compact_plan(plan), r, score_day(ctx, r))
    return best


def _suffixes(ctx, best, aid, trace, deadline, width, return_to_end, prefer_brand=None):
    actions = best.plan[aid]
    stops = _anchors(ctx, aid, actions)
    endpoint = best.result.end_pos[aid]
    collected = [(t, s) for t, a, s in best.result.collections if a == aid]
    other = [0] * len(ctx.stocks)
    for _, a, spot in best.result.collections:
        if a != aid:
            other[spot] += 1
    refills = {}
    for t, positions, _ in trace[1:]:
        for tanker in ctx.cars:
            refills.setdefault(positions[tanker], []).append(t)
    # Search short suffixes first so the final time window is still useful.
    # The prefix can include refuelling and incidental collections.
    last = len(collected)
    wanted = ctx.config.spots_by_brand.get(prefer_brand, ())
    wanted_mask = sum(1 << s for s in wanted)
    approach = {}
    if wanted:
        for cell in ctx.spot_cells:
            approach[cell] = min(ctx.dist_step.cost(cell, ctx.spot_cells[s]) for s in wanted)
    starts = {}
    for suffix_len in dict.fromkeys((0, 2, 4, 6, 8, 11, 14, last)):
        cutoff = collected[last - suffix_len - 1][0] if last > suffix_len else 0
        anchor = next(((i, t, c) for i, t, c in stops
                       if t >= cutoff and t < ctx.steps and ctx.dist_step.has(c)), None)
        if anchor:
            i, tick, src = anchor
            starts[tick] = (actions[:i], src)
    # A tanker can arrive halfway through a long wait. Retain just enough of
    # that wait to refill before branching away from the recorded patrol walk.
    for i, end, src in stops:
        if i and actions[i - 1] < 0 and ctx.dist_step.has(src):
            begin = end + actions[i - 1]
            for tick in range(begin + 1, end):
                if trace[tick][2][aid] > trace[tick - 1][2][aid]:
                    starts[tick] = (actions[:i - 1] + [begin - tick], src)
    for tick, (prefix, src) in starts.items():
        available = ctx.steps - tick
        seen = {spot for t, spot in collected if t <= tick}
        if wanted and any(s in seen for s in wanted):
            continue
        pool = [s for s in range(len(other)) if s not in seen and other[s] < ctx.stocks[s]]
        if len(pool) <= last - len(seen):
            continue
        table = ctx.dist_step
        front = [(0, -trace[tick][2][aid], 0, src, ())]
        for depth in range(1, len(pool) + 1):
            if deadline is not None and time.monotonic() >= deadline:
                return
            expanded = {}
            for used, neg_fuel, mask, cell, tour in front:
                if deadline is not None and time.monotonic() >= deadline:
                    return
                for spot in pool:
                    bit = 1 << spot
                    if mask & bit:
                        continue
                    dest = ctx.spot_cells[spot]
                    steps, gas = table.steps_fuel(cell, dest)
                    nt = used + steps
                    # An initial shop needs one reflection to actually collect.
                    if not tour and dest == src and tick == 0:
                        nt += 1
                    back = table.cost(dest, endpoint) if return_to_end else 0
                    if nt + back > available or gas > -neg_fuel:
                        continue
                    options = [(0, neg_fuel + gas)]
                    meetings = refills.get(dest, ())
                    meet = bisect_left(meetings, tick + nt)
                    if meet < len(meetings):
                        wait = meetings[meet] - (tick + nt)
                        if wait == 0:
                            options = [(0, -ctx.config.fuel_limits)]
                        elif wait <= 18 and nt + wait + back <= available:
                            options.append((wait, -ctx.config.fuel_limits))
                    for wait, fuel in options:
                        state = (nt + wait, fuel, mask | bit, dest, tour + ((spot, wait),))
                        key = (mask | bit, dest, bool(wait))
                        if key not in expanded or state[:2] < expanded[key][:2]:
                            expanded[key] = state
            if not expanded:
                break
            if wanted:
                front = sorted(expanded.values(), key=lambda s: (
                    s[0] + (0 if s[2] & wanted_mask else approach[s[3]]), s))[:width]
            else:
                front = sorted(expanded.values())[:width]
            if depth < max(1, last - len(seen) - 1):
                continue
            emit_k = 12 if width >= 24 else 8
            for _, _, _, _, tour in front[:emit_k]:
                seq = list(prefix)
                cell, used_time = src, 0
                targets = [(ctx.spot_cells[s], wait) for s, wait in tour]
                if return_to_end:
                    targets.append((endpoint, 0))
                for dest, wait in targets:
                    if not seq and cell == dest:
                        seq.append(-1)
                        used_time += 1
                    for nxt in table.path(cell, dest):
                        seq.append(ctx.config.dir_index[cell][nxt])
                        used_time += ctx.step_cost_of[cell]
                        cell = nxt
                    if wait:
                        seq.append(-wait)
                        used_time += wait
                if available > used_time:
                    seq.append(used_time - available)
                yield seq


def improve_detours(ctx, decoded, deadline=None, width=24, continuation_ok=None,
                    allow_relocation=False):
    """Rebuild one suffix at a time. Validate all agents and today's brand set."""
    best = decoded
    if not best.result.ok:
        return best
    for _pass in range(2):
        before_servings = best.result.servings
        for aid in ctx.patrols:
            if deadline is not None and time.monotonic() >= deadline:
                return best
            trace = []
            run_day(ctx.config, ctx.steps, ctx.agents, best.plan, ctx.stocks,
                    ctx.road_status, trace=trace, strict_fuel=True)
            incumbent = best
            return_to_end = bool(ctx.days_left) and not (allow_relocation and continuation_ok)
            for actions in _suffixes(ctx, incumbent, aid, trace, deadline, width, return_to_end):
                if deadline is not None and time.monotonic() >= deadline:
                    return best
                plan = incumbent.plan.copy()
                plan[aid] = actions
                result = run_day(ctx.config, ctx.steps, ctx.agents, plan, ctx.stocks,
                                 ctx.road_status, strict_fuel=True)
                if (not result.ok or result.servings <= best.result.servings
                        or not incumbent.result.brands.issubset(result.brands)):
                    continue
                if ctx.days_left:
                    if return_to_end and result.end_pos != incumbent.result.end_pos:
                        continue
                    if continuation_ok is not None:
                        if not continuation_ok(result):
                            continue
                    elif (any(a < b for a, b in zip(result.end_fuel, incumbent.result.end_fuel))
                          or any(result.stay.get(c, 0) != incumbent.result.stay.get(c, 0)
                                 for c in ctx.config.road_cells)):
                        continue
                best = Decoded(compact_plan(plan), result, score_day(ctx, result))
        if best.result.servings <= before_servings:
            break
    return best


def improve_final_team(ctx, decoded, deadline=None, width=64):
    """Combine patrol suffixes that cover each other's missing brands on a stock-rich last day."""
    if (ctx.days_left or not decoded.result.ok or min(ctx.stocks, default=0) < ctx.n_patrols
            or (deadline is not None and time.monotonic() >= deadline)):
        return decoded
    trace = []
    run_day(ctx.config, ctx.steps, ctx.agents, decoded.plan, ctx.stocks,
            ctx.road_status, trace=trace, strict_fuel=True)
    bits = {b: 1 << i for i, b in enumerate(sorted(decoded.result.brands))}
    required = (1 << len(bits)) - 1
    frontier = {0: (0, ())}
    base_brands = {aid: {ctx.spot_brand[s] for _, a, s in decoded.result.collections if a == aid}
                   for aid in ctx.patrols}
    rare = [b for b in bits if sum(b in brands for brands in base_brands.values()) == 1]
    for aid in ctx.patrols:
        options = {}
        seen = set()
        priorities = [None] + [b for b in rare if b not in base_brands[aid]]
        proposals = chain.from_iterable(_suffixes(ctx, decoded, aid, trace, deadline, width, False, b)
                                        for b in priorities)
        for actions in chain((decoded.plan[aid],), proposals):
            if deadline is not None and time.monotonic() >= deadline:
                return decoded
            key = tuple(actions)
            if key in seen:
                continue
            seen.add(key)
            plan = decoded.plan.copy()
            plan[aid] = actions
            result = run_day(ctx.config, ctx.steps, ctx.agents, plan, ctx.stocks,
                             ctx.road_status, strict_fuel=True)
            if not result.ok:
                continue
            spots = [si for _, a, si in result.collections if a == aid]
            mask = 0
            for si in spots:
                mask |= bits.get(ctx.spot_brand[si], 0)
            if mask not in options or len(spots) > options[mask][0]:
                options[mask] = (len(spots), actions)
        combined = {}
        for covered, (total, routes) in frontier.items():
            if deadline is not None and time.monotonic() >= deadline:
                return decoded
            for mask, (q, seq) in options.items():
                union = covered | mask
                if union not in combined or total + q > combined[union][0]:
                    combined[union] = (total + q, routes + (seq,))
        ordered = sorted(combined, key=lambda m: (m.bit_count(), combined[m][0]), reverse=True)
        frontier = {m: combined[m] for m in ordered[:512]}
    if required not in frontier or frontier[required][0] <= decoded.result.servings:
        return decoded
    plan = decoded.plan.copy()
    for aid, route in zip(ctx.patrols, frontier[required][1]):
        plan[aid] = route
    result = run_day(ctx.config, ctx.steps, ctx.agents, plan, ctx.stocks,
                     ctx.road_status, strict_fuel=True)
    if result.ok and result.servings > decoded.result.servings and result.brands.issuperset(bits):
        return Decoded(compact_plan(plan), result, score_day(ctx, result))
    return decoded
