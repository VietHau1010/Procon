"""ALNS thích ứng cho chiến thuật contest:
- Sử dụng destroy_chain_dup_safe (chỉ xoá khi kho udon đã cạn, bảo toàn platooning).
- Kết nối trực tiếp với contest construct, repair và decoder.
- Chạy anytime, luôn trả về nghiệm hợp lệ với điểm tối ưu.
"""

import random
import time
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from ..planner.solution import DayContext, DaySolution, Meet
from .construct import add_fuel_meets, construct, repair
from .decoder import Decoded, decode
from .objective import coverage_key, day_rank, is_safe_q_upgrade

DESTROY_OPS = ("random", "zero_gain", "related", "brand_dup", "tail", "meet_toggle", "patrol_tail")
REPAIR_OPS = ("greedy", "regret", "coverage")

REWARD_BEST = 8.0
REWARD_BETTER = 4.0
REWARD_ACCEPT = 1.0
WEIGHT_DECAY = 0.8
WEIGHT_FLOOR = 0.1
ADAPT_EVERY = 50
RRT_BAND = 0.25
RESTART_AFTER = 500


def _remove_stops(sol: DaySolution, victims: Sequence[Tuple[int, int]]) -> DaySolution:
    """Bỏ các điểm dừng (slot, chỉ số); điểm hẹn và lệnh đợi đi theo điểm dừng của chúng."""
    by_patrol: Dict[int, set] = {}
    for slot, idx in victims:
        by_patrol.setdefault(slot, set()).add(idx)

    new_tours: List[List[int]] = []
    remap: Dict[Tuple[int, int], int] = {}
    for slot, tour in enumerate(sol.tours):
        v = by_patrol.get(slot, set())
        cur = []
        for idx, spot in enumerate(tour):
            if idx in v:
                remap[(slot, idx)] = -1
            else:
                remap[(slot, idx)] = len(cur)
                cur.append(spot)
        new_tours.append(cur)

    new_meets = []
    for m in sol.meets:
        if m.stop_idx < 0:
            new_meets.append(m)
            continue
        new_idx = remap.get((m.patrol, m.stop_idx), -1)
        if new_idx >= 0:
            new_meets.append(Meet(m.patrol, new_idx, m.car))

    new_waits = {}
    for (s, idx), w in sol.waits.items():
        if idx < 0:
            # Start-of-day refuel waits have no tour stop to remap. Dropping
            # them can remove the only fuel rescue for a stranded patrol.
            new_waits[(s, idx)] = w
            continue
        new_idx = remap.get((s, idx), -1)
        if new_idx >= 0:
            new_waits[(s, new_idx)] = w
    return DaySolution(tours=new_tours, meets=new_meets, waits=new_waits)


def destroy_random(ctx: DayContext, sol: DaySolution, rng: random.Random, q: int) -> DaySolution:
    stops = sol.stops()
    if not stops:
        return sol
    return _remove_stops(sol, rng.sample(stops, min(q, len(stops))))


def destroy_zero_gain(ctx: DayContext, sol: DaySolution, rng: random.Random, q: int) -> DaySolution:
    counts: Dict[int, int] = {}
    for tour in sol.tours:
        for spot in tour:
            counts[spot] = counts.get(spot, 0) + 1
    zero_gain = []
    for slot, tour in enumerate(sol.tours):
        for idx, spot in enumerate(tour):
            if counts[spot] > ctx.stocks[spot]:
                zero_gain.append((slot, idx))
    if not zero_gain:
        return destroy_random(ctx, sol, rng, q)
    rng.shuffle(zero_gain)
    return _remove_stops(sol, zero_gain[:q])


def destroy_related(ctx: DayContext, sol: DaySolution, rng: random.Random, q: int) -> DaySolution:
    stops = sol.stops()
    if not stops:
        return sol
    seed_slot, seed_idx = rng.choice(stops)
    seed_cell = ctx.spot_cells[sol.tours[seed_slot][seed_idx]]
    scored = []
    for slot, idx in stops:
        cell = ctx.spot_cells[sol.tours[slot][idx]]
        scored.append((ctx.dist_step.cost(seed_cell, cell), slot, idx))
    scored.sort()
    victims = [(slot, idx) for _, slot, idx in scored[:q]]
    return _remove_stops(sol, victims)


def destroy_chain_dup_safe(ctx: DayContext, sol: DaySolution, rng: random.Random, q: int) -> DaySolution:
    """Chỉ bỏ điểm dừng nếu quán đó đã được ghé thăm vượt quá lượng kho dự trữ."""
    counts: Dict[int, int] = {}
    for tour in sol.tours:
        for spot in tour:
            counts[spot] = counts.get(spot, 0) + 1
    victims = []
    for slot, tour in enumerate(sol.tours):
        for idx, spot in enumerate(tour):
            if counts[spot] > ctx.stocks[spot]:
                victims.append((slot, idx))
    if not victims:
        return destroy_random(ctx, sol, rng, q)
    rng.shuffle(victims)
    return _remove_stops(sol, victims[:q])


def destroy_tail(ctx: DayContext, sol: DaySolution, rng: random.Random, q: int) -> DaySolution:
    non_empty = [s for s, t in enumerate(sol.tours) if t]
    if not non_empty:
        return sol
    slot = rng.choice(non_empty)
    k = min(q, len(sol.tours[slot]))
    victims = [(slot, len(sol.tours[slot]) - 1 - i) for i in range(k)]
    return _remove_stops(sol, victims)


def destroy_brand_dup(ctx: DayContext, sol: DaySolution, rng: random.Random, q: int) -> DaySolution:
    """Xoá các điểm dừng dư thừa của chuỗi đã có nhiều xe ghé (giải phóng bước để tăng Q/phủ thiếu)."""
    brand_counts: Dict[int, int] = {}
    for tour in sol.tours:
        for spot in tour:
            b = ctx.spot_brand[spot]
            brand_counts[b] = brand_counts.get(b, 0) + 1
    victims = []
    for slot, tour in enumerate(sol.tours):
        for idx, spot in enumerate(tour):
            b = ctx.spot_brand[spot]
            if brand_counts.get(b, 0) >= 2:
                victims.append((slot, idx))
    if not victims:
        return destroy_related(ctx, sol, rng, q)
    rng.shuffle(victims)
    chosen = []
    # Never strip the last occurrence of a brand within the same destroy batch
    for slot, idx in victims:
        b = ctx.spot_brand[sol.tours[slot][idx]]
        if brand_counts[b] >= 2:
            chosen.append((slot, idx))
            brand_counts[b] -= 1
            if len(chosen) >= q:
                break
    if not chosen:
        return destroy_related(ctx, sol, rng, q)
    return _remove_stops(sol, chosen)


def destroy_meet_toggle(ctx: DayContext, sol: DaySolution, rng: random.Random, q: int) -> DaySolution:
    if ctx.n_cars == 0:
        return destroy_random(ctx, sol, rng, q)
    sol = sol.copy()
    if sol.meets and rng.random() < 0.5:
        m = rng.choice(sol.meets)
        sol.meets.remove(m)
        if m.stop_idx < 0:
            sol.waits.pop((m.patrol, m.stop_idx), None)
        if rng.random() < 0.5 and ctx.n_cars > 1:
            other = rng.randrange(ctx.n_cars)
            sol.meets.append(Meet(m.patrol, m.stop_idx, other))
        return sol
    candidates = []
    for slot, tour in enumerate(sol.tours):
        for idx in range(-1, len(tour)):
            if not any(m.patrol == slot and m.stop_idx == idx for m in sol.meets):
                candidates.append((slot, idx))
    if not candidates:
        return sol
    slot, idx = rng.choice(candidates)
    car = rng.randrange(ctx.n_cars)
    sol.meets.append(Meet(slot, idx, car))
    if idx < 0:
        travel = ctx.dist_step.cost(ctx.start_of_car(car), ctx.start_of_patrol(slot))
        if travel != float("inf") and int(travel) + 1 < ctx.steps:
            sol.waits[(slot, -1)] = max(sol.waits.get((slot, -1), 0), int(travel) + 1)
    return sol


def destroy_patrol_tail(ctx: DayContext, sol: DaySolution, rng: random.Random, q: int) -> DaySolution:
    """Xoá nửa sau của 1 xe tuần tra để tổ chức lại phân vùng và thêm spot mới."""
    non_empty = [s for s, t in enumerate(sol.tours) if len(t) >= 2]
    if not non_empty:
        return destroy_tail(ctx, sol, rng, q)
    slot = rng.choice(non_empty)
    n = len(sol.tours[slot])
    cut = max(1, n // 2 - rng.randint(0, max(0, n // 4)))
    victims = [(slot, idx) for idx in range(cut, n)]
    return _remove_stops(sol, victims)


DESTROY_FUNCS = {
    "random": destroy_random,
    "zero_gain": destroy_zero_gain,
    "related": destroy_related,
    "chain_dup": destroy_chain_dup_safe,
    "brand_dup": destroy_brand_dup,
    "tail": destroy_tail,
    "meet_toggle": destroy_meet_toggle,
    "patrol_tail": destroy_patrol_tail,
}


class Roulette:
    """Trọng số thích nghi cho các toán tử."""

    def __init__(self, names: Sequence[str]):
        self.names = list(names)
        self.weight = {n: 1.0 for n in self.names}
        self.reward = {n: 0.0 for n in self.names}
        self.uses = {n: 0 for n in self.names}

    def pick(self, rng: random.Random) -> str:
        total = sum(self.weight.values())
        r = rng.random() * total
        acc = 0.0
        for name in self.names:
            acc += self.weight[name]
            if r <= acc:
                return name
        return self.names[-1]

    def award(self, name: str, value: float):
        self.reward[name] += value
        self.uses[name] += 1

    def adapt(self):
        for name in self.names:
            if self.uses[name] == 0:
                continue
            mean = self.reward[name] / self.uses[name]
            self.weight[name] = max(
                WEIGHT_FLOOR, WEIGHT_DECAY * self.weight[name] + (1 - WEIGHT_DECAY) * mean
            )
            self.reward[name] = 0.0
            self.uses[name] = 0


class AlnsResult:
    __slots__ = ("solution", "decoded", "iterations", "seconds", "terminal_archive")

    def __init__(self, solution: DaySolution, decoded: Decoded, iterations: int,
                 seconds: float, terminal_archive: Sequence[Decoded] = ()):
        self.solution = solution
        self.decoded = decoded
        self.iterations = iterations
        self.seconds = seconds
        self.terminal_archive = tuple(terminal_archive)


def improve(
    ctx: DayContext,
    start: Optional[DaySolution] = None,
    deadline: Optional[float] = None,
    max_iterations: int = 1_000_000,
    seed: int = 0,
    on_better: Optional[Callable[[DaySolution, Decoded], None]] = None,
    on_progress: Optional[Callable[[dict], None]] = None,
    progress_every: float = 0.25,
    early_stop: bool = False,
    target_brands: Optional[Set[int]] = None,
    q_upper: Optional[int] = None,
    min_seconds: float = 1.0,
    plateau_seconds: float = 1.5,
    max_ld_met_seconds: Optional[float] = None,
) -> AlnsResult:
    """Chạy ALNS tới hạn chót hoặc số vòng lặp tối đa. Luôn trả về một nghiệm hợp lệ."""
    rng = random.Random((seed << 8) ^ (ctx.day + 1))
    began = time.monotonic()
    cur = start.copy() if start is not None else construct(ctx, rng)
    cur_dec = decode(ctx, cur)
    best, best_dec = cur.copy(), cur_dec
    coverage_sol, coverage_dec = cur.copy(), cur_dec
    best_tier = day_rank(ctx, coverage_dec)[:4]
    last_tier = best_tier
    last_ldq_gain_at = began
    use_spread = ctx.days_left > 0 and len(ctx.spot_cells) > ctx.n_patrols

    def _end_spread(dec: Decoded) -> int:
        if not use_spread or not dec.result.ok or not ctx.patrols:
            return 0
        if len(dec.result.end_pos) <= max(ctx.patrols):
            return 0
        return len({dec.result.end_pos[a] for a in ctx.patrols})

    def _state_sig(dec: Decoded) -> tuple:
        return (
            tuple(dec.result.end_pos),
            tuple(f // 40 for f in dec.result.end_fuel),
        )

    archive: Dict[tuple, Decoded] = {}
    if coverage_dec.result.ok:
        archive[_state_sig(coverage_dec)] = coverage_dec

    def consider_coverage(sol: DaySolution, dec: Decoded) -> None:
        nonlocal coverage_sol, coverage_dec, last_tier, last_ldq_gain_at, best_tier
        cand_rank = day_rank(ctx, dec)
        cand_tier = cand_rank[:4]
        cur_rank = day_rank(ctx, coverage_dec)
        same_surv_more_q = cand_rank[:3] == cur_rank[:3] and cand_rank[3] > cur_rank[3]
        q_allowed = not same_surv_more_q or is_safe_q_upgrade(ctx, coverage_dec, dec)
        if dec.result.ok and (cand_rank[:3] > best_tier[:3] or (cand_rank[:3] == best_tier[:3] and q_allowed)):
            if cand_tier > best_tier:
                archive.clear()
                best_tier = cand_tier
                archive[_state_sig(dec)] = dec
            elif cand_tier == best_tier:
                sig = _state_sig(dec)
                prev = archive.get(sig)
                if prev is None or day_rank(ctx, dec) > day_rank(ctx, prev):
                    archive[sig] = dec
                    if len(archive) > 6:
                        worst_sig = min(
                            archive,
                            key=lambda k: (_end_spread(archive[k]), day_rank(ctx, archive[k]), archive[k].score),
                        )
                        del archive[worst_sig]

        if q_allowed and cand_rank > cur_rank:
            if cand_tier > last_tier:
                last_tier = cand_tier
                last_ldq_gain_at = time.monotonic()
            coverage_sol, coverage_dec = sol.copy(), dec
            if on_better is not None:
                on_better(coverage_sol, coverage_dec)

    if on_better is not None:
        on_better(best, best_dec)

    destroy = Roulette(DESTROY_OPS)
    repair_ops = Roulette(REPAIR_OPS)
    since_best = 0
    it = 0
    next_rescue_it = 0
    max_stops = max(1, ctx.config.n_agents)
    next_progress = began + progress_every

    def report() -> None:
        if on_progress is not None:
            on_progress(
                {
                    "iteration": it,
                    "elapsed": round(time.monotonic() - began, 3),
                    "current": round(cur_dec.score, 3),
                    "best": round(best_dec.score, 3),
                    "destroy": {name: round(w, 3) for name, w in destroy.weight.items()},
                    "repair": {name: round(w, 3) for name, w in repair_ops.weight.items()},
                }
            )

    while it < max_iterations:
        now = time.monotonic()
        if deadline is not None and now >= deadline:
            break
        if early_stop and deadline is not None:
            ld_met = target_brands is None or target_brands.issubset(coverage_dec.result.brands)
            if ld_met:
                if (q_upper is not None and coverage_dec.result.servings >= q_upper
                        and (now - began) >= min(0.4, min_seconds)):
                    break
                if (now - began) >= min_seconds and (now - last_ldq_gain_at) >= plateau_seconds:
                    break
                if max_ld_met_seconds is not None and (now - began) >= max_ld_met_seconds:
                    break
        it += 1
        d_name = destroy.pick(rng)
        r_name = repair_ops.pick(rng)
        if since_best >= 180:
            total_stops = len(cur.stops())
            q = rng.randint(max(2, max_stops), max(4, min(14, max(4, total_stops // 3))))
        else:
            q = rng.randint(1, max(1, min(4, max_stops)))
        cand = DESTROY_FUNCS[d_name](ctx, cur.copy(), rng, q)
        cand = repair(ctx, cand, rng, mode=r_name)
        cand_dec = decode(ctx, cand)
        if (ctx.n_cars > 0 and cand_dec.truncated > 0 and it >= next_rescue_it
                and len(cand.stops()) > coverage_dec.result.servings):
            next_rescue_it = it + 25
            cand_m = add_fuel_meets(ctx, cand, max_rounds=1)
            cand_m_dec = decode(ctx, cand_m)
            if cand_m_dec.result.ok and day_rank(ctx, cand_m_dec) > day_rank(ctx, cand_dec):
                cand, cand_dec = cand_m, cand_m_dec
        s = cand_dec.score
        consider_coverage(cand, cand_dec)

        if s > best_dec.score:
            best, best_dec = cand.copy(), cand_dec
            cur, cur_dec = cand, cand_dec
            destroy.award(d_name, REWARD_BEST)
            repair_ops.award(r_name, REWARD_BEST)
            since_best = 0
            if on_better is not None:
                on_better(best, best_dec)
        elif s > cur_dec.score:
            cur, cur_dec = cand, cand_dec
            destroy.award(d_name, REWARD_BETTER)
            repair_ops.award(r_name, REWARD_BETTER)
            since_best += 1
        elif s >= best_dec.score - RRT_BAND * ctx.weights.B:
            cur, cur_dec = cand, cand_dec
            destroy.award(d_name, REWARD_ACCEPT)
            repair_ops.award(r_name, REWARD_ACCEPT)
            since_best += 1
        else:
            destroy.award(d_name, 0.0)
            repair_ops.award(r_name, 0.0)
            since_best += 1

        if it % ADAPT_EVERY == 0:
            destroy.adapt()
            repair_ops.adapt()
        if since_best >= RESTART_AFTER:
            base_sol = coverage_sol if rng.random() < 0.7 else best
            total_stops = len(base_sol.stops())
            ruin_q = max(2, min(12, total_stops // 4)) if total_stops >= 8 else max(2, max_stops // 2)
            cur = destroy_random(ctx, base_sol.copy(), rng, ruin_q)
            cur = repair(ctx, cur, rng, mode="regret" if rng.random() < 0.5 else "coverage")
            cur_dec = decode(ctx, cur)
            if ctx.n_cars > 0 and cur_dec.truncated > 0:
                cur_m = add_fuel_meets(ctx, cur, max_rounds=2)
                cur_m_dec = decode(ctx, cur_m)
                if cur_m_dec.result.ok and day_rank(ctx, cur_m_dec) > day_rank(ctx, cur_dec):
                    cur, cur_dec = cur_m, cur_m_dec
            consider_coverage(cur, cur_dec)
            since_best = 0

        if on_progress is not None and time.monotonic() >= next_progress:
            next_progress = time.monotonic() + progress_every
            report()

    if on_progress is not None:
        report()
    cov_plan_sig = tuple(tuple(seq) for seq in coverage_dec.plan)
    archived = sorted(
        (d for d in archive.values() if tuple(tuple(seq) for seq in d.plan) != cov_plan_sig),
        key=lambda d: (_end_spread(d), coverage_key(ctx, d), d.score),
        reverse=True,
    )
    return AlnsResult(coverage_sol, coverage_dec, it, time.monotonic() - began,
                      terminal_archive=archived)
