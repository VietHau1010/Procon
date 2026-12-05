from scratch.inspect_day5_steps import ctx, cfg
from hexudon.planner_contest.construct import construct_master, construct_standard
from hexudon.planner_contest.decoder import decode

sol_m = construct_master(ctx)
dec_m = decode(ctx, sol_m)
print(f"construct_master: brands={len(dec_m.result.brands)}, servings={dec_m.result.servings}")

sol_s = construct_standard(ctx, coverage_first=True)
dec_s = decode(ctx, sol_s)
print(f"construct_standard: brands={len(dec_s.result.brands)}, servings={dec_s.result.servings}")
