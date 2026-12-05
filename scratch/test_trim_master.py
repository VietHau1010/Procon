import sys
sys.path.insert(0, ".")
import json
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon.planner_contest.construct import construct_master
from hexudon.planner_contest.engine import make_context
from hexudon.planner_contest.decoder import decode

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

ctx4 = make_context(cfg, 4, agents, {}, [s.stocks for s in cfg.spots], strat.visited_brands, weights=strat.weights)
sol4 = construct_master(ctx4)

table = ctx4.dist_step
spot_cells = ctx4.spot_cells

def calc_cost(slot, tour):
    c = ctx4.start_of_patrol(slot)
    s = 0
    for sp in tour:
        s += table.cost(c, spot_cells[sp])
        c = spot_cells[sp]
    return s

# Check each tour cost
for slot, t in enumerate(sol4.tours):
    cost = calc_cost(slot, t)
    print(f"Tour {slot} before trim: cost={cost} vs max_steps={ctx4.steps}, len={len(t)}")

# Now trim redundant spots from tours that exceed ctx4.steps:
for slot in range(ctx4.n_patrols):
    t = sol4.tours[slot]
    while calc_cost(slot, t) > ctx4.steps and len(t) > 1:
        # Find a spot that is either duplicated in t or whose brand has multiple spots in all tours
        brand_counts = {}
        for tour in sol4.tours:
            for s in tour:
                b = ctx4.spot_brand[s]
                brand_counts[b] = brand_counts.get(b, 0) + 1
        # find victim in t with brand_count > 1
        victim_idx = None
        for i in range(len(t) - 1, -1, -1):
            if brand_counts[ctx4.spot_brand[t[i]]] > 1:
                victim_idx = i
                break
        if victim_idx is not None:
            t.pop(victim_idx)
        else:
            break

for slot, t in enumerate(sol4.tours):
    cost = calc_cost(slot, t)
    print(f"Tour {slot} after trim: cost={cost} vs max_steps={ctx4.steps}, len={len(t)}")

dec4_trimmed = decode(ctx4, sol4)
print("Decoded after trim: brands =", len(dec4_trimmed.result.brands), "servings =", dec4_trimmed.result.servings, "truncated =", dec4_trimmed.truncated)
missing = set(cfg.brands) - dec4_trimmed.result.brands
print("Missing brands:", missing)
