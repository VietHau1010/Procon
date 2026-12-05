from scratch.verify_clean import test_q02_day8
import json
from hexudon.model import MatchConfig, AgentState
from hexudon.simulator import run_day
from hexudon.planner_contest.engine import make_context, safe_solution
from hexudon.planner_contest.alns import improve
from hexudon.planner_contest.coverage import rescue_coverage, rescue_servings
from hexudon.planner_contest.dense_search import improve_dense, abundant
from hexudon.planner_contest.polish import fill_idle_suffixes
from hexudon.planner_contest.objective import coverage_key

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

sol, first = safe_solution(ctx, seed=0)
print(f"1. safe_solution: brands={len(first.result.brands)}, servings={first.result.servings}")

res_alns = improve(ctx, sol, max_iterations=500, seed=0)
print(f"2. ALNS: brands={len(res_alns.decoded.result.brands)}, servings={res_alns.decoded.result.servings}")

final = max((first, res_alns.decoded), key=lambda d: coverage_key(ctx, d))
final_sol = res_alns.solution if final is res_alns.decoded else sol
print(f"3. max(first, alns): brands={len(final.result.brands)}, servings={final.result.servings}")

final_sol, final = rescue_coverage(ctx, final_sol, final)
print(f"4. rescue_coverage: brands={len(final.result.brands)}, servings={final.result.servings}")

if abundant(ctx):
    final_sol, final = improve_dense(ctx, final_sol, final)
    print(f"5. improve_dense: brands={len(final.result.brands)}, servings={final.result.servings}")

final_sol, higher_q = rescue_servings(ctx, final_sol, final)
if coverage_key(ctx, higher_q) > coverage_key(ctx, final):
    final = higher_q
print(f"6. rescue_servings: brands={len(final.result.brands)}, servings={final.result.servings}")

final = fill_idle_suffixes(ctx, final)
print(f"7. fill_idle_suffixes: brands={len(final.result.brands)}, servings={final.result.servings}")
