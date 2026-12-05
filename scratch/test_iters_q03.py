import json
import time
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
import hexudon.planner_contest.engine as engine
from hexudon.planner_contest.construct import construct_master, construct_standard
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.objective import coverage_key

with open('replays/contest-1addebd7-t78-20261122-221305.jsonl', encoding='utf-8') as fp:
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

# Day 0: let's test 400 iterations vs 2000 iterations
ctx = engine.make_context(cfg, 0, agents, road_status, stocks, visited_brands)

plan_400 = engine.plan_day(ctx, deadline=None, seed=0, max_iterations=400)
print(f"Q03 Day 0 (400 iters): brands={len(plan_400.result.brands)}, servings={plan_400.result.servings}")

plan_3000 = engine.plan_day(ctx, deadline=None, seed=0, max_iterations=3000)
print(f"Q03 Day 0 (3000 iters): brands={len(plan_3000.result.brands)}, servings={plan_3000.result.servings}")
