import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
from hexudon.planner_contest.engine import make_context
from hexudon.planner_contest.construct import construct_master, construct_standard
from hexudon.planner_contest.decoder import decode

with open('replays/contest-004df232-t78-20261122-215205.jsonl', encoding='utf-8') as fp:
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

for day in range(6):
    res = run_day(cfg, cfg.day_steps[day], agents, plans_by_day[day], stocks, road_status, strict_fuel=True)
    visited_brands.update(res.brands)
    for aid, a in enumerate(agents):
        a.pos = res.end_pos[aid]
        a.fuel = res.end_fuel[aid]

print(f"Q18 Day 6: steps={cfg.day_steps[6]}")
ctx = make_context(cfg, 6, agents, road_status, stocks, visited_brands)

sol_m = construct_master(ctx)
dec_m = decode(ctx, sol_m)
print(f"construct_master: brands={len(dec_m.result.brands)}/{len(cfg.brands)}, servings={dec_m.result.servings}")

sol_s = construct_standard(ctx, coverage_first=True)
dec_s = decode(ctx, sol_s)
print(f"construct_standard: brands={len(dec_s.result.brands)}/{len(cfg.brands)}, servings={dec_s.result.servings}")
