import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day

# Load replay
with open('replays/contest-f06e9b26-t78-20261122-224721.jsonl', encoding='utf-8') as fp:
    lines = [json.loads(line) for line in fp]

for row in lines:
    if row.get('path') == '/api/game/config':
        cfg_dict = row['response']
        break

cfg = MatchConfig.from_json(cfg_dict)
print(f"Loaded config: 32x32, n_days={cfg.n_days}, day_steps={cfg.day_steps}")

plans_by_day = {}
for row in lines:
    if 'day' in row and 'plan' in row and row.get('ok'):
        plans_by_day[row['day']] = row['plan']

roles = [1, 0, 0, 0]
for row in lines:
    if 'assignment' in row:
        roles = row['assignment']
        break
print("Roles:", roles)

agents = [AgentState(kind=roles[i], pos=pos, fuel=cfg.fuel_limits) for i, pos in enumerate(cfg.agent_starts)]

road_status = {}
stocks = [s.stocks for s in cfg.spots]
visited_brands = set()

for day in range(10):
    steps = cfg.day_steps[day]
    plan = plans_by_day.get(day)
    res = run_day(cfg, steps, agents, plan, stocks, road_status, strict_fuel=True)
    visited_brands.update(res.brands)
    missing = set(cfg.brands) - res.brands
    print(f"Day {day} (steps={steps}): ok={res.ok}, brands={len(res.brands)}/{len(cfg.brands)}, servings={res.servings}")
    if missing:
        print(f"   MISSING BRANDS on Day {day}: {missing}")
        for b in missing:
            spots_of_b = [s for s in cfg.spots if s.brand == b]
            print(f"   Spots of missing brand {b}: {[s.pos for s in spots_of_b]}")
            for aid, a in enumerate(agents):
                print(f"      Agent {aid} (kind={a.kind}) start_pos={a.pos}, fuel={a.fuel}")
    # update agents
    for aid, a in enumerate(agents):
        a.pos = res.end_pos[aid]
        a.fuel = res.end_fuel[aid]
