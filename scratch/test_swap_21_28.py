from scratch.inspect_day5_steps import ctx, alns_res, cfg
from hexudon.planner_contest.decoder import decode

best_sol = alns_res.solution

t = best_sol.copy()
# In Tour 0: replace 21 with 28
# Tour 0 was: [4, 31, 30, 12, 27, 6, 3, 19, 22, 21]
t.tours[0] = [4, 31, 30, 12, 28, 27, 6, 3, 19, 22]
# In Tour 2: insert 21
t.tours[2] = [11, 13, 23, 8, 0, 21, 2, 17, 7, 20, 24, 9]

cand = decode(ctx, t)
missing = set(cfg.brands) - cand.result.brands
print(f"RESULT: ok={cand.result.ok}, brands={len(cand.result.brands)}/{len(cfg.brands)}, servings={cand.result.servings}")
print(f"Missing brands: {missing}")
