from scratch.inspect_day5_steps import ctx, alns_res, cfg
from hexudon.planner_contest.coverage import _insert
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.objective import coverage_key, end_value

best_sol = alns_res.solution
best = alns_res.decoded

brand = 8
spot = 28 # pos 928, brand 8
target = ctx.spot_cells[spot]

print(f"Current ALNS brands: {len(best.result.brands)}, end_value={end_value(ctx, best.result):.1f}")
for slot, tour in enumerate(best_sol.tours):
    start = ctx.start_of_patrol(slot)
    cost = ctx.dist_step.cost(start, target)
    print(f"Slot {slot} (start {start}) -> target {target}: dist={cost}")
    for idx in range(len(tour) + 1):
        for cut in (False, True):
            trial = _insert(best_sol, slot, idx, spot, cut_tail=cut)
            cand = decode(ctx, trial)
            if cand.result.ok:
                if len(cand.result.brands) > len(best.result.brands):
                    print(f"  FOUND 20 BRANDS! slot={slot}, idx={idx}, cut={cut}")
                    print(f"     brands={len(cand.result.brands)}, servings={cand.result.servings}")
                    print(f"     end_value={end_value(ctx, cand.result):.1f} vs base {end_value(ctx, best.result):.1f}")
                    print(f"     score={cand.score:.1f} vs base {best.score:.1f}")
