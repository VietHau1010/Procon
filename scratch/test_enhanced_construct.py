import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
from hexudon.planner_contest.construct import construct_master, construct_standard
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.objective import coverage_key, end_value

# Let's write an enhanced construct function:
def enhanced_construct(ctx, rng=None):
    # Try master
    candidates = []
    try:
        sol_m = construct_master(ctx, rng)
        dec_m = decode(ctx, sol_m)
        if dec_m.result.ok:
            candidates.append((sol_m, dec_m))
    except Exception:
        pass

    # Try standard coverage_first=True
    try:
        sol_s1 = construct_standard(ctx, rng, coverage_first=True)
        dec_s1 = decode(ctx, sol_s1)
        if dec_s1.result.ok:
            candidates.append((sol_s1, dec_s1))
    except Exception:
        pass

    # Try standard coverage_first=False
    try:
        sol_s2 = construct_standard(ctx, rng, coverage_first=False)
        dec_s2 = decode(ctx, sol_s2)
        if dec_s2.result.ok:
            candidates.append((sol_s2, dec_s2))
    except Exception:
        pass

    if not candidates:
        return ctx.empty_solution()

    # Pick candidate that maximizes coverage_key
    best_sol, best_dec = max(candidates, key=lambda pair: coverage_key(ctx, pair[1]))
    return best_sol

print("Enhanced construct defined.")
