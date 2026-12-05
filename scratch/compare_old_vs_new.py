import sys
sys.path.insert(0, ".")
import json
import glob
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon import rules
from hexudon.planner.strategy import MatchStrategist as OldStrategist
from hexudon.planner_contest.strategy import MatchStrategist as ContestStrategist

configs = {}
for path in glob.glob("replays/*-t78-*.jsonl"):
    for line in open(path):
        obj = json.loads(line)
        if obj.get("path") == "/api/game/config":
            gid = obj.get("params", {}).get("game_id") or path.split("contest-")[1].split("-")[0]
            if gid not in configs:
                configs[gid] = obj["response"]
            break

print(f"=== COMPARING OLD ALGORITHM (ALNS) vs CONTEST ON {len(configs)} REAL MAPS ===")
print(f"{'Map':8s} | {'OLD (alns)':28s} | {'NEW (contest)':28s} | {'Difference'}")
print("-" * 85)

for gid, payload in sorted(configs.items()):
    cfg = MatchConfig.from_json(payload)
    n_days = cfg.n_days
    
    # 1. Run OLD algorithm (hexudon.planner)
    old_strat = OldStrategist(cfg, search_iterations=100)
    old_roles = old_strat.select_roles()
    old_agents = [AgentState(old_roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]
    old_servings = 0
    old_daily = 0
    old_ok = True
    for day in range(n_days):
        st = DayState(day=day, agents=old_agents, road_status={}, steps=cfg.day_steps[day])
        dec = old_strat.plan_day(st)
        r = dec.result
        if not r.ok: old_ok = False
        old_servings += r.servings
        old_daily += len(r.brands)
        old_agents = [AgentState(old_roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]
    old_L = len(old_strat.visited_brands)
    
    # 2. Run NEW algorithm (hexudon.planner_contest)
    new_strat = ContestStrategist(cfg, search_iterations=100)
    new_roles = new_strat.select_roles()
    new_agents = [AgentState(new_roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]
    new_servings = 0
    new_daily = 0
    new_ok = True
    for day in range(n_days):
        st = DayState(day=day, agents=new_agents, road_status={}, steps=cfg.day_steps[day])
        dec = new_strat.plan_day(st)
        r = dec.result
        if not r.ok: new_ok = False
        new_servings += r.servings
        new_daily += len(r.brands)
        new_agents = [AgentState(new_roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]
    new_L = len(new_strat.visited_brands)
    
    old_res = f"L={old_L:2d}, D={old_daily:3d}, Q={old_servings:3d}"
    new_res = f"L={new_L:2d}, D={new_daily:3d}, Q={new_servings:3d}"
    diff_L = new_L - old_L
    diff_D = new_daily - old_daily
    diff_Q = new_servings - old_servings
    diff_str = f"dL={diff_L:+d}, dD={diff_D:+d}, dQ={diff_Q:+d}"
    
    print(f"{gid[:8]:8s} | {old_res:28s} | {new_res:28s} | {diff_str}")
