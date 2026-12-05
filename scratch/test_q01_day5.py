import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
from hexudon.planner_contest.engine import make_context, safe_solution
from hexudon.planner_contest.coverage import rescue_coverage
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.objective import coverage_key, end_value

# Load Q01
with open('replays/contest-f06e9b26-t78-20261122-224721.jsonl', encoding='utf-8') as fp:
    lines = [json.loads(line) for line in fp]

for row in lines:
    if row.get('path') == '/api/game/config':
        cfg = MatchConfig.from_json(row['response'])
        break

plans_by_day = {}
for row in lines:
    if 'day' in row and 'plan' in row and row.get('ok'):
        plans_by_day[row['day']] = row['plan']

roles = [1, 0, 0, 0]
agents = [AgentState(kind=roles[i], pos=pos, fuel=cfg.fuel_limits) for i, pos in enumerate(cfg.agent_starts)]
road_status = {}
stocks = [s.stocks for s in cfg.spots]
visited_brands = set()

# Advance to Day 4
for day in range(5):
    res = run_day(cfg, cfg.day_steps[day], agents, plans_by_day[day], stocks, road_status, strict_fuel=True)
    visited_brands.update(res.brands)
    for aid, a in enumerate(agents):
        a.pos = res.end_pos[aid]
        a.fuel = res.end_fuel[aid]

print("State before Day 5:")
print(f"  Day 5 steps={cfg.day_steps[5]}")
for aid, a in enumerate(agents):
    print(f"  Agent {aid} pos={a.pos}, fuel={a.fuel}")

ctx = make_context(cfg, 5, agents, road_status, stocks, visited_brands)
sol, safe_dec = safe_solution(ctx, seed=0)
print(f"Safe solution: ok={safe_dec.result.ok}, brands={len(safe_dec.result.brands)}/{len(cfg.brands)}, servings={safe_dec.result.servings}")

# Test rescue_coverage with current code
res_sol, res_dec = rescue_coverage(ctx, sol, safe_dec)
print(f"rescue_coverage (current): brands={len(res_dec.result.brands)}, servings={res_dec.result.servings}")

# Now test rescue_coverage WITHOUT end_value restriction when brands increases:
print("\n--- Testing custom rescue without end_value restriction ---")
best_sol, best = sol, safe_dec
for brand in cfg.brands:
    if brand in best.result.brands:
        continue
    print(f"Missing brand: {brand}")
    spots = [si for si in cfg.spots_by_brand[brand] if ctx.stocks[si] > 0]
    for spot in spots:
        target = ctx.spot_cells[spot]
        for slot, tour in enumerate(best_sol.tours):
            start = ctx.start_of_patrol(slot)
            cost_to = ctx.dist_step.cost(start, target)
            print(f"  Slot {slot} (start {start}) -> spot {spot} (pos {target}): cost={cost_to} (budget {ctx.steps})")
            # Try inserting
            for idx in range(len(tour) + 1):
                for cut in (False, True):
                    from hexudon.planner_contest.coverage import _insert
                    trial = _insert(best_sol, slot, idx, spot, cut_tail=cut)
                    cand = decode(ctx, trial)
                    if cand.result.ok and len(cand.result.brands) > len(best.result.brands):
                        print(f"  >>> SUCCESS: slot={slot}, idx={idx}, cut={cut} -> brands={len(cand.result.brands)}, servings={cand.result.servings}, end_val={end_value(ctx, cand.result):.1f} vs base {end_value(ctx, best.result):.1f}")
                        best_sol, best = trial, cand
                        break
                if len(best.result.brands) == len(cfg.brands):
                    break
            if len(best.result.brands) == len(cfg.brands):
                break
