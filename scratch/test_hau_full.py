import sys
sys.path.insert(0, ".")
import json
import glob
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon.planner_hau.strategy import MatchStrategist as HauStrategist

configs = {}
for path in glob.glob("replays/*-t78-*.jsonl"):
    for line in open(path):
        obj = json.loads(line)
        if obj.get("path") == "/api/game/config":
            gid = obj.get("params", {}).get("game_id") or path.split("contest-")[1].split("-")[0]
            if gid not in configs:
                configs[gid] = obj["response"]
            break

print(f"=== TESTING HAU (16f49aa) ON {len(configs)} MAPS (search_iterations=500) ===")
for gid, payload in sorted(configs.items()):
    cfg = MatchConfig.from_json(payload)
    strat = HauStrategist(cfg, search_iterations=500, fast_roles=True)
    roles = strat.select_roles()
    agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]
    servings = 0
    daily = 0
    ok = True
    for day in range(cfg.n_days):
        st = DayState(day=day, agents=agents, road_status={}, steps=cfg.day_steps[day])
        dec = strat.plan_day(st)
        r = dec.result
        if not r.ok: ok = False
        servings += r.servings
        daily += len(r.brands)
        agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]
    L = len(strat.visited_brands)
    print(f"Map {gid[:8]}: L={L:2d}/{len(cfg.brands)}, D={daily:3d}/{len(cfg.brands)*cfg.n_days}, Q={servings:3d}, ok={ok}")
