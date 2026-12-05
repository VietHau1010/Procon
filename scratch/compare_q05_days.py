import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day

with open('replays/contest-2dd1ab59-t78-20261122-222511.jsonl', encoding='utf-8') as fp:
    lines_old = [json.loads(l) for l in fp]
with open('replays/contest-2dd1ab59-t78-20261123-021454.jsonl', encoding='utf-8') as fp:
    lines_new = [json.loads(l) for l in fp]

for row in lines_old:
    if row.get('path') == '/api/game/config':
        cfg = MatchConfig.from_json(row['response'])
        break

plans_old = {}
for row in lines_old:
    if 'day' in row and 'plan' in row and row.get('ok'):
        plans_old[row['day']] = row['plan']

plans_new = {}
for row in lines_new:
    if 'day' in row and 'plan' in row and row.get('ok'):
        plans_new[row['day']] = row['plan']

roles = [1, 0, 0, 0, 0]
agents_old = [AgentState(kind=roles[i], pos=pos, fuel=cfg.fuel_limits) for i, pos in enumerate(cfg.agent_starts)]
agents_new = [AgentState(kind=roles[i], pos=pos, fuel=cfg.fuel_limits) for i, pos in enumerate(cfg.agent_starts)]
stocks_old = [s.stocks for s in cfg.spots]
stocks_new = [s.stocks for s in cfg.spots]

road_old = {}
road_new = {}

total_old = 0
total_new = 0
for day in range(10):
    res_old = run_day(cfg, cfg.day_steps[day], agents_old, plans_old[day], stocks_old, road_old, strict_fuel=True)
    res_new = run_day(cfg, cfg.day_steps[day], agents_new, plans_new[day], stocks_new, road_new, strict_fuel=True)
    for c, cnt in res_old.stay.items():
        road_old[c] = road_old.get(c, 0) + cnt
    for c, cnt in res_new.stay.items():
        road_new[c] = road_new.get(c, 0) + cnt

    for aid in range(cfg.n_agents):
        agents_old[aid].pos = res_old.end_pos[aid]
        agents_old[aid].fuel = res_old.end_fuel[aid]
        agents_new[aid].pos = res_new.end_pos[aid]
        agents_new[aid].fuel = res_new.end_fuel[aid]

    q_old = len(res_old.collections)
    q_new = len(res_new.collections)
    total_old += q_old
    total_new += q_new
    idle_new = [(-seq[-1] if seq and seq[-1] < 0 else 0) for seq in plans_new[day]]
    idle_old = [(-seq[-1] if seq and seq[-1] < 0 else 0) for seq in plans_old[day]]
    marker = " *** LOSS!" if q_new < q_old else (" +gain" if q_new > q_old else "")
    print(f'Day {day} (T={cfg.day_steps[day]}): old={q_old} new={q_new}{marker}')
    if q_new != q_old:
        print(f'  OLD idles={idle_old} end_fuel={res_old.end_fuel}')
        print(f'  NEW idles={idle_new} end_fuel={res_new.end_fuel}')
        print(f'  Road cost diff (top 5): {sorted([(abs(road_new.get(c,0) - road_old.get(c,0)), c) for c in set(list(road_old.keys())+list(road_new.keys()))], reverse=True)[:5]}')

print(f'\nTotal OLD={total_old} NEW={total_new} DIFF={total_new - total_old}')
