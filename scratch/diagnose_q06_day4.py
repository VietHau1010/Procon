import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
import hexudon.planner_contest.engine as engine
from hexudon.planner_contest.construct import construct_master, construct_standard
from hexudon.planner_contest.decoder import decode
from hexudon.planner_contest.objective import coverage_key, end_value

with open('replays/contest-de0d6219-t78-20261122-212046.jsonl', encoding='utf-8') as fp:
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

for day in range(4):
    res = run_day(cfg, cfg.day_steps[day], agents, plans_by_day[day], stocks, road_status, strict_fuel=True)
    visited_brands.update(res.brands)
    for aid, a in enumerate(agents):
        a.pos = res.end_pos[aid]
        a.fuel = res.end_fuel[aid]

print(f"Q06 Day 4: steps={cfg.day_steps[4]}")
for aid, a in enumerate(agents):
    print(f"  Agent {aid} pos={a.pos}, fuel={a.fuel}")

ctx = engine.make_context(cfg, 4, agents, road_status, stocks, visited_brands)

sol_m = construct_master(ctx)
dec_m = decode(ctx, sol_m)
print(f"construct_master: brands={len(dec_m.result.brands)}, servings={dec_m.result.servings}, end_val={end_value(ctx, dec_m.result):.1f}")
missing_m = set(cfg.brands) - dec_m.result.brands
print(f"  missing_m: {missing_m}")

sol_s = construct_standard(ctx, coverage_first=True)
dec_s = decode(ctx, sol_s)
print(f"construct_standard: brands={len(dec_s.result.brands)}, servings={dec_s.result.servings}, end_val={end_value(ctx, dec_s.result):.1f}")
missing_s = set(cfg.brands) - dec_s.result.brands
print(f"  missing_s: {missing_s}")
