import json
import time
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
import hexudon.planner_contest.engine as engine
from hexudon.planner_contest.construct import construct_master, construct_standard
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.objective import coverage_key, end_value

import hexudon.planner_contest.construct as construct_mod
import hexudon.planner_contest.coverage as coverage_mod

# Precise construct rule:
# Priority 1: Maximize brands today (D).
# Master construct is optimal for platooning, stock reservation and terminal parking.
# Use construct_master by default if avg_stock >= ctx.n_patrols.
# BUT if construct_master fails to achieve all available brands, compare with construct_standard!
def smart_construct(ctx, rng=None, max_inserts=400, coverage_first=True):
    avg_stock = sum(ctx.stocks) / max(1, len(ctx.stocks))
    sol_m = None
    dec_m = None
    if avg_stock >= ctx.n_patrols:
        try:
            sol_m = construct_master(ctx, rng)
            dec_m = decode(ctx, sol_m)
        except Exception:
            pass

    # If master got 100% of brands, KEEP IT! It has the best platooning and end parking.
    if dec_m is not None and dec_m.result.ok and len(dec_m.result.brands) == len(ctx.config.brands):
        return sol_m

    # Master either failed or missed brands! Try standard
    try:
        sol_s = construct_standard(ctx, rng, max_inserts=max_inserts, coverage_first=True)
        dec_s = decode(ctx, sol_s)
    except Exception:
        sol_s, dec_s = None, None

    if dec_m is None and dec_s is None:
        return ctx.empty_solution()
    if dec_m is None:
        return sol_s
    if dec_s is None:
        return sol_m

    # Compare: strictly prefer higher brands (D), then coverage_key
    if len(dec_s.result.brands) > len(dec_m.result.brands):
        return sol_s
    if len(dec_m.result.brands) > len(dec_s.result.brands):
        return sol_m

    # If same brands, prefer master for its superior platooning/parking
    return sol_m

construct_mod.construct = smart_construct
engine.construct = smart_construct

# Restore ORIGINAL rescue_servings (do NOT relax terminal_floor!)
# Only enhance rescue_coverage when brands increase:
def safe_rescue_coverage(ctx, solution, decoded, deadline=None, max_evaluations=128):
    best_sol, best = solution, decoded
    min_terminal = end_value(ctx, decoded.result)
    # A new brand today is worth B = 1000 points.
    # Allow terminal value to drop by at most 0.25 * B IF we gain a brand today!
    brand_tolerance = 0.25 * ctx.weights.B

    from hexudon.planner_contest.coverage import _insert

    remaining = max(0, max_evaluations)
    rounds = 0
    while remaining and rounds < len(ctx.config.brands):
        if deadline is not None and time.monotonic() >= deadline:
            break
        missing = []
        for brand in ctx.config.brands:
            if brand in best.result.brands:
                continue
            spots = [si for si in ctx.config.spots_by_brand[brand]
                     if ctx.stocks[si] > 0 and any(
                         ctx.dist_step.cost(ctx.start_of_patrol(p), ctx.spot_cells[si]) <= ctx.steps
                         for p in range(ctx.n_patrols))]
            if spots:
                missing.append((brand in ctx.visited_brands, len(spots), brand, spots))
        if not missing:
            break
        improved_sol, improved = best_sol, best
        for _, _, brand, spots in sorted(missing):
            if deadline is not None and time.monotonic() >= deadline:
                break
            proposals = []
            for spot in spots:
                target = ctx.spot_cells[spot]
                for slot, tour in enumerate(best_sol.tours):
                    start = ctx.start_of_patrol(slot)
                    if ctx.dist_step.cost(start, target) > ctx.steps:
                        continue
                    prefix = 0.0
                    prev = start
                    for index in range(len(tour) + 1):
                        travel = ctx.dist_step.cost(prev, target)
                        if prefix + travel <= ctx.steps:
                            extra = travel
                            if index < len(tour):
                                nxt = ctx.spot_cells[tour[index]]
                                extra += (ctx.dist_step.cost(target, nxt)
                                          - ctx.dist_step.cost(prev, nxt))
                            proposals.append((extra, slot, index, spot, False))
                            proposals.append((travel, slot, index, spot, True))
                        if index < len(tour):
                            nxt = ctx.spot_cells[tour[index]]
                            prefix += ctx.dist_step.cost(prev, nxt)
                            prev = nxt
            per_brand = min(remaining, 32)
            for _, slot, index, spot, cut in sorted(proposals)[:per_brand]:
                if deadline is not None and time.monotonic() >= deadline:
                    break
                trial = _insert(best_sol, slot, index, spot, cut_tail=cut)
                candidate = decode(ctx, trial)
                remaining -= 1
                if (coverage_key(ctx, candidate)[:2] > coverage_key(ctx, best)[:2]
                        and coverage_key(ctx, candidate) > coverage_key(ctx, improved)
                        and (ctx.days_left <= 0
                             or end_value(ctx, candidate.result) >= min_terminal - brand_tolerance)):
                    improved_sol, improved = trial, candidate
                if not remaining:
                    break
            if not remaining:
                break
        if improved is best:
            break
        best_sol, best = improved_sol, improved
        rounds += 1
    return best_sol, best

coverage_mod.rescue_coverage = safe_rescue_coverage
engine.rescue_coverage = safe_rescue_coverage

# Test all 8 matches:
matches = [
    ('Q01', 'replays/contest-f06e9b26-t78-20261122-224721.jsonl', 20, 199, 715),
    ('Q02', 'replays/contest-ca4f5676-t78-20261122-225817.jsonl', 20, 199, 712),
    ('Q03', 'replays/contest-1addebd7-t78-20261122-221305.jsonl', 20, 200, 773),
    ('Q04', 'replays/contest-087d9b9a-t78-20261122-220251.jsonl', 20, 200, 708),
    ('Q05', 'replays/contest-2dd1ab59-t78-20261122-222511.jsonl', 15, 150, 947),
    ('Q06', 'replays/contest-de0d6219-t78-20261122-212046.jsonl', 15, 150, 830),
    ('Q11', 'replays/contest-58924333-t78-20261122-223411.jsonl', 16, 112, 319),
    ('Q18', 'replays/contest-004df232-t78-20261122-215205.jsonl', 16, 111, 278),
]

summary_results = []

for q, path, orig_l, orig_d, orig_q in matches:
    with open(path, encoding='utf-8') as fp:
        lines = [json.loads(line) for line in fp]

    for row in lines:
        if row.get('path') == '/api/game/config':
            cfg = MatchConfig.from_json(row['response'])
            break

    roles = [0] * cfg.n_agents
    for row in lines:
        if 'assignment' in row:
            roles = row['assignment']
            break

    agents = [AgentState(kind=roles[i], pos=pos, fuel=cfg.fuel_limits) for i, pos in enumerate(cfg.agent_starts)]
    road_status = {}
    stocks = [s.stocks for s in cfg.spots]
    visited_brands = set()

    total_d = 0
    total_q = 0
    days_to_run = 7 if q in ('Q11', 'Q18') else cfg.n_days

    for day in range(days_to_run):
        ctx = engine.make_context(cfg, day, agents, road_status, stocks, visited_brands)
        plan_dec = engine.plan_day(ctx, deadline=None, seed=0, max_iterations=400)
        res = plan_dec.result
        visited_brands.update(res.brands)
        total_d += len(res.brands)
        total_q += res.servings
        missing = set(cfg.brands) - res.brands
        if missing:
            print(f"  [{q}] Day {day}: {len(res.brands)}/{len(cfg.brands)} brands, {res.servings} Q -- MISSING {missing}")
        for aid, a in enumerate(agents):
            a.pos = res.end_pos[aid]
            a.fuel = res.end_fuel[aid]

    curr_l = len(visited_brands)
    print(f"Result {q}: L={curr_l}/{len(cfg.brands)}, D={total_d}, Q={total_q} | Orig: L={orig_l}, D={orig_d}, Q={orig_q}")
    summary_results.append((q, curr_l, total_d, total_q, orig_l, orig_d, orig_q))

print("\n" + "="*50)
print("FINAL BENCHMARK SUMMARY (SMART):")
print("="*50)
for q, cl, cd, cq, ol, od, oq in summary_results:
    print(f"{q}: New (L={cl}, D={cd}, Q={cq}) vs Orig (L={ol}, D={od}, Q={oq}) | Diff: dD={cd-od}, dQ={cq-oq}")
