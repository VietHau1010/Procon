import sys
sys.path.insert(0, ".")
import json
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon.planner_contest.construct import construct_master
from hexudon.planner_contest.engine import make_context
from hexudon.planner_contest.decoder import decode

# Test on Q03 Day 4
for line in open("replays/contest-1addebd7-t78-20261120-214237.jsonl"):
    obj = json.loads(line)
    if obj.get("path") == "/api/game/config":
        cfg = MatchConfig.from_json(obj["response"])
        break

from hexudon.planner_contest.strategy import MatchStrategist
strat = MatchStrategist(cfg, search_iterations=50, fast_roles=True)
roles = [0, 0, 0, 0, 1]
agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]

for day in range(4):
    st = DayState(day=day, agents=agents, road_status={}, steps=cfg.day_steps[day])
    dec = strat.plan_day(st)
    r = dec.result
    agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]

# Day 4 context:
ctx4 = make_context(cfg, 4, agents, {}, [s.stocks for s in cfg.spots], strat.visited_brands, weights=strat.weights)
sol4 = construct_master(ctx4)
dec4 = decode(ctx4, sol4)
print("Initial Day 4 master construct: brands =", len(dec4.result.brands), "servings =", dec4.result.servings, "truncated =", dec4.truncated)
missing = set(cfg.brands) - dec4.result.brands
print("Missing brands:", missing)
for slot, t in enumerate(sol4.tours):
    print(f"Tour {slot}: len={len(t)}, spots={t}")
