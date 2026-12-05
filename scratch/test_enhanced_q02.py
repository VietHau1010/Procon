import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
import hexudon.planner_contest.engine as engine
from hexudon.planner_contest.construct import construct_master, construct_standard
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.objective import coverage_key, end_value

def enhanced_construct(ctx, rng=None, max_inserts=400, coverage_first=True):
    candidates = []
    # 1. Master construct
    try:
        sol_m = construct_master(ctx, rng)
        dec_m = decode(ctx, sol_m)
        if dec_m.result.ok:
            candidates.append((sol_m, dec_m))
    except Exception:
        pass

    # 2. Standard construct with coverage_first=True
    try:
        sol_s = construct_standard(ctx, rng, max_inserts=max_inserts, coverage_first=True)
        dec_s = decode(ctx, sol_s)
        if dec_s.result.ok:
            candidates.append((sol_s, dec_s))
    except Exception:
        pass

    # 3. Standard construct with coverage_first=False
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

engine.construct = enhanced_construct

def enhanced_rescue_coverage(ctx, solution, decoded, deadline=None, max_evaluations=128):
    best_sol, best = solution, decoded
    min_terminal = end_value(ctx, decoded.result)
    brand_tolerance = 0.4 * ctx.weights.B

    from hexudon.planner_contest.coverage import _insert
    import time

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

engine.rescue_coverage = enhanced_rescue_coverage

# Load Q02
with open('replays/contest-ca4f5676-t78-20261122-225817.jsonl', encoding='utf-8') as fp:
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

for day in range(cfg.n_days):
    ctx = engine.make_context(cfg, day, agents, road_status, stocks, visited_brands)
    plan_dec = engine.plan_day(ctx, deadline=None, seed=0, max_iterations=400)
    res = plan_dec.result
    visited_brands.update(res.brands)
    total_d += len(res.brands)
    total_q += res.servings
    missing = set(cfg.brands) - res.brands
    print(f"Day {day} (steps={cfg.day_steps[day]}): brands={len(res.brands)}/{len(cfg.brands)}, servings={res.servings}"
          + (f" -- MISSING {missing}" if missing else ""))
    for aid, a in enumerate(agents):
        a.pos = res.end_pos[aid]
        a.fuel = res.end_fuel[aid]

print(f"TOTAL Q02: L={len(visited_brands)}/{len(cfg.brands)}, D={total_d}, Q={total_q}")
