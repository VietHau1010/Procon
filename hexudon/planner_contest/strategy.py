"""Bộ nhớ trận và điều phối chiến lược Contest (Master Cycle TSP + ALNS + Multi-Tier Optimization)."""

import time
from typing import Callable, Dict, List, Optional, Sequence, Set

from .. import rules
from ..model import AgentState, DayState, MatchConfig
from ..planner.strategy import (
    DEFAULT_NET_MARGIN,
    DEFAULT_ROLE_SECONDS,
    DEFAULT_SEARCH_SECONDS,
    MAX_SUBMITS_PER_DAY,
    RESUBMIT_MIN_GAIN,
    MatchStrategist as BaseMatchStrategist,
)
from ..planner.solution import Weights
from ..traffic import TrafficForecast, counts_from_positions
from .decoder import Decoded
from .detours import polish_same_state
from .engine import make_context, plan_day
from .objective import default_contest_weights, lexicographic_gain
from .roles import choose_roles_for_match, select_roles as select_contest_roles
from .bounds import day_bounds

_ORIGINAL_BASE_SELECT_ROLES = BaseMatchStrategist.select_roles


class MatchStrategist(BaseMatchStrategist):
    """Strategist sử dụng ALNS tối ưu hoá theo 5 tầng chiến thuật contest."""

    def __init__(
        self,
        config: MatchConfig,
        weights: Optional[Weights] = None,
        search_seconds: Optional[float] = 2.0,
        net_margin: float = DEFAULT_NET_MARGIN,
        role_seconds: Optional[float] = DEFAULT_ROLE_SECONDS,
        seed: int = 0,
        log: Optional[Callable[[str], None]] = None,
        emit: Optional[Callable[[str, dict], None]] = None,
        search_iterations: Optional[int] = None,
        role_iterations: Optional[int] = None,
        enable_dense: bool = True,
        fast_roles: bool = False,
        enable_lookahead: bool = False,
        enable_tanker_search: bool = True,
        enable_segment_v1: bool = False,
        enable_early_stop: bool = True,
    ):
        contest_w = weights or default_contest_weights()
        super().__init__(
            config=config,
            weights=contest_w,
            search_seconds=search_seconds,
            net_margin=net_margin,
            role_seconds=role_seconds,
            seed=seed,
            log=log,
            emit=emit,
            search_iterations=search_iterations,
            role_iterations=role_iterations,
        )
        self.enable_segment_v1 = enable_segment_v1
        self.enable_dense = enable_dense
        self.fast_roles = fast_roles
        self.enable_lookahead = enable_lookahead
        self.enable_tanker_search = enable_tanker_search
        self.enable_early_stop = enable_early_stop
        self._prev_others: Optional[List[List[int]]] = None

    def select_roles(
        self, budget_seconds: Optional[float] = None, cap_by_start: bool = True
    ) -> List[int]:
        """Chọn cấu hình xe bằng rollout contest, giới hạn bởi cửa sổ trước trận."""
        if self.fast_roles:
            self.kinds = choose_roles_for_match(self.config)
            self.forecast = TrafficForecast(
                self.config,
                n_patrols=max(1, sum(k == rules.PATROL for k in self.kinds)),
                pop=self.forecast.pop,
            )
            return list(self.kinds)
        if BaseMatchStrategist.select_roles is not _ORIGINAL_BASE_SELECT_ROLES:
            if budget_seconds is None and cap_by_start:
                return super().select_roles()
            return super().select_roles(budget_seconds=budget_seconds, cap_by_start=cap_by_start)

        budget = self.role_seconds if budget_seconds is None else budget_seconds
        if budget is None:
            budget = DEFAULT_ROLE_SECONDS
        if cap_by_start and self.role_iterations is None:
            if self.config.starts_at:
                cap = self.config.starts_at - time.time() - self.net_margin
            else:
                search = (self.search_seconds if self.search_seconds is not None
                          else self.config.seconds_of_day(0) - self.net_margin)
                cap = self.config.seconds_of_day(0) - self.net_margin - search
            budget = max(0.0, min(budget, cap))

        kinds, _ = select_contest_roles(
            self.config,
            budget_seconds=budget,
            weights=self.weights,
            seed=self.seed,
            log=self.log,
            on_candidate=(lambda row: self.emit("roles_candidate", row)) if self.emit else None,
            iterations_per_day=self.role_iterations,
        )
        if sum(kind == rules.REFUEL for kind in kinds) != 1:
            self.log("cấu hình role không có đúng một xe tiếp; dùng phương án dự phòng một xe")
            kinds = choose_roles_for_match(self.config)
        self.kinds = kinds
        self.forecast = TrafficForecast(
            self.config,
            n_patrols=max(1, sum(1 for k in kinds if k == rules.PATROL)),
            pop=self.forecast.pop,
        )
        n_cars = sum(1 for k in kinds if k == rules.REFUEL)
        self.log(
            f"chọn vai trò contest: {n_cars} xe tiếp nhiên liệu / {len(kinds)} agent -> {kinds}"
        )
        if self.emit is not None:
            self.emit("roles_chosen", {"kinds": list(kinds)})
        return kinds

    def _forecast_for_today(self, state: DayState, status: Dict[int, int], steps: int) -> Dict[int, int]:
        """Dự báo trạng thái đường ngày mai có tính đến vị trí và mức hoạt động của đối thủ."""
        cfg = self.config
        others = state.others or []
        active_positions: List[int] = []
        active_teams = 0
        for idx, team in enumerate(others):
            pos_list = [a.pos for a in team]
            prev = self._prev_others[idx] if self._prev_others and idx < len(self._prev_others) else None
            moved_from_start = any(p != s for p, s in zip(pos_list, cfg.agent_starts))
            moved_from_prev = prev is not None and pos_list != prev
            if state.day == 0 or moved_from_start or moved_from_prev:
                active_teams += 1
                active_positions.extend(pos_list)

        forecast = self.forecast
        if state.day >= 1 and others and cfg.players > 1:
            active_ratio = min(1.0, (1 + active_teams) / max(1, cfg.players))
            forecast = TrafficForecast(
                cfg,
                n_patrols=max(1, sum(1 for k in self.kinds if k == rules.PATROL)),
                expected_passes=self.forecast.expected_passes * active_ratio,
                pop=self.forecast.pop,
            )

        opponents_parked = counts_from_positions(active_positions, cfg.road_cells)
        return forecast.predict(
            status,
            self.status_yesterday,
            opponents_parked=opponents_parked,
            steps_today=steps,
            own_stay_yesterday=self.own_stay_yesterday,
            floor_today=state.day == 1,
        )

    def record(self, state: DayState, decoded: Decoded, status: Dict[int, int]) -> None:
        if state.others:
            self._prev_others = [[a.pos for a in team] for team in state.others]
        super().record(state, decoded, status)

    def plan_day(
        self,
        state: DayState,
        deadline: Optional[float] = None,
        submit: Optional[Callable[[List[List[int]]], bool]] = None,
        steps_override: Optional[int] = None,
        record: bool = True,
    ) -> Decoded:
        cfg = self.config
        started = time.monotonic()
        self.reconcile(state)

        agents = [AgentState(a.kind, a.pos, a.fuel) for a in state.agents]
        server_kinds = [a.kind for a in state.agents]
        if server_kinds and server_kinds != self.kinds[: len(server_kinds)]:
            self.log(f"lệch vai trò: ta {self.kinds}, server {server_kinds}; theo server")
            self.kinds = list(server_kinds)

        status = dict(state.road_status)
        steps = int(steps_override) if steps_override else cfg.steps_of_day(state.day)
        forecast_status = self._forecast_for_today(state, status, steps)
        ctx = make_context(
            cfg,
            state.day,
            agents,
            status,
            [s.stocks for s in cfg.spots],
            self.visited_brands,
            weights=self.weights,
            forecast_status=forecast_status,
            steps_override=steps_override,
            tanker_order_search=self.enable_tanker_search,
        )
        if self.emit is not None:
            self.emit("day_bounds", dict(day=state.day, **day_bounds(ctx)))

        if deadline is None and (self.search_iterations is None or state.ends_at is not None):
            deadline = time.monotonic() + self.budget_for(state)
        max_iterations = (
            self.search_iterations if self.search_iterations is not None else 1_000_000
        )

        sent = {"count": 0, "decoded": None, "gain": None}
        lookahead_selected = {"value": False}
        self.last_sent = None
        on_safe, hooks = self._watch(state, agents, status, ctx.steps, started)

        def offer(decoded: Decoded, final: bool) -> None:
            if submit is None:
                return
            limit = MAX_SUBMITS_PER_DAY if final else MAX_SUBMITS_PER_DAY - 1
            if sent["count"] >= limit:
                return
            gain = lexicographic_gain(ctx, decoded.result)
            last = sent["decoded"]
            if last is not None:
                if gain < sent["gain"]:
                    # Never overwrite a real L/D/Q improvement with a higher
                    # heuristic score. Q is a contest tier too, not just L/D.
                    return
                if gain == sent["gain"]:
                    if ctx.days_left <= 0:
                        return
                    if not (
                        (final and lookahead_selected["value"] and decoded.plan != last.plan)
                        or decoded.score >= last.score + 1.0 * ctx.weights.B
                    ):
                        return
                elif not final and sent["count"] >= 1:
                    # Save intermediate submit slot during the initial 0.4s burst
                    # unless L or D strictly increased.
                    if gain[:2] == sent["gain"][:2] and (time.monotonic() - started) < 0.4:
                        return
            sent["count"] += 1
            if submit(decoded.plan):
                sent["decoded"] = decoded
                sent["gain"] = gain
                self.last_sent = decoded

        def on_plan(decoded: Decoded):
            nonlocal on_safe
            if on_safe is not None:
                on_safe(decoded)
                on_safe = None
            offer(decoded, final=True)

        def on_lookahead(report):
            lookahead_selected["value"] = report["selected"]
            self.log(f"lookahead: {report}")
            if self.emit is not None:
                self.emit("lookahead", dict(day=state.day, **report))

        use_early_stop = self.enable_early_stop and self.search_iterations is None and deadline is not None
        best = plan_day(
            ctx,
            deadline=deadline,
            seed=self.seed,
            on_plan=on_plan,
            on_improve=lambda decoded: offer(decoded, final=False),
            max_iterations=max_iterations,
            enable_dense=self.enable_dense,
            enable_lookahead=self.enable_lookahead,
            on_lookahead=on_lookahead if self.enable_lookahead else None,
            early_stop=use_early_stop,
            **hooks,
        )
        applied = best if submit is None or sent["decoded"] is None else sent["decoded"]
        # Only polish after the baseline decision. A refused extra submission
        # leaves the previously accepted plan and match memory intact.
        can_resubmit = sent["decoded"] is not None and sent["count"] < MAX_SUBMITS_PER_DAY
        if self.enable_segment_v1 and (submit is None or can_resubmit):
            improved = polish_same_state(ctx, applied, deadline)
            if improved is not applied:
                if submit is None:
                    applied = improved
                elif deadline is None or time.monotonic() < deadline:
                    offer(improved, final=True)
                    applied = sent["decoded"]
        if record:
            self.record(state, applied, status)
        return applied
