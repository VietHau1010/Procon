import sys
sys.path.insert(0, ".")
import json
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon.planner_hau.strategy import MatchStrategist
import hexudon.planner_hau.coverage as cov_mod
from hexudon.planner_hau.objective import coverage_key
from hexudon.planner_hau.decoder import decode

# Patch rescue_coverage to never block on min_terminal if a new brand/daily brand is gained
def patched_rescue_coverage(ctx, solution, decoded, deadline=None, max_evaluations=128):
    best_sol, best = solution, decoded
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
                                extra += (ctx.dist_step.cost(target, nxt) - ctx.dist_step.cost(prev, nxt))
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
                trial = cov_mod._insert(best_sol, slot, index, spot, cut_tail=cut)
                candidate = decode(ctx, trial)
                remaining -= 1
                # If we gain brand or daily brand, accept it if feasible!
                if candidate.result.ok and coverage_key(ctx, candidate)[:2] > coverage_key(ctx, best)[:2]:
                    improved_sol, improved = trial, candidate
                    break
                if not remaining:
                    break
            if not remaining:
                break
        if improved is best:
            break
        best_sol, best = improved_sol, improved
        rounds += 1
    return best_sol, best

cov_mod.rescue_coverage = patched_rescue_coverage

# Test on Q18 (004df232)
for line in open("replays/contest-004df232-t78-20261122-121218.jsonl"):
    obj = json.loads(line)
    if obj.get("path") == "/api/game/config":
        cfg = MatchConfig.from_json(obj["response"])
        break

strat = MatchStrategist(cfg, search_iterations=200, fast_roles=True)
roles = strat.select_roles()
print("Q18 roles:", roles)
agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]

servings = 0
daily = 0
for day in range(cfg.n_days):
    st = DayState(day=day, agents=agents, road_status={}, steps=cfg.day_steps[day])
    dec = strat.plan_day(st)
    r = dec.result
    servings += r.servings
    daily += len(r.brands)
    print(f"Day {day} (steps={cfg.day_steps[day]}): brands={len(r.brands)}/16, servings={r.servings}, ok={r.ok}")
    agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]

print(f"RESULT Q18: L={len(strat.visited_brands)}/16, D={daily}/112, Q={servings}")
