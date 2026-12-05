import sys
sys.path.insert(0, ".")
import json
import glob
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon.planner_contest.strategy import MatchStrategist

configs = {}
for path in sorted(glob.glob("replays/*-t78-*.jsonl"), reverse=True):
    for line in open(path):
        obj = json.loads(line)
        if obj.get("path") == "/api/game/config":
            gid = obj.get("params", {}).get("game_id") or path.split("contest-")[1].split("-")[0]
            if gid not in configs:
                configs[gid] = obj["response"]
            break

print(f"=== FINAL BENCHMARK ACROSS ALL {len(configs)} REAL COMPETITION MAPS ===", flush=True)
print(f"{'Map':8s} | {'Size':7s} | {'N':2s} | {'Fuel':4s} | {'L':8s} | {'D':9s} | {'Q (servings)':12s} | {'Status'}", flush=True)
print("-" * 75, flush=True)

for gid, payload in sorted(configs.items()):
    cfg = MatchConfig.from_json(payload)
    w, h = cfg.width, cfg.height
    n_br = len(cfg.brands)
    n_days = cfg.n_days
    L_target = n_br
    D_target = n_br * n_days

    strat = MatchStrategist(cfg, search_iterations=200, fast_roles=True)
    roles = strat.select_roles()
    agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]

    servings = 0
    daily = 0
    all_ok = True
    for day in range(n_days):
        st = DayState(day=day, agents=agents, road_status={}, steps=cfg.day_steps[day])
        dec = strat.plan_day(st)
        r = dec.result
        if not r.ok: all_ok = False
        servings += r.servings
        daily += len(r.brands)
        agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]

    L_got = len(strat.visited_brands)
    status = "100% PERFECT" if (all_ok and L_got == L_target and daily == D_target) else f"{daily}/{D_target}"
    print(f"{gid[:8]:8s} | {w}x{h}   | {cfg.n_agents} | {cfg.fuel_limits:4d} | {L_got:2d}/{L_target:2d}   | {daily:3d}/{D_target:3d}   | {servings:4d} servings | {status}", flush=True)
