import json
import time
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
import hexudon.planner_contest.engine as engine
from hexudon.planner_contest.construct import construct_master, construct_standard
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.objective import coverage_key, end_value

# Backup originals
import hexudon.planner_contest.construct as construct_mod
import hexudon.planner_contest.coverage as coverage_mod
import hexudon.planner_contest.polish as polish_mod

# 1. Enhanced construct
def enhanced_construct(ctx, rng=None, max_inserts=400, coverage_first=True):
    candidates = []
    # Try master
    try:
        sol_m = construct_master(ctx, rng)
        dec_m = decode(ctx, sol_m)
        if dec_m.result.ok:
            candidates.append((sol_m, dec_m))
    except Exception:
        pass

    # Try standard with coverage_first=True
    try:
        sol_s1 = construct_standard(ctx, rng, max_inserts=max_inserts, coverage_first=True)
        dec_s1 = decode(ctx, sol_s1)
        if dec_s1.result.ok:
            candidates.append((sol_s1, dec_s1))
    except Exception:
        pass

    # Try standard with coverage_first=False
    try:
        sol_s2 = construct_standard(ctx, rng, max_inserts=max_inserts, coverage_first=False)
        dec_s2 = decode(ctx, sol_s2)
        if dec_s2.result.ok:
            candidates.append((sol_s2, dec_s2))
    except Exception:
        pass

    if not candidates:
        return ctx.empty_solution()

    best_sol, best_dec = max(candidates, key=lambda p: coverage_key(ctx, p[1]))
    return best_sol

construct_mod.construct = enhanced_construct
engine.construct = enhanced_construct

# 2. Enhanced rescue_coverage
def enhanced_rescue_coverage(ctx, solution, decoded, deadline=None, max_evaluations=128):
    best_sol, best = solution, decoded
    min_terminal = end_value(ctx, decoded.result)
    brand_tolerance = 0.4 * ctx.weights.B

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

coverage_mod.rescue_coverage = enhanced_rescue_coverage
engine.rescue_coverage = enhanced_rescue_coverage

# 3. Enhanced rescue_servings
def enhanced_rescue_servings(ctx, solution, decoded, deadline=None, max_evaluations=96):
    target = coverage_key(ctx, decoded)[:2]
    best_sol, best = solution, decoded
    terminal_floor = end_value(ctx, decoded.result)
    servings_tolerance = 0.15 * ctx.weights.B
    remaining = max(0, max_evaluations)
    seen_trials = set()

    from hexudon.planner_contest.coverage import _insert

    while remaining and (deadline is None or time.monotonic() < deadline):
        proposals = []
        for slot, tour in enumerate(best_sol.tours):
            start = ctx.start_of_patrol(slot)
            prefix, prev = 0.0, start
            in_tour = set(tour)
            agent = ctx.patrol_agent(slot)
            for index in range(len(tour) + 1):
                for spot, cell in enumerate(ctx.spot_cells):
                    brand = ctx.spot_brand[spot]
                    if ctx.stocks[spot] <= 0 or brand not in best.result.brands:
                        continue
                    if spot in in_tour:
                        old_index = tour.index(spot)
                        if index <= old_index:
                            leg = ctx.dist_step.cost(prev, cell)
                            if prefix + leg <= ctx.steps:
                                proposals.append((leg, slot, index, spot, True))
                        continue
                    leg = ctx.dist_step.cost(prev, cell)
                    if prefix + leg > ctx.steps:
                        continue
                    extra = leg
                    if index < len(tour):
                        nxt = ctx.spot_cells[tour[index]]
                        extra += ctx.dist_step.cost(cell, nxt) - ctx.dist_step.cost(prev, nxt)
                    proposals.append((extra, slot, index, spot, False))
                    proposals.append((leg, slot, index, spot, True))
                if index < len(tour):
                    nxt = ctx.spot_cells[tour[index]]
                    prefix += ctx.dist_step.cost(prev, nxt)
                    prev = nxt

        if not proposals:
            break
        improved_sol, improved = best_sol, best
        for _, slot, index, spot, cut in sorted(proposals)[:remaining]:
            if deadline is not None and time.monotonic() >= deadline:
                break
            trial_key = (tuple(tuple(t) for t in best_sol.tours), slot, index, spot, cut)
            if trial_key in seen_trials:
                continue
            seen_trials.add(trial_key)
            trial = _insert(best_sol, slot, index, spot, cut_tail=cut)
            candidate = decode(ctx, trial)
            remaining -= 1
            key = coverage_key(ctx, candidate)
            if (key[:2] == target and key[2] > coverage_key(ctx, improved)[2]
                    and (ctx.days_left <= 0
                         or end_value(ctx, candidate.result) >= terminal_floor - servings_tolerance)):
                improved_sol, improved = trial, candidate
            if not remaining:
                break
        if improved is best:
            break
        best_sol, best = improved_sol, improved
    return best_sol, best

coverage_mod.rescue_servings = enhanced_rescue_servings
engine.rescue_servings = enhanced_rescue_servings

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
    print(f"\n==================== Simulating {q} ====================")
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

    # Determine how many days were played
    max_days = cfg.n_days
    for row in lines:
        if 'day' in row and row.get('ok'):
            pass

    agents = [AgentState(kind=roles[i], pos=pos, fuel=cfg.fuel_limits) for i, pos in enumerate(cfg.agent_starts)]
    road_status = {}
    stocks = [s.stocks for s in cfg.spots]
    visited_brands = set()

    total_d = 0
    total_q = 0
    # For matches that stopped before n_days (like Q11, Q18):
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
            print(f"  Day {day}: {len(res.brands)}/{len(cfg.brands)} brands, {res.servings} Q -- MISSING {missing}")
        for aid, a in enumerate(agents):
            a.pos = res.end_pos[aid]
            a.fuel = res.end_fuel[aid]

    curr_l = len(visited_brands)
    print(f"Result {q}: L={curr_l}/{len(cfg.brands)}, D={total_d}, Q={total_q} | Orig: L={orig_l}, D={orig_d}, Q={orig_q}")
    summary_results.append((q, curr_l, total_d, total_q, orig_l, orig_d, orig_q))

print("\n" + "="*50)
print("FINAL BENCHMARK SUMMARY:")
print("="*50)
for q, cl, cd, cq, ol, od, oq in summary_results:
    print(f"{q}: New (L={cl}, D={cd}, Q={cq}) vs Orig (L={ol}, D={od}, Q={oq}) | Diff: dD={cd-od}, dQ={cq-oq}")
