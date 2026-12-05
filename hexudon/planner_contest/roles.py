"""Chọn vai trò bằng rollout contest; công thức trung tâm là phương án dự phòng."""

import time
from typing import Callable, List, Optional, Sequence, Tuple

from .. import rules
from ..model import AgentState, MatchConfig
from ..simulator import road_status_from_history
from ..planner.roles import (
    RoleCandidate,
    candidates,
    centrality,
)
from ..planner.solution import Weights
from ..traffic import TrafficForecast

_ORIGINAL_CANDIDATES = candidates


def _all_single_tanker_candidates(config: MatchConfig) -> List[RoleCandidate]:
    """Liệt kê tất cả n vị trí đặt 1 xe tiếp nhiên liệu, xếp theo độ trung tâm."""
    n = config.n_agents
    if n < 2:
        return [c for c in candidates(config) if sum(k == rules.REFUEL for k in c.kinds) == 1]
    cen = centrality(config)
    order = sorted(range(n), key=lambda i: cen[i])
    out: List[RoleCandidate] = []
    for idx in order:
        kinds = [rules.PATROL] * n
        kinds[idx] = rules.REFUEL
        out.append(RoleCandidate(kinds, f"1 xe tiếp (agent {idx})"))
    return out


def choose_roles_for_match(
    config_or_num_agents,
    max_fuel: Optional[int] = None,
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> List[int]:
    """
    TẦNG 1: Công thức chọn số lượng xe Roles đầu trận (Thích ứng 3..8 xe):
    - N in [3, 6]: Dùng (N - 1) Patrol + 1 Refuel.
    - Mọi map: đúng một xe tiếp nhiên liệu; rollout chọn xe xuất phát phù hợp nhất.
    - Luôn đặt xe Refuel tại agent có vị trí xuất phát trung tâm nhất (theo centrality(config)).
    """
    if isinstance(config_or_num_agents, MatchConfig):
        cfg = config_or_num_agents
        cen = centrality(cfg)
        order = sorted(range(cfg.n_agents), key=lambda i: cen[i])
        n_refuel = 1
        roles = [rules.PATROL] * cfg.n_agents
        for idx in order[:n_refuel]:
            roles[idx] = rules.REFUEL
        return roles
    else:
        num_agents = config_or_num_agents
        if num_agents <= 6:
            return [rules.PATROL] * (num_agents - 1) + [rules.REFUEL]
        return [rules.PATROL] * (num_agents - 1) + [rules.REFUEL]


def select_roles(
    config: MatchConfig,
    budget_seconds: float = 3.0,
    weights: Optional[Weights] = None,
    seed: int = 0,
    log: Optional[Callable[[str], None]] = None,
    on_candidate: Optional[Callable[[dict], None]] = None,
    iterations_per_day: Optional[int] = None,
) -> Tuple[List[int], List[RoleCandidate]]:
    """Chọn vai trò bằng rollout của chính planner contest.

    Centrality chỉ tạo ứng viên. Quyết định cuối cùng phải nhìn thấy toàn bộ
    trận, vì một xe tiếp ở vị trí trung tâm theo khoảng cách hình học chưa chắc
    là xe tiếp có thể cứu được các tour bị thiếu xăng ở các ngày ngắn.
    """
    log = log or (lambda msg: None)
    started = time.monotonic()
    fallback = choose_roles_for_match(config)
    if budget_seconds <= 0 and iterations_per_day is None:
        return fallback, [RoleCandidate(fallback, "công thức dự phòng")]

    hard_deadline = (
        None if iterations_per_day is not None
        else started + max(0.0, budget_seconds)
    )
    # Exactly one tanker; evaluate all single-tanker starts when time/budget
    # allows (ordered by centrality), reserving enough time to ALNS-refine finalists.
    if candidates is _ORIGINAL_CANDIDATES:
        all_opts = _all_single_tanker_candidates(config)
        if iterations_per_day is None and budget_seconds < 2.5:
            opts = all_opts[:2]
        else:
            opts = all_opts
    else:
        opts = [c for c in candidates(config)
                if sum(kind == rules.REFUEL for kind in c.kinds) == 1]
    if not any(c.kinds == fallback for c in opts):
        opts.append(RoleCandidate(fallback, "1 xe tiếp (dự phòng)"))
    opts.sort(key=lambda c: c.kinds != fallback)

    def tell(cand: RoleCandidate, phase: str, score, days: int) -> None:
        cand.score = tuple(score)
        cand.evaluated = days == config.n_days
        if on_candidate is not None:
            on_candidate(dict(label=cand.label, kinds=list(cand.kinds), score=list(score),
                              phase=phase, days=days))

    first_pass_deadline = hard_deadline
    if hard_deadline is not None and len(opts) > 2:
        p1_frac = 0.60 if budget_seconds >= 4.0 else 0.65
        first_pass_deadline = min(hard_deadline, started + p1_frac * max(0.0, budget_seconds))

    dist_cache: Optional[dict] = {} if iterations_per_day is None else None
    use_fast_scout = bool(
        hard_deadline is not None
        and len(opts) > 2
        and (first_pass_deadline - started) / max(1, len(opts) * config.n_days) <= 0.06
    )

    def _run_rollout(cand_kinds, dl, iters, dw: int = 0, fast_sc: bool = False):
        kwargs = dict(weights=weights, seed=seed, deadline=dl, iterations_per_day=iters)
        if _rollout_contest is _ORIGINAL_ROLLOUT:
            if dist_cache is not None:
                kwargs["dist_cache"] = dist_cache
            if dw > 0:
                kwargs["dense_width"] = dw
            if fast_sc:
                kwargs["fast_scout"] = True
        return _rollout_contest(config, cand_kinds, **kwargs)

    # First pass is cheap and shares smooth/sparse shortest-path tables across candidates.
    for idx, cand in enumerate(opts):
        if hard_deadline is not None and len(opts) > 2:
            now = time.monotonic()
            rem_p1 = max(0.0, first_pass_deadline - now)
            if rem_p1 <= 0.01:
                break
            pass_limit = min(first_pass_deadline, now + rem_p1 / (len(opts) - idx))
        else:
            pass_limit = hard_deadline if idx < 2 else first_pass_deadline
        if pass_limit is not None and time.monotonic() >= pass_limit:
            break
        score, days = _run_rollout(cand.kinds, pass_limit, iterations_per_day, fast_sc=use_fast_scout)
        tell(cand, "contest-rollout", score, days)
        log(f"vai trò {cand.label}: L={score[0]} D={score[1]} Q={score[2]} ({days}/{config.n_days} ngày)")

    ranked = sorted((c for c in opts if c.evaluated), key=lambda c: c.score, reverse=True)
    if not ranked:
        return fallback, opts

    # Select finalists and allocate an equal deterministic refinement pass upfront
    # so wall-clock jitter or slice drift cannot skew finalist comparisons.
    needs_fuel_opt = config.n_days > 0 and any(st > config.fuel_limits for st in config.day_steps)
    heavy_map = len(config.spots) >= 26 or config.n_agents >= 5
    dense_day_floor = 0.55 if needs_fuel_opt else (0.26 if heavy_map else 0.12)
    if len(ranked) <= 2 or iterations_per_day is not None:
        finalists = ranked[:2]
    else:
        remaining = max(0.0, (hard_deadline - time.monotonic()) if hard_deadline else 0.0)
        min_dense_cand = max(1.0, dense_day_floor * config.n_days)
        if remaining >= 2.0 * min_dense_cand:
            max_fin = min(len(ranked), max(2, min(4, int((remaining * 0.92) // min_dense_cand))))
        else:
            max_fin = 2
        finalists = list(ranked[:2])
        best_l, best_d, _ = ranked[0].score
        d_slack = max(4, config.n_days // 2)
        q_pool = sorted(
            (c for c in ranked[2:] if c.score[0] == best_l and c.score[1] >= best_d - d_slack),
            key=lambda c: (-c.score[2], -c.score[1]),
        )
        for c in q_pool:
            if len(finalists) >= max_fin:
                break
            if c not in finalists:
                finalists.append(c)
        for c in ranked[2:]:
            if len(finalists) >= max_fin:
                break
            if c not in finalists:
                finalists.append(c)

    refined_scores = {}
    if iterations_per_day is not None:
        for cand in finalists:
            cand.refined, days = _run_rollout(cand.kinds, None, iterations_per_day)
            if days == config.n_days:
                refined_scores[tuple(cand.kinds)] = cand.refined
            if on_candidate is not None:
                on_candidate(dict(label=cand.label, kinds=list(cand.kinds),
                                  score=list(cand.refined), phase="contest-refine", days=days))
    else:
        remaining = (hard_deadline - time.monotonic()) if hard_deadline else 0
        if remaining > 0.15 and len(finalists) > 1:
            per_cand_budget = (remaining * 0.92) / len(finalists)
            per_day_est = per_cand_budget / max(1, config.n_days)
            use_dense = len(opts) > 2 and per_day_est >= dense_day_floor * 0.92
            dw = (32 if (not heavy_map and not needs_fuel_opt and per_day_est >= 0.28) else 24) if use_dense else 0
            refine_iters = 8 if per_cand_budget >= 0.8 else 4
            for cand in finalists:
                now = time.monotonic()
                if hard_deadline is not None and now >= hard_deadline:
                    break
                slice_deadline = min(hard_deadline, now + per_cand_budget) if hard_deadline else None
                if use_dense:
                    cand.refined, days = _run_rollout(
                        cand.kinds, slice_deadline, None, dw=dw, fast_sc=use_fast_scout
                    )
                else:
                    cand.refined, days = _run_rollout(cand.kinds, slice_deadline, refine_iters)
                if days == config.n_days:
                    refined_scores[tuple(cand.kinds)] = cand.refined
                if on_candidate is not None:
                    on_candidate(dict(label=cand.label, kinds=list(cand.kinds),
                                      score=list(cand.refined), phase="contest-refine", days=days))

    # Compare like with like. Partial refinement (or just one complete finalist)
    # cannot displace the winner of the complete first round.
    chosen = (max(finalists, key=lambda c: refined_scores[tuple(c.kinds)])
              if len(refined_scores) == len(finalists) else ranked[0])

    log(f"chọn vai trò contest: {chosen.label} -> {chosen.kinds}")
    return list(chosen.kinds), opts


def _cached_context(
    config: MatchConfig,
    day: int,
    agents: Sequence[AgentState],
    road_status: dict,
    visited: set,
    weights: Optional[Weights],
    forecast_status: Optional[dict],
    dist_cache: Optional[dict],
    tanker_order_search: bool,
):
    from .engine import make_context

    if dist_cache is None:
        return make_context(
            config,
            day,
            agents,
            road_status,
            [s.stocks for s in config.spots],
            visited,
            weights=weights,
            forecast_status=forecast_status,
            tanker_order_search=tanker_order_search,
        )

    from ..pathing import DayGraph, DistTable, dijkstra
    from ..planner.solution import LegBook, build_context
    from .objective import default_contest_weights

    base_sources = {s.pos for s in config.spots} | set(config.agent_starts)
    req_sources = sorted(base_sources | {a.pos for a in agents})

    def get_dists(status_map: dict, need_fuel: bool):
        key = tuple(sorted((c, v) for c, v in status_map.items() if v != rules.SMOOTH))
        entry = dist_cache.get(key)
        if entry is None:
            graph = DayGraph(config, status_map)
            dist_step = DistTable(graph, req_sources, "step")
            dist_fuel = DistTable(graph, req_sources, "fuel") if need_fuel else None
            entry = [graph, dist_step, dist_fuel]
            dist_cache[key] = entry
        else:
            graph, dist_step, dist_fuel = entry
            if need_fuel and dist_fuel is None:
                dist_fuel = DistTable(graph, req_sources, "fuel")
                entry[2] = dist_fuel
            missing = [src for src in req_sources if not dist_step.has(src)]
            for src in missing:
                d1, d2, pred = dijkstra(graph, src, graph.step_cost, graph.fuel_cost)
                dist_step.dist[src] = d1
                dist_step.alt[src] = d2
                dist_step.pred[src] = pred
                if dist_fuel is not None:
                    f1, f2, fpred = dijkstra(graph, src, graph.fuel_cost, graph.step_cost)
                    dist_fuel.dist[src] = f1
                    dist_fuel.alt[src] = f2
                    dist_fuel.pred[src] = fpred
        return entry[1], entry[2]

    dist_step, dist_fuel = get_dists(road_status, True)
    book = LegBook(config, dist_step, dist_fuel)
    dist_next = None
    if forecast_status is not None and day + 1 < config.n_days:
        dist_next, _ = get_dists(forecast_status, False)
    effective_weights = weights or default_contest_weights()
    ctx = build_context(
        config=config,
        day=day,
        agents=agents,
        road_status=road_status,
        stocks=[s.stocks for s in config.spots],
        visited_brands=visited,
        book=book,
        dist_step=dist_step,
        dist_next=dist_next,
        weights=effective_weights,
    )
    ctx.tanker_order_search = tanker_order_search
    return ctx


def _scout_day(ctx, seed: int, fast: bool):
    from .engine import safe_solution

    if not fast:
        return safe_solution(ctx, seed=seed)
    import random
    from .construct import add_fuel_meets, construct_master
    from .decoder import decode

    sol = construct_master(ctx, random.Random(seed))
    dec = decode(ctx, sol)
    if (not dec.result.ok or dec.truncated > 0) and ctx.n_cars > 0:
        sol = add_fuel_meets(ctx, sol, max_rounds=1)
        dec = decode(ctx, sol)
    if dec.result.ok:
        return sol, dec
    return safe_solution(ctx, seed=seed)


def _rollout_contest(
    config: MatchConfig,
    kinds: Sequence[int],
    weights: Optional[Weights],
    seed: int,
    deadline: Optional[float],
    iterations_per_day: Optional[int],
    dist_cache: Optional[dict] = None,
    dense_width: int = 0,
    fast_scout: bool = False,
) -> Tuple[Tuple[int, int, int], int]:
    """Carry position/fuel across days; reset stocks each day, as in the simulator.

    Traffic here is our own contribution divided by the configured team count;
    opponent routes are unknown. Forecasting is used for terminal valuation.
    """
    from .engine import plan_day
    from .objective import day_rank, is_ld_preserving
    from .team_dense import improve_team_dense, is_safe_team_q_upgrade

    agents = [AgentState(kinds[i], config.agent_starts[i], config.fuel_limits)
              for i in range(config.n_agents)]
    visited = set()
    daily_types = 0
    servings = 0
    status = {c: rules.SMOOTH for c in config.road_cells}
    history = []
    days_done = 0

    for day in range(config.n_days):
        if deadline is not None and time.monotonic() >= deadline:
            break
        use_tanker_opt = dense_width > 0 or iterations_per_day is not None
        # Role rollouts do not enable lookahead; skipping forecast DistTable saves ~24ms/day.
        ctx = _cached_context(
            config,
            day,
            agents,
            status,
            visited,
            weights=weights,
            forecast_status=None,
            dist_cache=dist_cache,
            tanker_order_search=use_tanker_opt,
        )
        if deadline is not None and time.monotonic() >= deadline:
            break
        if dense_width > 0:
            from .local_search import shortcut_and_fill

            rem_days = max(1, config.n_days - day)
            sol0, dec0 = _scout_day(ctx, seed + day, fast=fast_scout)
            if deadline is None:
                day_dl = None
            else:
                rem_budget = max(0.0, deadline - time.monotonic())
                slice_s = max(0.03, (rem_budget / rem_days) * 0.90)
                day_dl = time.monotonic() + slice_s
            cand_sol, cand_dec = improve_team_dense(
                ctx, sol0, dec0, deadline=day_dl, width=dense_width, fast_proxy=True,
            )
            decoded = dec0
            if (
                is_ld_preserving(ctx, dec0, cand_dec)
                and day_rank(ctx, cand_dec) > day_rank(ctx, dec0)
                and (
                    day_rank(ctx, cand_dec)[:3] > day_rank(ctx, dec0)[:3]
                    or is_safe_team_q_upgrade(ctx, dec0, cand_dec)
                )
            ):
                sol0, decoded = cand_sol, cand_dec
            if day_dl is None or time.monotonic() < day_dl:
                _, sf_dec = shortcut_and_fill(
                    ctx, sol0, decoded, deadline=day_dl, max_passes=1, max_inserts=6, allow_safe_drop=True,
                )
                if (
                    is_ld_preserving(ctx, decoded, sf_dec)
                    and day_rank(ctx, sf_dec) > day_rank(ctx, decoded)
                    and (
                        day_rank(ctx, sf_dec)[:3] > day_rank(ctx, decoded)[:3]
                        or is_safe_team_q_upgrade(ctx, decoded, sf_dec)
                    )
                ):
                    decoded = sf_dec
        elif iterations_per_day is None:
            _, decoded = _scout_day(ctx, seed + day, fast=fast_scout)
        else:
            rem_days = max(1, config.n_days - day)
            day_deadline = None if deadline is None else min(
                deadline, time.monotonic() + max(0.05, (deadline - time.monotonic()) / rem_days)
            )
            decoded = plan_day(
                ctx, deadline=day_deadline, seed=seed + day,
                max_iterations=iterations_per_day,
                enable_dense=False,
                enable_q_polish=False,
            )
        result = decoded.result
        if not result.ok or (deadline is not None and time.monotonic() >= deadline):
            break
        visited |= result.brands
        daily_types += len(result.brands)
        servings += result.servings
        agents = [AgentState(kinds[i], result.end_pos[i], result.end_fuel[i])
                  for i in range(config.n_agents)]
        old_status = status
        history.append(result.stay)
        status = road_status_from_history(config, history)
        days_done += 1
    return (len(visited), daily_types, servings), days_done


_ORIGINAL_ROLLOUT = _rollout_contest
