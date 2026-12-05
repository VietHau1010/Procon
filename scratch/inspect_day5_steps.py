import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
from hexudon.planner_contest.engine import make_context, safe_solution
from hexudon.planner_contest.coverage import rescue_coverage
from hexudon.planner_contest.alns import improve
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

for day in range(5):
    res = run_day(cfg, cfg.day_steps[day], agents, plans_by_day[day], stocks, road_status, strict_fuel=True)
    visited_brands.update(res.brands)
    for aid, a in enumerate(agents):
        a.pos = res.end_pos[aid]
        a.fuel = res.end_fuel[aid]

ctx = make_context(cfg, 5, agents, road_status, stocks, visited_brands)

sol, safe_dec = safe_solution(ctx, seed=0)
print(f"1. Safe solution: brands={len(safe_dec.result.brands)}, servings={safe_dec.result.servings}")
print(f"   Safe sol tours: {sol.tours}")

# Run ALNS
alns_res = improve(ctx, sol, max_iterations=500, seed=0)
print(f"2. ALNS solution: brands={len(alns_res.decoded.result.brands)}, servings={alns_res.decoded.result.servings}")
print(f"   ALNS sol tours: {alns_res.solution.tours}")

# Run rescue_coverage on ALNS
res_sol, res_dec = rescue_coverage(ctx, alns_res.solution, alns_res.decoded)
print(f"3. rescue_coverage on ALNS: brands={len(res_dec.result.brands)}, servings={res_dec.result.servings}")
print(f"   Missing from rescue_coverage: {set(cfg.brands) - res_dec.result.brands}")
