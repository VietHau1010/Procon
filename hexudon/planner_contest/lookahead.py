"""Experimental, bounded next-day evaluation of today's idle-suffix parking.

This is a projection, not knowledge of opponents' future routes. The feature
is opt-in and must pass full-match tests before becoming a default policy.
"""

import time

from .. import rules
from ..model import AgentState
from ..pathing import DistTable, LegBook
from ..simulator import compact_plan, run_day
from .decoder import Decoded
from .objective import end_value, is_ld_preserving, lexicographic_gain, score_day


def _expired(deadline):
    return deadline is not None and time.monotonic() >= deadline


def parking_candidates(ctx, incumbent, deadline=None, max_checks=32):
    """Change only a final wait; preserve every collection already obtained.

    Tankers may finish next to a low-fuel patrol, and patrols may finish at a
    different nearby shop. All fuel/tanker interactions are validated together
    using the actual fuel at departure, not a speculative later refill.
    """
    if _expired(deadline) or max_checks <= 0:
        return []
    trace = []
    original = run_day(ctx.config, ctx.steps, ctx.agents, incumbent.plan,
                       ctx.stocks, ctx.road_status, trace=trace, strict_fuel=True)
    if not original.ok:
        return []
    original_collections = {(aid, spot) for _, aid, spot in original.collections}
    sources = sorted(set(original.end_pos))
    steps = DistTable(ctx.dist_step.graph, sources, "step")
    fuel = DistTable(ctx.dist_step.graph, sources, "fuel")
    book = LegBook(ctx.config, steps, fuel)
    proposals, seen, checks = [], {tuple(tuple(s) for s in incumbent.plan)}, 0
    occupied_patrol_cells = {original.end_pos[p] for p in ctx.patrols}
    patrol_count_at = {
        p: sum(1 for q in ctx.patrols if original.end_pos[q] == original.end_pos[p])
        for p in ctx.patrols
    }
    spread_spots = len(ctx.spot_cells) > ctx.n_patrols
    # Rank spots by total distance to all spots (lower = more central dense hub for tomorrow).
    spot_set = set(ctx.spot_cells)
    hub_dist = {
        c: sum(int(ctx.dist_step.cost(c, sc)) for sc in ctx.spot_cells if ctx.dist_step.cost(c, sc) < 10**6)
        for c in spot_set
    }
    # Test tanker parking first; this preserves the single-tanker assignment.
    actors_order = list(ctx.cars) + sorted(ctx.patrols, key=lambda p: (-patrol_count_at[p], p))
    for aid in actors_order:
        if _expired(deadline):
            break
        seq = incumbent.plan[aid]
        if not seq or seq[-1] >= 0:
            continue
        spare, src = -seq[-1], original.end_pos[aid]
        departure = ctx.steps - spare
        collected_at_start = any(a == aid and ctx.spot_cells[s] == src
                                 for _, a, s in original.collections)
        delay = int(departure == 0 and collected_at_start)
        available = spare - delay
        if available <= 0:
            continue
        departure_fuel = trace[departure + delay][2][aid]
        if aid in ctx.patrols and (patrol_count_at.get(aid, 0) >= 2 or spread_spots):
            near_targets = sorted(
                spot_set,
                key=lambda c: (c in occupied_patrol_cells, steps.cost(src, c), c),
            )
            hub_targets = sorted(
                (c for c in spot_set if steps.cost(src, c) <= available),
                key=lambda c: (c in occupied_patrol_cells, hub_dist.get(c, 10**9), steps.cost(src, c), c),
            )
            targets = []
            for h_c, n_c in zip(hub_targets, near_targets):
                targets.extend([h_c, n_c])
            targets.extend(near_targets)
        else:
            targets = sorted(spot_set, key=lambda c: (steps.cost(src, c), c))
        if aid in ctx.cars:
            rendezvous = [original.end_pos[p] for p in
                          sorted(ctx.patrols, key=lambda p: (original.end_fuel[p], p))]
            targets = rendezvous + targets
        targets = list(dict.fromkeys(c for c in targets if c != src))
        feasible_targets = 0
        for target in targets:
            if feasible_targets >= 6 or checks >= max_checks or _expired(deadline):
                break
            options = [leg for leg in book.options(src, target)
                       if leg.steps <= available and (aid in ctx.cars or leg.fuel <= departure_fuel)]
            if not options:
                continue
            feasible_targets += 1
            for leg in options:
                if checks >= max_checks or _expired(deadline):
                    break
                plan = [list(s) for s in incumbent.plan]
                suffix = [-delay] if delay else []
                cell = src
                for nxt in leg.path:
                    suffix.append(ctx.config.dir_index[cell][nxt])
                    cell = nxt
                left = available - leg.steps
                if left:
                    suffix.append(-left)
                plan[aid] = plan[aid][:-1] + suffix
                plan = compact_plan(plan)
                signature = tuple(tuple(s) for s in plan)
                if signature in seen:
                    continue
                seen.add(signature)
                checks += 1
                result = run_day(ctx.config, ctx.steps, ctx.agents, plan,
                                 ctx.stocks, ctx.road_status, strict_fuel=True)
                if not result.ok:
                    continue
                collected = {(a, s) for _, a, s in result.collections}
                if not original_collections.issubset(collected):
                    continue
                if lexicographic_gain(ctx, result) < lexicographic_gain(ctx, original):
                    continue
                if result.end_pos == original.end_pos and result.end_fuel == original.end_fuel:
                    continue
                proposals.append((aid, Decoded(plan, result, score_day(ctx, result))))
    proposals.sort(key=lambda row: (
        lexicographic_gain(ctx, row[1].result),
        len({row[1].result.end_pos[p] for p in ctx.patrols}) if spread_spots else 0,
        end_value(ctx, row[1].result),
    ), reverse=True)
    # Keep actor diversity so a high parking heuristic cannot hide the tanker.
    diverse, remaining, actors = [], [], set()
    for aid, decoded in proposals:
        if aid not in actors:
            diverse.append(decoded)
            actors.add(aid)
        else:
            remaining.append(decoded)
    return diverse + remaining


def projected_roads(ctx, result):
    """Use the existing forecast plus a lower bound from candidate own traffic.

    Opponents' next routes are unknown. Do not treat this projection as the
    server's actual future road state or assume the player's traffic vanishes.
    """
    graph = ctx.dist_next.graph if ctx.dist_next is not None else ctx.dist_step.graph
    return {cell: max(rules.STEP_ROAD.index(graph.step_cost[cell]),
                      rules.road_status_for(result.stay.get(cell, 0) / max(1, ctx.config.players),
                                            ctx.config.busy_threshold, ctx.config.jammed_threshold))
            for cell in ctx.config.road_cells}


def project_next_day(ctx, decoded, seed, iterations, use_dense_proxy: bool = False):
    """Equal deterministic search for all projections; never recurse lookahead."""
    from .engine import make_context, plan_day, safe_solution
    from .objective import day_rank, is_ld_preserving
    from .team_dense import improve_team_dense, is_safe_team_q_upgrade

    agents = [AgentState(agent.kind, pos, fuel)
              for agent, pos, fuel in zip(ctx.agents, decoded.result.end_pos, decoded.result.end_fuel)]
    next_ctx = make_context(ctx.config, ctx.day + 1, agents, projected_roads(ctx, decoded.result),
                            [s.stocks for s in ctx.config.spots],
                            ctx.visited_brands | decoded.result.brands, weights=ctx.weights,
                            tanker_order_search=getattr(ctx, "tanker_order_search", False))
    if use_dense_proxy and iterations > 0:
        s0, d0 = safe_solution(next_ctx, seed)
        _, td_dec = improve_team_dense(next_ctx, s0, d0, deadline=None, width=32, fast_proxy=True)
        alns_dec = plan_day(next_ctx, seed=seed, max_iterations=min(4, iterations),
                            enable_dense=False, enable_lookahead=False, enable_q_polish=False)
        best = d0
        for cand in (td_dec, alns_dec):
            if (is_ld_preserving(next_ctx, best, cand)
                    and day_rank(next_ctx, cand) > day_rank(next_ctx, best)
                    and (day_rank(next_ctx, cand)[:3] > day_rank(next_ctx, best)[:3]
                         or is_safe_team_q_upgrade(next_ctx, best, cand))):
                best = cand
        return best
    return plan_day(next_ctx, seed=seed, max_iterations=iterations,
                    enable_dense=False, enable_lookahead=False, enable_q_polish=False)


_ORIGINAL_PROJECT_NEXT_DAY = project_next_day


def two_day_key(ctx, today, tomorrow):
    combined = today.result.brands | tomorrow.result.brands
    return (len(combined - ctx.visited_brands),
            len(today.result.brands) + len(tomorrow.result.brands),
            today.result.servings + tomorrow.result.servings)


def _validated_extras(ctx, incumbent, extra_candidates):
    """Lọc các nghiệm từ archive bảo toàn toàn bộ L/D/Q và khác trạng thái cuối."""
    inc_sig = tuple(tuple(s) for s in incumbent.plan)
    inc_gain = lexicographic_gain(ctx, incumbent.result)
    inc_state = (tuple(incumbent.result.end_pos), tuple(f // 40 for f in incumbent.result.end_fuel))
    seen_plans = {inc_sig}
    seen_states = {inc_state}
    valid = []
    for cand in extra_candidates or ():
        if cand is None or not cand.result.ok:
            continue
        plan_sig = tuple(tuple(s) for s in cand.plan)
        if plan_sig in seen_plans:
            continue
        if not is_ld_preserving(ctx, incumbent, cand):
            continue
        if cand.result.servings < incumbent.result.servings:
            continue
        if lexicographic_gain(ctx, cand.result) < inc_gain:
            continue
        state_sig = (tuple(cand.result.end_pos), tuple(f // 40 for f in cand.result.end_fuel))
        if state_sig in seen_states:
            continue
        seen_plans.add(plan_sig)
        seen_states.add(state_sig)
        valid.append(cand)
    return valid


def choose_terminal_plan(ctx, incumbent, deadline=None, seed=0, iterations=8,
                         max_candidates=4, extra_candidates=()):
    """Compare incumbent and validated alternatives over two days.

    Never lower today's L/D/Q or lose any collected brand. If the entire
    nominated comparison cannot finish before the deadline, keep the incumbent.
    Forecast-based next-day gains still require full-match empirical validation.
    """
    report = {"phase": "lookahead", "selected": False, "proposed": 0,
              "rollouts": 0, "projection": "forecast; not server future state"}
    if (ctx.days_left <= 0 or ctx.n_cars != 1 or not incumbent.result.ok
            or _expired(deadline) or max_candidates <= 0):
        report["status"] = "skipped"
        return incumbent, report
    eff_max_cands = max_candidates
    if max_candidates == 4 and (deadline is None or deadline - time.monotonic() >= 1.8):
        eff_max_cands = 6
    park_cands = parking_candidates(ctx, incumbent, deadline=deadline)
    extra_cands = _validated_extras(ctx, incumbent, extra_candidates)
    candidates = []
    seen_plans = {tuple(tuple(s) for s in incumbent.plan)}
    pi = ei = 0
    while len(candidates) < eff_max_cands and (pi < len(park_cands) or ei < len(extra_cands)):
        if pi < len(park_cands):
            c = park_cands[pi]
            pi += 1
            sig = tuple(tuple(s) for s in c.plan)
            if sig not in seen_plans:
                seen_plans.add(sig)
                candidates.append(c)
        if len(candidates) >= eff_max_cands:
            break
        if ei < len(extra_cands):
            c = extra_cands[ei]
            ei += 1
            sig = tuple(tuple(s) for s in c.plan)
            if sig not in seen_plans:
                seen_plans.add(sig)
                candidates.append(c)
    report["proposed"] = len(candidates)
    if not candidates or _expired(deadline):
        report["status"] = "no_candidates" if not candidates else "deadline"
        return incumbent, report
    eval_iters = iterations
    if iterations > 0 and (deadline is None or (deadline - time.monotonic()) >= 1.5):
        eval_iters = max(12, iterations)
    use_dense_proxy = (
        eval_iters > 0
        and project_next_day is _ORIGINAL_PROJECT_NEXT_DAY
        and ctx.n_patrols <= 4
        and (deadline is None or deadline - time.monotonic() >= 1.2)
    )
    projected = []
    for decoded in [incumbent] + candidates:
        if _expired(deadline):
            report["status"] = "deadline"
            return incumbent, report
        if use_dense_proxy:
            tomorrow = project_next_day(
                ctx, decoded, seed=seed, iterations=max(0, eval_iters), use_dense_proxy=True
            )
        else:
            tomorrow = project_next_day(ctx, decoded, seed=seed, iterations=max(0, eval_iters))
        report["rollouts"] += 1
        if _expired(deadline) or not tomorrow.result.ok:
            report["status"] = "deadline" if _expired(deadline) else "invalid_projection"
            return incumbent, report
        projected.append(two_day_key(ctx, decoded, tomorrow))
    best_index = max(range(len(projected)), key=projected.__getitem__)
    report.update(status="complete", baseline=list(projected[0]), best=list(projected[best_index]))
    if best_index and projected[best_index] > projected[0]:
        report["selected"] = True
        return candidates[best_index - 1], report
    return incumbent, report
