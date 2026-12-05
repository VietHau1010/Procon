import sys
sys.path.insert(0, ".")
import json
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon.planner_contest.strategy import MatchStrategist
import hexudon.planner_contest.alns as alns_mod
from hexudon.planner_contest.objective import coverage_key

# Test on Q03
for line in open("replays/contest-1addebd7-t78-20261120-214237.jsonl"):
    obj = json.loads(line)
    if obj.get("path") == "/api/game/config":
        cfg = MatchConfig.from_json(obj["response"])
        break

# In alns, when updating coverage_sol:
# require fuel safety before last day
orig_improve = alns_mod.improve

def safe_improve(ctx, start, deadline=None, max_iterations=200, seed=0, on_better=None, on_progress=None):
    from hexudon.planner_contest.decoder import decode
    from hexudon.planner_contest.construct import repair, destroy_random
    from hexudon.planner_contest.alns import Roulette, DESTROY_OPS, REPAIR_OPS, DESTROY_FUNCS, AlnsResult, RRT_BAND, ADAPT_EVERY, RESTART_AFTER, REWARD_BEST, REWARD_BETTER, REWARD_ACCEPT
    import random, time

    rng = random.Random(seed)
    cur = start.copy()
    cur_dec = decode(ctx, cur)
    best, best_dec = cur.copy(), cur_dec
    coverage_sol, coverage_dec = cur.copy(), cur_dec
    began = time.monotonic()

    def is_fuel_safe(dec):
        if ctx.days_left <= 0:
            return True
        # Patrols shouldn't end below 20 fuel unless tanker is nearby
        table = ctx.dist_step
        car_cells = [dec.result.end_pos[c] for c in ctx.cars]
        for p in ctx.patrols:
            f = dec.result.end_fuel[p]
            if f < 25:
                pos = dec.result.end_pos[p]
                if not car_cells or min(table.cost(pos, cc) for cc in car_cells) > 2:
                    return False
        return True

    destroy = Roulette(DESTROY_OPS)
    repair_ops = Roulette(REPAIR_OPS)
    since_best = 0
    it = 0
    max_stops = max(1, ctx.config.n_agents)

    while it < max_iterations:
        if deadline is not None and time.monotonic() >= deadline:
            break
        it += 1
        d_name = destroy.pick(rng)
        r_name = repair_ops.pick(rng)
        q = rng.randint(1, max(1, min(4, max_stops)))
        cand = DESTROY_FUNCS[d_name](ctx, cur.copy(), rng, q)
        cand = repair(ctx, cand, rng, mode=r_name)
        cand_dec = decode(ctx, cand)
        s = cand_dec.score

        # Coverage solution update
        cand_key = coverage_key(ctx, cand_dec)
        cov_key = coverage_key(ctx, coverage_dec)
        if cand_dec.result.ok:
            # If strictly more brands, always accept
            if cand_key[:2] > cov_key[:2]:
                coverage_sol, coverage_dec = cand.copy(), cand_dec
            elif cand_key[:2] == cov_key[:2] and cand_key[2] > cov_key[2] and is_fuel_safe(cand_dec):
                coverage_sol, coverage_dec = cand.copy(), cand_dec

        if s > best_dec.score:
            best, best_dec = cand.copy(), cand_dec
            cur, cur_dec = cand, cand_dec
            destroy.award(d_name, REWARD_BEST)
            repair_ops.award(r_name, REWARD_BEST)
            since_best = 0
        elif s > cur_dec.score:
            cur, cur_dec = cand, cand_dec
            destroy.award(d_name, REWARD_BETTER)
            repair_ops.award(r_name, REWARD_BETTER)
            since_best += 1
        elif s >= best_dec.score - RRT_BAND * ctx.weights.B:
            cur, cur_dec = cand, cand_dec
            destroy.award(d_name, REWARD_ACCEPT)
            repair_ops.award(r_name, REWARD_ACCEPT)
            since_best += 1
        else:
            destroy.award(d_name, 0.0)
            repair_ops.award(r_name, 0.0)
            since_best += 1

        if it % ADAPT_EVERY == 0:
            destroy.adapt()
            repair_ops.adapt()
        if since_best >= RESTART_AFTER:
            cur = destroy_random(ctx, best.copy(), rng, max(2, max_stops // 2))
            cur = repair(ctx, cur, rng, mode="coverage")
            cur_dec = decode(ctx, cur)
            since_best = 0

    return AlnsResult(coverage_sol, coverage_dec, it, time.monotonic() - began)

alns_mod.improve = safe_improve

strat = MatchStrategist(cfg, search_iterations=200, fast_roles=True)
roles = [0, 0, 0, 0, 1]
agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]
for day in range(cfg.n_days):
    st = DayState(day=day, agents=agents, road_status={}, steps=cfg.day_steps[day])
    dec = strat.plan_day(st)
    r = dec.result
    missing = set(cfg.brands) - r.brands
    print(f"Day {day} (steps={cfg.day_steps[day]}): brands={len(r.brands)}/20 (missing={missing}), servings={r.servings}, fuel={r.end_fuel}")
    agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]

print(f"TOTAL Q03: L={len(strat.visited_brands)}/20, D={strat.daily_types_total}/200, Q={strat.servings_total}")
