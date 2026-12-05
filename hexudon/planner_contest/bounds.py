"""Optimistic daily bounds, not a claim that a joint route is feasible."""

from typing import Set, Tuple

from ..planner.solution import DayContext


def reachable_brand_targets(ctx: DayContext) -> Tuple[Set[int], Set[int], int]:
    """Return (reachable_new_brands, reachable_daily_brands, q_upper).

    Uses individual shortest travel times (plus single-tank fuel bound when no
    tanker exists) so early-stopping and rescue stages know the true ceiling.
    """
    daily: Set[int] = set()
    q_upper = 0
    has_car = ctx.n_cars > 0
    for si, cell in enumerate(ctx.spot_cells):
        stock = max(0, int(ctx.stocks[si]))
        if stock <= 0:
            continue
        count = 0
        for p in range(ctx.n_patrols):
            start = ctx.start_of_patrol(p)
            if ctx.dist_step.cost(start, cell) > ctx.steps:
                continue
            if not has_car and ctx.book.min_fuel(start, cell) > ctx.fuel_of_patrol(p):
                continue
            count += 1
        capped = min(stock, count)
        if capped > 0:
            daily.add(ctx.spot_brand[si])
            q_upper += capped
    return daily - ctx.visited_brands, daily, q_upper


def day_bounds(ctx: DayContext) -> dict:
    """Relax fuel and competition for route time; retain reachability and stock.

    A patrol collects at most once per spot. Individual shortest travel times
    are lower bounds, so counting each independently gives an upper bound even
    when those visits cannot all fit on the same route.
    """
    eligible = []
    brands = set()
    for si, cell in enumerate(ctx.spot_cells):
        count = sum(ctx.dist_step.cost(ctx.start_of_patrol(p), cell) <= ctx.steps
                    for p in range(ctx.n_patrols))
        count = min(max(0, ctx.stocks[si]), count)
        eligible.append(count)
        if count:
            brands.add(ctx.spot_brand[si])
    return {"types": len(brands), "servings": sum(eligible),
            "new_types": len(brands - ctx.visited_brands),
            "relaxation": "independent visits; fuel and joint travel budget relaxed"}
