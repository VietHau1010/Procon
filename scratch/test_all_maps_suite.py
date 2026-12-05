import sys; sys.path.insert(0, '.')
import json, glob
from hexudon.model import MatchConfig, AgentState, DayState
from hexudon import rules
from hexudon.planner_contest.strategy import MatchStrategist

configs = {}
for path in glob.glob('replays/*-t78-*.jsonl'):
    for line in open(path):
        obj = json.loads(line)
        if obj.get('path') == '/api/game/config':
            gid = obj.get('params', {}).get('game_id') or path.split('contest-')[1].split('-')[0]
            if gid not in configs:
                configs[gid] = obj['response']
            break

print(f"=== TESTING PLANNER CONTEST ACROSS {len(configs)} REAL COMPETITION MAPS ===")

all_passed = True
results = []

for gid, payload in sorted(configs.items()):
    cfg = MatchConfig.from_json(payload)
    w, h = cfg.width, cfg.height
    n_ag = cfg.n_agents
    n_sp = len(cfg.spots)
    n_br = len(cfg.brands)
    n_days = cfg.n_days
    
    # Run MatchStrategist with 0 ALNS (pure fast constructive + decode) or 50 ALNS for fast validation
    strat = MatchStrategist(cfg, search_iterations=50)
    roles = strat.select_roles()
    agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]
    road_status = {}
    
    total_servings = 0
    total_daily = 0
    all_ok = True
    
    for day in range(n_days):
        state = DayState(day=day, agents=agents, road_status=road_status, steps=cfg.day_steps[day])
        decoded = strat.plan_day(state)
        r = decoded.result
        if not r.ok:
            all_ok = False
        total_servings += r.servings
        total_daily += len(r.brands)
        agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]
    
    L_target = n_br
    D_target = n_br * n_days
    L_got = len(strat.visited_brands)
    
    status_str = "PASS" if (all_ok and L_got == L_target and total_daily == D_target) else "FAIL"
    if status_str == "FAIL":
        all_passed = False
    
    print(f"Map {gid[:8]} ({w}x{h}, N={n_ag}, spots={n_sp}, fuel={cfg.fuel_limits}): L={L_got}/{L_target}, D={total_daily}/{D_target}, Q={total_servings}, ok={all_ok} -> {status_str}")

print("=" * 60)
print(f"OVERALL RESULT: {'ALL MAPS PASSED 100%' if all_passed else 'SOME MAPS FAILED'}")
