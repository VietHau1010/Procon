import sys
sys.path.insert(0, ".")
import json
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon.planner_hau.strategy import MatchStrategist

for line in open("replays/contest-004df232-t78-20261122-121218.jsonl"):
    obj = json.loads(line)
    if obj.get("path") == "/api/game/config":
        cfg = MatchConfig.from_json(obj["response"])
        break

strat = MatchStrategist(cfg, search_iterations=200, fast_roles=True)
roles = [0, 1, 0, 0] # Notice in replay at 09:32, roles was [0, 1, 0, 0]!
agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]

for day in range(cfg.n_days):
    st = DayState(day=day, agents=agents, road_status={}, steps=cfg.day_steps[day])
    dec = strat.plan_day(st)
    r = dec.result
    missing = set(cfg.brands) - r.brands
    print(f"Day {day} (steps={cfg.day_steps[day]}): brands={len(r.brands)}/16 (missing={missing}), servings={r.servings}, ok={r.ok}")
    agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]
