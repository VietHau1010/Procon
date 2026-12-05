import sys
sys.path.insert(0, ".")
import json
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon.planner_contest import construct as con_mod
from hexudon.planner_contest.strategy import MatchStrategist

for line in open("replays/contest-1addebd7-t78-20261120-214237.jsonl"):
    obj = json.loads(line)
    if obj.get("path") == "/api/game/config":
        cfg = MatchConfig.from_json(obj["response"])
        break

strat = MatchStrategist(cfg, search_iterations=200, fast_roles=True)
roles = [0, 0, 0, 0, 1]
agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]
for day in range(cfg.n_days):
    st = DayState(day=day, agents=agents, road_status={}, steps=cfg.day_steps[day])
    dec = strat.plan_day(st)
    r = dec.result
    missing = set(cfg.brands) - r.brands
    print(f"Day {day} (steps={cfg.day_steps[day]}): brands={len(r.brands)}/20 (missing={missing}), servings={r.servings}")
    agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]

print(f"TOTAL Q03: L={len(strat.visited_brands)}/20, D={strat.daily_types_total}/200, Q={strat.servings_total}")
