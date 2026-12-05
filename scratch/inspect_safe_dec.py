import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
from hexudon.planner_contest.engine import make_context, safe_solution
from hexudon.planner_contest.decoder import decode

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

print(f"Safe dec ok={safe_dec.result.ok}, brands={len(safe_dec.result.brands)}, servings={safe_dec.result.servings}")
print(f"Safe dec brands: {sorted(safe_dec.result.brands)}")
print("Safe dec collections:")
for step, aid, spot in safe_dec.result.collections:
    s = cfg.spots[spot]
    print(f"  step={step}, agent={aid}, spot={spot} (pos {s.pos}, brand {s.brand})")
