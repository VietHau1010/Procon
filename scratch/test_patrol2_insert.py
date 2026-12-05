from scratch.inspect_day5_steps import ctx, alns_res, cfg
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.coverage import _insert

best_sol = alns_res.solution

# Let's inspect where spot 28 (pos 928) or spot 21 (pos 437) or spot 22 (pos 689) can be served by patrol 1 or 2
spot28 = 28 # brand 8
spot21 = 21 # brand 6
spot22 = 22 # brand 9

print("Tour 1:", best_sol.tours[1])
print("Tour 2:", best_sol.tours[2])

# Can patrol 2 take spot 21 instead of duplicate brand 9/24?
# Let's test swapping or inserting into patrol 2:
trial = best_sol.copy()
# In tour 2, remove last spot 9 (brand 2, already covered by spot 23)
# and insert spot 28 or 21
for s2_cand in [spot28, spot21, spot22]:
    for idx in range(len(trial.tours[2]) + 1):
        t = trial.copy()
        t.tours[2].insert(idx, s2_cand)
        cand = decode(ctx, t)
        if cand.result.ok:
            print(f"Patrol 2 insert {s2_cand} at {idx}: brands={len(cand.result.brands)}, servings={cand.result.servings}")
