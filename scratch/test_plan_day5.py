import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
from hexudon.planner_contest.engine import make_context, plan_day
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.coverage import rescue_coverage, _insert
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

ctx = make_context(cfg, 5, agents, road_status, stocks, visited_brands)

# Run plan_day with 3.0 seconds search
plan_res = plan_day(ctx, deadline=None, seed=0, max_iterations=500)
print(f"plan_day result on Day 5: ok={plan_res.result.ok}, brands={len(plan_res.result.brands)}/{len(cfg.brands)}, servings={plan_res.result.servings}")
missing = set(cfg.brands) - plan_res.result.brands
print(f"Missing brands: {missing}")
