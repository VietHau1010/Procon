import json
import sys
sys.path.insert(0, ".")
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon.planner_hau.strategy import MatchStrategist as HauStrategist
from hexudon.planner_contest.strategy import MatchStrategist as ContestStrategist

for line in open("replays/contest-m14-Q06-t78-20261122-093858.jsonl"):
    obj = json.loads(line)
    if obj.get("path") == "/api/game/config":
        cfg = MatchConfig.from_json(obj["response"])
        break

old_days = [53, 107, 59, 130, 65, 53, 127, 86, 127, 62]

# Run HauStrategist with 2.0s
hau = HauStrategist(cfg, search_seconds=2.0)
roles = hau.select_roles()
print("HAU selected roles:", roles)
agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]

total_hau_q = 0
for day in range(cfg.n_days):
    st = DayState(day=day, agents=agents, road_status={}, steps=cfg.day_steps[day])
    dec = hau.plan_day(st)
    r = dec.result
    total_hau_q += r.servings
    print(f"HAU Day {day}: serv={r.servings:3d} (morning={old_days[day]:3d}, diff={r.servings - old_days[day]:+d}), brands={len(r.brands)}/{len(cfg.brands)}, ok={r.ok}")
    agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]

print(f"Total HAU Q: {total_hau_q} vs morning Q: {sum(old_days)}")
