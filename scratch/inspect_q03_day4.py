import sys
sys.path.insert(0, ".")
import json
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon.planner_hau.strategy import MatchStrategist
from hexudon.planner_hau.coverage import rescue_coverage
from hexudon.planner_hau.objective import coverage_key, end_value
from hexudon.planner_hau.engine import make_context

for line in open("replays/contest-1addebd7-t78-20261120-214237.jsonl"):
    obj = json.loads(line)
    if obj.get("path") == "/api/game/config":
        cfg = MatchConfig.from_json(obj["response"])
        break

strat = MatchStrategist(cfg, search_iterations=500, fast_roles=True)
roles = [0, 0, 0, 0, 1]
agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]

for day in range(4):
    st = DayState(day=day, agents=agents, road_status={}, steps=cfg.day_steps[day])
    dec = strat.plan_day(st)
    r = dec.result
    agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]

# Day 4:
ctx4 = make_context(cfg, 4, agents, {}, [s.stocks for s in cfg.spots], strat.visited_brands, weights=strat.weights)
from hexudon.planner_hau.construct import construct
sol4 = construct(ctx4)
from hexudon.planner_hau.decoder import decode
dec4 = decode(ctx4, sol4)
print("Day 4 construct: brands =", len(dec4.result.brands), "servings =", dec4.result.servings)
from hexudon.planner_hau.alns import improve
res4 = improve(ctx4, sol4, max_iterations=500)
print("Day 4 ALNS: brands =", len(res4.decoded.result.brands), "servings =", res4.decoded.result.servings)
missing = set(cfg.brands) - res4.decoded.result.brands
print("Day 4 ALNS missing brands:", missing)

# Now test rescue_coverage:
sol_resc, dec_resc = rescue_coverage(ctx4, res4.solution, res4.decoded)
print("Day 4 after rescue_coverage: brands =", len(dec_resc.result.brands), "servings =", dec_resc.result.servings)
missing_resc = set(cfg.brands) - dec_resc.result.brands
print("Day 4 after rescue missing brands:", missing_resc)

# Let's inspect spots of brand 10 and 12
for b in [10, 12]:
    spots = cfg.spots_by_brand[b]
    for sp in spots:
        cell = cfg.spots[sp].pos
        min_d = min(ctx4.dist_step.cost(ctx4.start_of_patrol(p), cell) for p in range(ctx4.n_patrols))
        print(f"Brand {b}, spot {sp} at cell {cell}: min dist from patrol starts = {min_d} (day steps = {ctx4.steps})")
