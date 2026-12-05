import sys
sys.path.insert(0, ".")
import json
import glob
from hexudon.model import MatchConfig, AgentState, DayState

# Let's import the current planner_contest modules
import hexudon.planner_contest.construct as con_mod
import hexudon.planner_contest.objective as obj_mod
from hexudon.planner_contest.strategy import MatchStrategist

# Restore the original master meet and construct dispatch
def refined_construct(ctx, rng=None, max_inserts=400, coverage_first=True):
    avg_stock = sum(ctx.stocks) / max(1, len(ctx.stocks))
    if avg_stock >= ctx.n_patrols:
        try:
            return con_mod.construct_master(ctx, rng)
        except Exception:
            pass
    return con_mod.construct_standard(ctx, rng, max_inserts=max_inserts, coverage_first=coverage_first)

con_mod.construct = refined_construct

# Test on Q06 (de0d6219)
for line in open("replays/contest-m14-Q06-t78-20261122-093858.jsonl"):
    obj = json.loads(line)
    if obj.get("path") == "/api/game/config":
        cfg = MatchConfig.from_json(obj["response"])
        break

strat = MatchStrategist(cfg, search_seconds=2.0)
roles = [0, 0, 0, 1, 0, 0]
agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]

old_days = [53, 107, 59, 130, 65, 53, 127, 86, 127, 62]
total_q = 0
for day in range(cfg.n_days):
    st = DayState(day=day, agents=agents, road_status={}, steps=cfg.day_steps[day])
    dec = strat.plan_day(st)
    r = dec.result
    total_q += r.servings
    print(f"Day {day}: serv={r.servings:3d} (morning={old_days[day]:3d}, diff={r.servings - old_days[day]:+d}), brands={len(r.brands)}/{len(cfg.brands)}, ok={r.ok}")
    agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]

print(f"Total Q06: {total_q} vs morning {sum(old_days)}")
