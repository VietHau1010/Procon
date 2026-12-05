import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
from hexudon.planner_contest.engine import make_context, plan_day

def test_full_match(replay_path, name):
    print(f"\n==================== Testing full match: {name} ====================")
    with open(replay_path, encoding='utf-8') as fp:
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

    total_d = 0
    total_q = 0

    for day in range(cfg.n_days):
        ctx = make_context(cfg, day, agents, road_status, stocks, visited_brands)
        plan_dec = plan_day(ctx, deadline=None, seed=0, max_iterations=400)
        res = plan_dec.result
        visited_brands.update(res.brands)
        total_d += len(res.brands)
        total_q += res.servings
        missing = set(cfg.brands) - res.brands
        print(f"Day {day} (steps={cfg.day_steps[day]}): brands={len(res.brands)}/{len(cfg.brands)}, servings={res.servings}"
              + (f" -- MISSING {missing}" if missing else ""))
        for aid, a in enumerate(agents):
            a.pos = res.end_pos[aid]
            a.fuel = res.end_fuel[aid]

    print(f"TOTAL: L={len(visited_brands)}/{len(cfg.brands)}, D={total_d}, Q={total_q}")

test_full_match('replays/contest-f06e9b26-t78-20261122-224721.jsonl', 'Q01 with current code')
