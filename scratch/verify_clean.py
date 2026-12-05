import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
from hexudon.planner_contest.engine import make_context, plan_day

def test_q01_day5():
    with open('replays/contest-f06e9b26-t78-20261122-224721.jsonl', encoding='utf-8') as fp:
        lines = [json.loads(line) for line in fp]
    for row in lines:
        if row.get('path') == '/api/game/config':
            cfg = MatchConfig.from_json(row['response'])
            break
    plans_by_day = {row['day']: row['plan'] for row in lines if 'day' in row and 'plan' in row and row.get('ok')}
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
    plan_dec = plan_day(ctx, deadline=None, seed=0, max_iterations=500)
    print(f"VERIFICATION Q01 Day 5: ok={plan_dec.result.ok}, brands={len(plan_dec.result.brands)}/{len(cfg.brands)}, servings={plan_dec.result.servings}")

def test_q02_day8():
    with open('replays/contest-ca4f5676-t78-20261122-225817.jsonl', encoding='utf-8') as fp:
        lines = [json.loads(line) for line in fp]
    for row in lines:
        if row.get('path') == '/api/game/config':
            cfg = MatchConfig.from_json(row['response'])
            break
    plans_by_day = {row['day']: row['plan'] for row in lines if 'day' in row and 'plan' in row and row.get('ok')}
    roles = [0, 1, 0, 0]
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
    ctx = make_context(cfg, 8, agents, road_status, stocks, visited_brands)
    plan_dec = plan_day(ctx, deadline=None, seed=0, max_iterations=500)
    print(f"VERIFICATION Q02 Day 8: ok={plan_dec.result.ok}, brands={len(plan_dec.result.brands)}/{len(cfg.brands)}, servings={plan_dec.result.servings}")

test_q01_day5()
test_q02_day8()
