import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
from hexudon.planner_contest.engine import make_context, safe_solution
from hexudon.planner_contest.coverage import rescue_coverage
from hexudon.planner_contest.alns import improve
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.objective import coverage_key, end_value

with open('replays/contest-ca4f5676-t78-20261122-225817.jsonl', encoding='utf-8') as fp:
    lines = [json.loads(line) for line in fp]

for row in lines:
    if row.get('path') == '/api/game/config':
        cfg = MatchConfig.from_json(row['response'])
        break

plans_by_day = {}
for row in lines:
    if 'day' in row and 'plan' in row and row.get('ok'):
        plans_by_day[row['day']] = row['plan']

roles = [0] * cfg.n_agents
for row in lines:
    if 'assignment' in row:
        roles = row['assignment']
        break

agents = [AgentState(kind=roles[i], pos=pos, fuel=cfg.fuel_limits) for i, pos in enumerate(cfg.agent_starts)]
road_status = {}
stocks = [s.stocks for s in cfg.spots]
visited_brands = set()

for day in range(8):
    res = run_day(cfg, cfg.day_steps[day], agents, plans_by_day[day], stocks, road_status, strict_fuel=True)
    visited_brands.update(res.brands)
    for aid, a in enumerate(agents):
        a.pos = res.end_pos[aid]
        a.fuel = res.end_fuel[aid]

print(f"Q02 Day 8: steps={cfg.day_steps[8]}")
ctx = make_context(cfg, 8, agents, road_status, stocks, visited_brands)

sol, safe_dec = safe_solution(ctx, seed=0)
print(f"Safe solution: brands={len(safe_dec.result.brands)}, servings={safe_dec.result.servings}")
missing = set(cfg.brands) - safe_dec.result.brands
print(f"  Missing: {missing}")

res_sol, res_dec = rescue_coverage(ctx, sol, safe_dec)
print(f"rescue_coverage: brands={len(res_dec.result.brands)}, servings={res_dec.result.servings}")
missing = set(cfg.brands) - res_dec.result.brands
print(f"  Missing: {missing}")

# Check distance from agents to spot of brand 3
spot3 = [si for si, s in enumerate(cfg.spots) if s.brand == 3][0]
spot3_pos = cfg.spots[spot3].pos
for slot in range(ctx.n_patrols):
    start = ctx.start_of_patrol(slot)
    cost = ctx.dist_step.cost(start, spot3_pos)
    print(f"Patrol slot {slot} (start {start}) -> spot 3 (pos {spot3_pos}): cost={cost}")
