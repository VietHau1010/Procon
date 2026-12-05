from scratch.inspect_day5_steps import ctx, alns_res, cfg
from hexudon.planner_contest.coverage import _insert
from hexudon.planner_contest.decoder import decode

best_sol = alns_res.solution
best = alns_res.decoded

spot = 28
slot = 0
for idx in range(len(best_sol.tours[0]) + 1):
    trial = _insert(best_sol, slot, idx, spot, cut_tail=False)
    cand = decode(ctx, trial)
    missing = set(cfg.brands) - cand.result.brands
    print(f"idx={idx}: ok={cand.result.ok}, brands={len(cand.result.brands)}, servings={cand.result.servings}, missing={missing}")
