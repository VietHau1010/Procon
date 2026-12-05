"""Điều phối lập kế hoạch một ngày theo chiến thuật contest mới."""

import time
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from ..model import AgentState, MatchConfig
from ..pathing import DayGraph, DistTable, LegBook
from ..planner.solution import DayContext, DaySolution, Weights, build_context
from .alns import improve
from .bounds import reachable_brand_targets
from .construct import construct
from .decoder import Decoded, decode
from .objective import (
    coverage_key, day_rank, default_contest_weights, is_ld_preserving, is_safe_q_upgrade, score_day,
)
from .polish import fill_idle_suffixes
from .coverage import rescue_coverage, rescue_servings
from .dense_search import abundant, improve_beam_mixed, improve_dense
from .detours import improve_detours, improve_final_team, polish_same_state
from .local_search import shortcut_and_fill
from .team_dense import improve_team_dense, is_safe_team_q_upgrade


def make_context(
    config: MatchConfig,
    day: int,
    agents: Sequence[AgentState],
    road_status: Dict[int, int],
    stocks: Sequence[int],
    visited_brands: Set[int],
    weights: Optional[Weights] = None,
    forecast_status: Optional[Dict[int, int]] = None,
    steps_override: Optional[int] = None,
    tanker_order_search: bool = False,
) -> DayContext:
    """Dựng ngữ cảnh ngày, kèm các bảng khoảng cách và trọng số contest tối ưu."""
    graph = DayGraph(config, road_status)
    sources = sorted({s.pos for s in config.spots} | {a.pos for a in agents})
    dist_step = DistTable(graph, sources, "step")
    dist_fuel = DistTable(graph, sources, "fuel")
    book = LegBook(config, dist_step, dist_fuel)
    dist_next = None
    if forecast_status is not None and day + 1 < config.n_days:
        dist_next = DistTable(DayGraph(config, forecast_status), sources, "step")
    effective_weights = weights or default_contest_weights()
    ctx = build_context(
        config=config,
        day=day,
        agents=agents,
        road_status=road_status,
        stocks=stocks,
        visited_brands=visited_brands,
        book=book,
        dist_step=dist_step,
        dist_next=dist_next,
        weights=effective_weights,
        steps_override=steps_override,
    )
    ctx.tanker_order_search = tanker_order_search
    return ctx


def safe_solution(ctx: DayContext, seed: int = 0) -> Tuple[DaySolution, Decoded]:
    """Nghiệm an toàn: dựng bằng construct nâng cấp (Master Cycle + Brand Coverage + Hub Rendezvous + greedy fill)."""
    import random

    sol = construct(ctx, random.Random(seed))
    return sol, decode(ctx, sol)


def safe_plan(ctx: DayContext, seed: int = 0) -> Decoded:
    """Bài an toàn: gửi ngay cho server."""
    return safe_solution(ctx, seed)[1]


def plan_day(
    ctx: DayContext,
    deadline: Optional[float] = None,
    seed: int = 0,
    on_plan: Optional[Callable[[Decoded], None]] = None,
    max_iterations: int = 1_000_000,
    on_better: Optional[Callable[[Decoded], None]] = None,
    on_progress: Optional[Callable[[dict], None]] = None,
    on_improve: Optional[Callable[[Decoded], None]] = None,
    enable_dense: bool = True,
    enable_lookahead: bool = False,
    on_lookahead: Optional[Callable[[dict], None]] = None,
    early_stop: bool = False,
    enable_q_polish: bool = True,
) -> Decoded:
    """Lập kế hoạch một ngày: khóa trần L/D trước, ALNS có early-stop an toàn, rồi vét trần Q."""
    started = time.monotonic()
    sol, first = safe_solution(ctx, seed)
    if on_plan is not None:
        on_plan(first)
    if deadline is not None and time.monotonic() >= deadline:
        return first
    best_seen = {"key": day_rank(ctx, first)}
    reachable_new, reachable_daily, q_upper = reachable_brand_targets(ctx)
    target_brands = reachable_new | reachable_daily

    def better(_sol, decoded: Decoded):
        dr = day_rank(ctx, decoded)
        if dr > best_seen["key"]:
            best_seen["key"] = dr
            if on_better is not None:
                on_better(decoded)
            if on_improve is not None:
                on_improve(decoded)

    # Seed with joint team orienteering & outlier-drop TSP before ALNS so
    # strong high-Q routes publish fast and ALNS refines from a higher floor.
    team_archive: List[Decoded] = []
    start_sol, start_dec = sol, first
    if (
        enable_dense
        and max_iterations > 0
        and (deadline is None or deadline - time.monotonic() >= 1.2)
    ):
        t_rem = max(0.0, deadline - time.monotonic()) if deadline is not None else 2.5
        team_dl = time.monotonic() + min(6.2, max(0.35, t_rem * 0.25))
        cand_sol, cand_dec = improve_team_dense(
            ctx, start_sol, start_dec, deadline=team_dl, extra_out=team_archive,
        )
        if (
            is_ld_preserving(ctx, start_dec, cand_dec)
            and day_rank(ctx, cand_dec) > day_rank(ctx, start_dec)
            and (
                day_rank(ctx, cand_dec)[:3] > day_rank(ctx, start_dec)[:3]
                or is_safe_team_q_upgrade(ctx, start_dec, cand_dec)
            )
        ):
            start_sol, start_dec = cand_sol, cand_dec
            better(start_sol, start_dec)

    # Reserve a bounded tail window for deterministic Q-ceiling and lookahead passes.
    work_deadline = deadline
    use_lookahead = enable_lookahead and ctx.days_left > 0
    total_budget = max(0.0, deadline - started) if deadline is not None else None
    if use_lookahead and deadline is not None:
        remaining = max(0.0, deadline - time.monotonic())
        use_lookahead = remaining >= 1.5
        if use_lookahead:
            la_reserve = min(2.8, remaining * 0.16) if remaining >= 6.0 else min(1.8, remaining * 0.14)
            work_deadline = deadline - la_reserve
    search_deadline = work_deadline
    if work_deadline is not None:
        remaining = max(0.0, work_deadline - time.monotonic())
        reserve = min(0.35, remaining * 0.15)
        if enable_dense:
            cap_res = 4.5 if abundant(ctx) else 4.0
            reserve = min(cap_res, remaining * 0.22) if remaining >= 16 else min(1.6, remaining * 0.2)
        search_deadline = work_deadline - reserve

    multi_refuel = ctx.n_cars > 0 and ctx.steps > ctx.config.fuel_limits
    alns_min_s = min(3.0 if multi_refuel else 2.2, max(0.8, total_budget * 0.20)) if total_budget is not None else 1.0
    alns_plateau_s = min(3.4 if multi_refuel else 2.2, max(0.9, total_budget * (0.20 if multi_refuel else 0.14))) if total_budget is not None else 1.5
    alns_max_ld_s = min(12.5 if multi_refuel else 8.0, max(1.8, total_budget * (0.45 if multi_refuel else 0.35))) if total_budget is not None else None
    result = improve(
        ctx,
        start=start_sol,
        deadline=search_deadline,
        max_iterations=max_iterations,
        seed=seed,
        on_better=better,
        on_progress=on_progress,
        early_stop=early_stop,
        target_brands=target_brands,
        q_upper=q_upper,
        min_seconds=alns_min_s,
        plateau_seconds=alns_plateau_s,
        max_ld_met_seconds=alns_max_ld_s,
    )
    final = first
    final_solution = sol
    for cand_s, cand_d in ((start_sol, start_dec), (result.solution, result.decoded)):
        if is_ld_preserving(ctx, final, cand_d) and day_rank(ctx, cand_d) > day_rank(ctx, final):
            if day_rank(ctx, cand_d)[:3] > day_rank(ctx, final)[:3] or is_safe_team_q_upgrade(ctx, final, cand_d):
                final, final_solution = cand_d, cand_s
    rescue_evals = 128 if enable_q_polish else 16
    final_solution, final = rescue_coverage(
        ctx, final_solution, final, deadline=work_deadline, max_evaluations=rescue_evals
    )

    # Cap post-ALNS Q passes when early_stop kicked in with plenty of day clock left.
    finish_deadline = work_deadline
    if early_stop and work_deadline is not None:
        cap_tail = max(1.0, min(9.0, (total_budget or 9.0) * 0.35, 2.5 * max(1, ctx.n_patrols)))
        finish_deadline = min(work_deadline, time.monotonic() + cap_tail)
    elif work_deadline is None and max_iterations == 0:
        finish_deadline = time.monotonic() + 0.08

    def _keep_if_better(prev: Decoded, cand: Decoded) -> Decoded:
        if not is_ld_preserving(ctx, prev, cand):
            return prev
        cr, pr = day_rank(ctx, cand), day_rank(ctx, prev)
        if cr <= pr:
            return prev
        if cr[:3] == pr[:3] and cr[3] > pr[3] and not is_safe_team_q_upgrade(ctx, prev, cand):
            return prev
        return cand

    def _apply_pair(pair_fn, custom_deadline=None, **kwargs):
        nonlocal final_solution, final
        dl = finish_deadline if custom_deadline is None else custom_deadline
        cand_sol, cand_dec = pair_fn(ctx, final_solution, final, deadline=dl, **kwargs)
        kept = _keep_if_better(final, cand_dec)
        if kept is cand_dec:
            final_solution, final = cand_sol, cand_dec

    def _detour_ok(result):
        cand = Decoded(final.plan, result, score_day(ctx, result))
        cr, pr = day_rank(ctx, cand), day_rank(ctx, final)
        return cr[:3] >= pr[:3] and is_safe_team_q_upgrade(ctx, final, cand)

    def _run_solution_round(round_idx: int) -> None:
        if enable_q_polish:
            _apply_pair(
                shortcut_and_fill,
                max_passes=3 if (total_budget or 0) >= 10.0 else 2,
                max_inserts=12 if (total_budget or 0) >= 10.0 else 8,
                allow_safe_drop=True,
            )
        if enable_dense:
            if round_idx == 0:
                _apply_pair(improve_dense)
            if not abundant(ctx) and (round_idx == 0 or finish_deadline is None or finish_deadline - time.monotonic() >= 1.2):
                bm_dl = (None if finish_deadline is None
                         else min(finish_deadline, time.monotonic() + (0.9 if start_dec is not first else 1.8)))
                _apply_pair(improve_beam_mixed, custom_deadline=bm_dl)
        if enable_q_polish:
            evals = 192 if (total_budget or 0) >= 12.0 else 96
            _apply_pair(rescue_servings, max_evaluations=evals, allow_safe_drop=True)

    def _run_plan_round() -> None:
        nonlocal final
        if not enable_q_polish:
            return
        final = _keep_if_better(final, fill_idle_suffixes(ctx, final, deadline=finish_deadline))
        if finish_deadline is None or time.monotonic() < finish_deadline:
            detour_dl = finish_deadline
            if detour_dl is not None and ctx.days_left > 0:
                rem = max(0.0, detour_dl - time.monotonic())
                detour_dl = min(detour_dl, time.monotonic() + max(0.4, min(4.5, rem * 0.55)))
            det_width = 48 if (detour_dl is None or detour_dl - time.monotonic() >= 1.2) else 24
            det = improve_detours(
                ctx, final, deadline=detour_dl, width=det_width,
                continuation_ok=_detour_ok if ctx.days_left > 0 else None,
            )
            final = _keep_if_better(final, det)
            if ctx.days_left == 0 and (finish_deadline is None or time.monotonic() < finish_deadline):
                ft = improve_final_team(ctx, final, deadline=finish_deadline)
                final = _keep_if_better(final, ft)
            if finish_deadline is None or time.monotonic() < finish_deadline:
                pol = polish_same_state(ctx, final, deadline=finish_deadline)
                final = _keep_if_better(final, pol)

    q_before_sol = final.result.servings
    _run_solution_round(0)
    if (final.result.servings > q_before_sol
            and total_budget is not None and total_budget >= 12.0
            and (q_upper is None or final.result.servings < q_upper)
            and finish_deadline is not None and finish_deadline - time.monotonic() >= 2.0):
        q_a0 = final.result.servings
        _run_solution_round(1)
        if (final.result.servings > q_a0
                and (q_upper is None or final.result.servings < q_upper)
                and finish_deadline - time.monotonic() >= 2.0):
            _run_solution_round(2)

    q_before_plan = final.result.servings
    _run_plan_round()
    if (final.result.servings > q_before_plan
            and total_budget is not None and total_budget >= 12.0
            and (q_upper is None or final.result.servings < q_upper)
            and finish_deadline is not None and finish_deadline - time.monotonic() >= 1.2):
        q_b0 = final.result.servings
        _run_plan_round()
        if (final.result.servings > q_b0
                and (q_upper is None or final.result.servings < q_upper)
                and finish_deadline - time.monotonic() >= 1.2):
            _run_plan_round()

    if use_lookahead:
        from .lookahead import choose_terminal_plan
        merged_extras = tuple(result.terminal_archive) + tuple(team_archive)
        if merged_extras:
            la_cand, report = choose_terminal_plan(
                ctx, final, deadline=deadline, seed=seed,
                extra_candidates=merged_extras,
            )
        else:
            la_cand, report = choose_terminal_plan(ctx, final, deadline=deadline, seed=seed)
        if (is_ld_preserving(ctx, final, la_cand)
                and la_cand.result.servings >= final.result.servings
                and day_rank(ctx, la_cand)[:3] >= day_rank(ctx, final)[:3]
                and (la_cand.result.servings > final.result.servings
                     or day_rank(ctx, la_cand) >= day_rank(ctx, first))):
            final = la_cand
            if report.get("selected") and (deadline is None or deadline - time.monotonic() >= 0.25):
                pol_dl = None if deadline is None else min(deadline, time.monotonic() + 0.35)
                final = _keep_if_better(final, polish_same_state(ctx, final, deadline=pol_dl))
        if on_lookahead is not None:
            on_lookahead(report)

    if not is_ld_preserving(ctx, first, final) or day_rank(ctx, final) < day_rank(ctx, first):
        final = first
    if on_plan is not None and final is not first:
        on_plan(final)
    return final
