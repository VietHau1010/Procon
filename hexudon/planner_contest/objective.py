"""Điểm tìm kiếm: lợi ích hôm nay cộng ước lượng giá trị cuối ngày.

Đây là heuristic cho cả trận, không phải thứ tự từ điển chính xác của một
ngày: có thể đổi điểm hôm nay lấy vị trí/xăng cho ngày mai. Kết quả benchmark
và chọn vai trò được so bằng tuple (L, D, Q) thật. Điểm đỗ xe được giới hạn
theo số nhãn và kho, không phụ thuộc ID ô của một map cụ thể.
"""

from typing import Dict, List, Sequence

from .. import rules
from ..simulator import DayResult
from ..planner.solution import DayContext, Weights

INF = float("inf")


def default_contest_weights() -> Weights:
    """Bộ trọng số contest cân bằng tối ưu."""
    return Weights(
        B=1000.0,
        new_brand=0.5,
        serving=20.0,         # Tăng từ 1.0 lên 20.0 để ăn udon được ưu tiên tối đa
        cover_penalty=1000.0,
        urgency=0.6,
        end_on_spot=0.5,      # Đỗ trên spot để bước 1 ngày mai ăn udon miễn phí
        near_chain=0.4,
        strand=2.0,           # Phạt mạnh kẹt xăng qua ngày
        fuel_bonus=0.01,      # Giảm từ 1.0 xuống 0.01 để xăng không cạnh tranh với udon
        # Experimental learned weight, enabled by user request. Q03 runs
        # observed 763 and 819, but differed in tanker and wall-clock search;
        # they do not establish a causal gain or a multi-map improvement.
        road_park=0.0387433,
        diag_penalty=0.01,
    )


def _dist_to_brand(ctx: DayContext, cell: int, brand: int) -> float:
    table = ctx.dist_next or ctx.dist_step
    best = INF
    for si in ctx.config.spots_by_brand.get(brand, ()):
        d = table.cost(cell, ctx.spot_cells[si])
        if d < best:
            best = d
    return best


def end_value(ctx: DayContext, result: DayResult) -> float:
    """Giá trị cuối ngày V: bảo đảm an toàn xăng cho ngày mai và chống kẹt xe ngõ cụt."""
    if ctx.days_left <= 0:
        return 0.0
    w = ctx.weights
    B = w.B
    cfg = ctx.config
    value = 0.0

    end_pos = result.end_pos
    end_fuel = result.end_fuel
    patrol_cells = [end_pos[i] for i in ctx.patrols]
    car_cells = [end_pos[i] for i in ctx.cars]

    steps_rest = sum(cfg.day_steps[ctx.day + 1:])
    unvisited = [b for b in cfg.brands if b not in ctx.visited_brands and b not in result.brands]

    table = ctx.dist_next or ctx.dist_step

    # V_cover + V_urgency: Phạt nếu không thể ghé các nhãn hàng còn thiếu trong phần trận còn lại
    for brand in unvisited:
        best = min((table.cost(c, ctx.spot_cells[si]) for c in patrol_cells for si in cfg.spots_by_brand.get(brand, ())), default=INF)
        if best == INF or best > steps_rest:
            value -= w.cover_penalty * B
        else:
            value -= w.urgency * B * min(1.0, best / max(1, steps_rest))

    # Value tomorrow's free collections once per brand and within its stock.
    spread_spots = len(ctx.spot_cells) > ctx.n_patrols
    spot_at = cfg.spot_index_at
    parked = {}
    for c in patrol_cells:
        if c in spot_at:
            parked[c] = parked.get(c, 0) + 1
    free_brands = set()
    for cell, count in parked.items():
        spot = cfg.spots[spot_at[cell]]
        servings = min(1 if spread_spots else count, spot.stocks)
        if servings > 0:
            free_brands.add(spot.brand)
            value += w.serving * servings
    value += w.end_on_spot * B * len(free_brands)
    if spread_spots:
        patrol_cell_counts = {}
        for agent in ctx.patrols:
            c = end_pos[agent]
            patrol_cell_counts[c] = patrol_cell_counts.get(c, 0) + 1
        for count in patrol_cell_counts.values():
            if count >= 2:
                value -= 0.20 * B * (count - 1)

    # V_near: chuỗi có thể với tới trong nửa ngày mai
    if ctx.next_steps > 0:
        reach = 0.5 * ctx.next_steps
        near = 0
        for brand in cfg.brands:
            best = min((_dist_to_brand(ctx, c, brand) for c in patrol_cells), default=INF)
            if best <= reach:
                near += 1
        value += w.near_chain * B * near

    # V_fuel & Fuel Safety:
    # Nếu xe tuần tra kết thúc với fuel thấp mà xe refuel ở cách xa (> 2 bước), phạt nặng
    strand_thresh = min(50, max(16, int(0.50 * cfg.fuel_limits)))
    low_thresh = min(45, max(14, int(0.35 * cfg.fuel_limits)))
    low_count = 0
    for agent in ctx.patrols:
        cell = end_pos[agent]
        fuel = end_fuel[agent]
        if fuel < low_thresh:
            low_count += 1
        if fuel < strand_thresh and car_cells:
            car_dist = min((table.cost(cell, cc) for cc in car_cells), default=INF)
            if car_dist > 2:
                value -= w.strand * B * (1.0 - fuel / strand_thresh)
        # Điểm thưởng nhiên liệu nhỏ (tiebreaker)
        value += w.fuel_bonus * B * (fuel / max(1, cfg.fuel_limits)) / max(1, ctx.n_patrols)
    if ctx.days_left > 0 and ctx.n_cars > 0 and low_count > ctx.n_cars:
        short_mul = 0.8 if ctx.next_steps <= 100 else 0.5
        value -= w.strand * B * short_mul * (low_count - ctx.n_cars)

    # V_road: tự gây tắc cho chính mình
    own_road_stay = sum(v for cell, v in result.stay.items() if cfg.cells[cell] == rules.ROAD)
    value -= w.road_park * B * own_road_stay / max(1, cfg.players)
    return value


def score_day(ctx: DayContext, result: DayResult, truncated: int = 0, dropped_meets: int = 0) -> float:
    """Điểm tổng của một kế hoạch ngày: L trước, rồi D, rồi Q."""
    w = ctx.weights
    B = w.B
    daily_brands = result.brands
    new_brands = len(daily_brands - ctx.visited_brands)
    score = B * len(daily_brands)
    score += ctx.new_brand_value * new_brands
    score += w.serving * result.servings
    score += end_value(ctx, result)
    score -= w.diag_penalty * B * (truncated + dropped_meets)
    return score


def lexicographic_gain(ctx: DayContext, result: DayResult) -> tuple:
    """Phần tăng thật theo thứ tự từ điển, dùng để so sánh và báo cáo."""
    new = len(result.brands - ctx.visited_brands)
    return (new, len(result.brands), result.servings)


def coverage_key(ctx: DayContext, decoded) -> tuple:
    """Archive actual collected types before heuristic position/fuel/Q value.

    Keep the scalar search objective for exploration and terminal valuation;
    only selection of the retained plan gives L/D strict priority. Counting
    planned stops here would incorrectly reward routes truncated by decoding.
    """
    if not decoded.result.ok:
        return (-1, -1, -1, float("-inf"))
    new, daily, servings = lexicographic_gain(ctx, decoded.result)
    return (new, daily, servings, decoded.score)


def unvisited_unreachable_count(ctx: DayContext, result: DayResult) -> int:
    """Count remaining match-unvisited brands unreachable in remaining steps."""
    if ctx.days_left <= 0:
        return 0
    cfg = ctx.config
    steps_rest = sum(cfg.day_steps[ctx.day + 1:])
    if not result.ok or not ctx.patrols or len(result.end_pos) <= max(ctx.patrols):
        return 0
    patrol_cells = [result.end_pos[i] for i in ctx.patrols]
    table = ctx.dist_next or ctx.dist_step
    unvisited = [b for b in cfg.brands if b not in ctx.visited_brands and b not in result.brands]
    missed = 0
    for brand in unvisited:
        best = min(
            (table.cost(c, ctx.spot_cells[si]) for c in patrol_cells for si in cfg.spots_by_brand.get(brand, ())),
            default=INF,
        )
        if best == INF or best > steps_rest:
            missed += 1
    return missed


def is_ld_preserving(ctx: DayContext, incumbent, candidate) -> bool:
    """Hard invariant: candidate must be valid and never lose L or D vs incumbent."""
    if not candidate.result.ok:
        return False
    inc_new = len(incumbent.result.brands - ctx.visited_brands)
    cand_new = len(candidate.result.brands - ctx.visited_brands)
    if cand_new < inc_new:
        return False
    return len(candidate.result.brands) >= len(incumbent.result.brands)


def _low_fuel_and_stranded(ctx: DayContext, result: DayResult) -> tuple:
    if (not result.ok or not ctx.patrols
            or len(result.end_fuel) <= max(ctx.patrols)
            or len(result.end_pos) <= max(ctx.patrols)):
        return 0, 0
    low_thresh = min(45, max(14, int(0.35 * ctx.config.fuel_limits)))
    car_cells = [result.end_pos[c] for c in ctx.cars if c < len(result.end_pos)]
    table = ctx.dist_next or ctx.dist_step
    low = 0
    stranded = 0
    for a in ctx.patrols:
        if result.end_fuel[a] < low_thresh:
            low += 1
            if not car_cells or min((table.cost(result.end_pos[a], cc) for cc in car_cells), default=INF) > 2:
                stranded += 1
    return low, stranded


def day_rank(ctx: DayContext, decoded) -> tuple:
    """Lexicographic contest ranking: L, D, tomorrow-survival tier (when days_left > 0), Q, score."""
    if not decoded.result.ok:
        return (-1, -1, (-10**9, -10**9, -10**9), -1, float("-inf"))
    new, daily, servings = lexicographic_gain(ctx, decoded.result)
    if ctx.days_left <= 0:
        return (new, daily, (0, 0, 0), servings, decoded.score)
    unreach = unvisited_unreachable_count(ctx, decoded.result)
    low, stranded = _low_fuel_and_stranded(ctx, decoded.result)
    excess_short = (max(0, low - ctx.n_cars) if ctx.n_cars > 0 else low) if ctx.next_steps <= 100 else 0
    return (new, daily, (-unreach, -stranded, -excess_short), servings, decoded.score)


def is_safe_q_upgrade(ctx: DayContext, incumbent, candidate) -> bool:
    """Prevent trading tomorrow's fuel survival or L/D reachability for minor Q on non-final days."""
    if ctx.days_left <= 0 or not incumbent.result.ok or not candidate.result.ok:
        return True
    if unvisited_unreachable_count(ctx, candidate.result) > unvisited_unreachable_count(ctx, incumbent.result):
        return False
    cand_low, cand_stranded = _low_fuel_and_stranded(ctx, candidate.result)
    inc_low, inc_stranded = _low_fuel_and_stranded(ctx, incumbent.result)
    if cand_stranded > inc_stranded:
        return False
    allowed_low = inc_low if ctx.n_cars == 0 else max(inc_low, ctx.n_cars)
    if cand_low > allowed_low:
        return False
    inc_ev = end_value(ctx, incumbent.result)
    cand_ev = end_value(ctx, candidate.result)
    gain_q = candidate.result.servings - incumbent.result.servings
    tol = max(0.55 * ctx.weights.B, max(0, gain_q) * ctx.weights.serving * 1.5)
    return cand_ev >= inc_ev - tol


def firewall_accepts(
    ctx: DayContext,
    incumbent,
    candidate,
    *,
    min_terminal: float = None,
    allow_l_terminal_trade: bool = True,
    terminal_fn=None,
) -> bool:
    """Unified L/D constraint firewall before accepting any Q or terminal swap."""
    if not is_ld_preserving(ctx, incumbent, candidate):
        return False
    term = end_value if terminal_fn is None else terminal_fn
    inc_key = coverage_key(ctx, incumbent)[:3]
    cand_key = coverage_key(ctx, candidate)[:3]
    if cand_key[0] > inc_key[0]:
        if ctx.days_left > 0 and unvisited_unreachable_count(ctx, candidate.result) > unvisited_unreachable_count(ctx, incumbent.result):
            return False
        if not allow_l_terminal_trade and min_terminal is not None and ctx.days_left > 0:
            return term(ctx, candidate.result) >= min_terminal
        return True
    if cand_key[1] > inc_key[1]:
        if ctx.days_left > 0 and unvisited_unreachable_count(ctx, candidate.result) > unvisited_unreachable_count(ctx, incumbent.result):
            return False
        if min_terminal is not None and ctx.days_left > 0:
            return term(ctx, candidate.result) >= min_terminal
        return True
    if cand_key[2] > inc_key[2]:
        if ctx.days_left > 0 and unvisited_unreachable_count(ctx, candidate.result) > unvisited_unreachable_count(ctx, incumbent.result):
            return False
        if min_terminal is not None and ctx.days_left > 0:
            return term(ctx, candidate.result) >= min_terminal
        return True
    return False
