import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day

def diagnose_match(name, replay_path):
    print(f"\n==================== Diagnosing {name} ====================")
    with open(replay_path, encoding='utf-8') as fp:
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

    for day in range(cfg.n_days):
        if day not in plans_by_day:
            break
        steps = cfg.day_steps[day]
        plan = plans_by_day[day]
        res = run_day(cfg, steps, agents, plan, stocks, road_status, strict_fuel=True)
        visited_brands.update(res.brands)
        missing = set(cfg.brands) - res.brands
        if missing:
            print(f"Day {day} (steps={steps}): MISSING BRANDS {missing} ({len(res.brands)}/{len(cfg.brands)})")
            for b in missing:
                spots = [s.pos for s in cfg.spots if s.brand == b]
                print(f"  Brand {b} spots: {spots}")
                for aid, a in enumerate(agents):
                    print(f"    Agent {aid} (kind={a.kind}) start_pos={a.pos}, fuel={a.fuel}")
        for aid, a in enumerate(agents):
            a.pos = res.end_pos[aid]
            a.fuel = res.end_fuel[aid]

diagnose_match('Q02', 'replays/contest-ca4f5676-t78-20261122-225817.jsonl')
diagnose_match('Q18', 'replays/contest-004df232-t78-20261122-215205.jsonl')
