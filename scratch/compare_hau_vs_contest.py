import sys
sys.path.insert(0, ".")
import json
import glob
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon import rules
from hexudon.planner_hau.strategy import MatchStrategist as HauStrategist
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

print(f"=== COMPARING HAU (commit 16f49aa) vs CURRENT CONTEST ON {len(configs)} REAL MAPS ===")
print(f"{'Map':8s} | {'HAU (16f49aa)':28s} | {'CURRENT CONTEST':28s} | {'Difference'}")
print("-" * 85)

for gid, payload in sorted(configs.items()):
    cfg = MatchConfig.from_json(payload)
    n_days = cfg.n_days
    
    # 1. Run HAU algorithm (commit 16f49aa)
    hau_strat = HauStrategist(cfg, search_iterations=100)
    hau_roles = hau_strat.select_roles()
    hau_agents = [AgentState(hau_roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]
    hau_servings = 0
    hau_daily = 0
    hau_ok = True
    for day in range(n_days):
        st = DayState(day=day, agents=hau_agents, road_status={}, steps=cfg.day_steps[day])
        dec = hau_strat.plan_day(st)
        r = dec.result
        if not r.ok: hau_ok = False
        hau_servings += r.servings
        hau_daily += len(r.brands)
        hau_agents = [AgentState(hau_roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]
    hau_L = len(hau_strat.visited_brands)
    
    # 2. Run CURRENT CONTEST algorithm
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
    
    hau_res = f"L={hau_L:2d}, D={hau_daily:3d}, Q={hau_servings:3d}"
    new_res = f"L={new_L:2d}, D={new_daily:3d}, Q={new_servings:3d}"
    diff_L = new_L - hau_L
    diff_D = new_daily - hau_daily
    diff_Q = new_servings - hau_servings
    diff_str = f"dL={diff_L:+d}, dD={diff_D:+d}, dQ={diff_Q:+d}"
    
    print(f"{gid[:8]:8s} | {hau_res:28s} | {new_res:28s} | {diff_str}")
