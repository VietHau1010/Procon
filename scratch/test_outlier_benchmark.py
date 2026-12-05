import sys; sys.path.insert(0, '.')
import json
from hexudon.model import MatchConfig, AgentState
from hexudon import rules
from hexudon.planner_contest.construct import build_master_cycle, trim_excess_stock, greedy_fill
from hexudon.planner_contest.engine import make_context
from hexudon.planner_contest.decoder import decode
from hexudon.planner.solution import DaySolution, Meet
from hexudon.planner.roles import centrality
from hexudon.planner_contest.alns import improve
import hexudon.planner_contest.objective as obj_mod

with open('replays/contest-087d9b9a-t78-20261112-165702.jsonl') as f:
    for line in f:
        obj = json.loads(line)
        if obj.get('path') == '/api/game/config':
            cfg = MatchConfig.from_json(obj['response'])
            break

c_scores = centrality(cfg)
best_refuel_idx = c_scores.index(min(c_scores))
roles = [rules.PATROL] * cfg.n_agents
roles[best_refuel_idx] = rules.REFUEL
agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits) for i in range(cfg.n_agents)]

# Patch objective.end_value to penalize distance to solitary outliers for tomorrow
orig_end_val = obj_mod.end_value

def smart_end_value(ctx, result):
    val = orig_end_val(ctx, result)
    if ctx.next_steps > 0 and hasattr(ctx, 'solitary_outliers') and ctx.solitary_outliers:
        table = ctx.dist_next or ctx.dist_step
        patrol_cells = [result.end_pos[i] for i in ctx.patrols]
        for sp in ctx.solitary_outliers:
            sp_c = ctx.spot_cells[sp]
            min_d = min((table.cost(c, sp_c) for c in patrol_cells), default=float('inf'))
            if min_d > 0:
                val -= ctx.weights.urgency * ctx.weights.B * min(1.0, min_d / max(1, ctx.next_steps))
    return val

obj_mod.end_value = smart_end_value

def build_smart_solution(ctx):
    table = ctx.dist_step
    cycle = build_master_cycle(ctx)
    n = len(cycle)
    spot_cells = ctx.spot_cells
    cycle_detours = {}
    for i, sp in enumerate(cycle):
        p_c = spot_cells[cycle[(i - 1) % n]]
        s_c = spot_cells[sp]
        n_c = spot_cells[cycle[(i + 1) % n]]
        d = table.cost(p_c, s_c) + table.cost(s_c, n_c) - table.cost(p_c, n_c)
        cycle_detours[sp] = d

    redundant_outliers = {sp for sp in cycle if len(ctx.config.spots_by_brand.get(ctx.spot_brand[sp], ())) >= 2 and cycle_detours[sp] >= 12}
    solitary_outliers = {sp for sp in cycle if len(ctx.config.spots_by_brand.get(ctx.spot_brand[sp], ())) == 1 and cycle_detours[sp] >= 20}
    ctx.solitary_outliers = solitary_outliers

    core_cycle = [sp for sp in cycle if not (ctx.steps <= 160 and sp in redundant_outliers)] or cycle

    tours = []
    sp_out = next(iter(solitary_outliers)) if solitary_outliers else None
    clean_cycle = [sp for sp in core_cycle if sp not in solitary_outliers] if solitary_outliers else core_cycle
    clean_n = len(clean_cycle)
    
    near_outliers = [s for s in range(ctx.n_patrols) if sp_out is not None and table.cost(ctx.start_of_patrol(s), spot_cells[sp_out]) <= 5]
    start_out_slot = near_outliers[0] if near_outliers else -1
    
    candidates_to_end_out = [s for s in range(ctx.n_patrols) if s != start_out_slot]
    end_out_slot = candidates_to_end_out[0] if (sp_out is not None and ctx.days_left > 0 and candidates_to_end_out) else -1
    
    for slot in range(ctx.n_patrols):
        start_c = ctx.start_of_patrol(slot)
        if slot == start_out_slot:
            entry_idx = min(range(clean_n), key=lambda i: table.cost(spot_cells[sp_out], spot_cells[clean_cycle[i]]))
            best_t = []
            for direction in [1, -1]:
                cur_t = [sp_out]
                cur_c = spot_cells[sp_out]
                steps = table.cost(start_c, cur_c)
                idx = entry_idx
                visited_in_tour = {sp_out}
                for _ in range(clean_n + 5):
                    sp = clean_cycle[idx]
                    nxt_c = spot_cells[sp]
                    s = table.cost(cur_c, nxt_c)
                    if steps + s > ctx.steps:
                        break
                    cur_t.append(sp)
                    visited_in_tour.add(sp)
                    steps += s
                    cur_c = nxt_c
                    idx = (idx + direction) % clean_n
                    if len(visited_in_tour) == clean_n + 1 and steps + 5 > ctx.steps:
                        break
                if len(cur_t) > len(best_t):
                    best_t = cur_t
            tours.append(best_t)
        elif slot == end_out_slot:
            best_t = []
            best_slack = 9999
            for entry_idx in range(clean_n):
                for direction in [1, -1]:
                    cur_c = start_c
                    cand = []
                    cost = 0
                    for step_i in range(clean_n):
                        nxt_sp = clean_cycle[(entry_idx + step_i * direction) % clean_n]
                        nxt_c = spot_cells[nxt_sp]
                        s = table.cost(cur_c, nxt_c)
                        dist_to_out = table.cost(nxt_c, spot_cells[sp_out])
                        total_if_branch = cost + s + dist_to_out
                        if total_if_branch + 2 <= ctx.steps:
                            slack = ctx.steps - (total_if_branch + 2)
                            cand_full = cand + [nxt_sp, sp_out]
                            if len(cand_full) > len(best_t) or (len(cand_full) == len(best_t) and slack < best_slack):
                                best_t = cand_full
                                best_slack = slack
                        cost += s
                        cur_c = nxt_c
                        cand.append(nxt_sp)
                        if cost > ctx.steps:
                            break
            if len(best_t) < 5:
                car_cycle = core_cycle
                car_n = len(car_cycle)
                entry_idx = min(range(car_n), key=lambda i: table.cost(start_c, spot_cells[car_cycle[i]]))
                best_t = [car_cycle[(entry_idx + i) % car_n] for i in range(min(car_n, 15))]
            tours.append(best_t)
        else:
            car_cycle = clean_cycle if (start_out_slot >= 0 or end_out_slot >= 0) else core_cycle
            car_n = len(car_cycle)
            entry_idx = min(range(car_n), key=lambda i: table.cost(start_c, spot_cells[car_cycle[i]]))
            best_t = []
            for direction in [1, -1]:
                cur_t = []
                cur_c = start_c
                steps = 0
                idx = entry_idx
                visited_in_tour = set()
                while True:
                    sp = car_cycle[idx]
                    nxt_c = spot_cells[sp]
                    s = table.cost(cur_c, nxt_c)
                    if steps + s > ctx.steps:
                        break
                    cur_t.append(sp)
                    visited_in_tour.add(sp)
                    steps += s
                    cur_c = nxt_c
                    idx = (idx + direction) % car_n
                    if len(visited_in_tour) == car_n and steps + 5 > ctx.steps:
                        break
                    if len(cur_t) >= car_n + 5:
                        break
                if len(cur_t) > len(best_t):
                    best_t = cur_t
            tours.append(best_t)

    # Coverage rescue
    covered_brands = {ctx.spot_brand[s] for t in tours for s in t}
    missing_brands = set(ctx.config.brands) - covered_brands
    for b in missing_brands:
        b_spots = ctx.config.spots_by_brand.get(b, ())
        if not b_spots:
            continue
        best_cand = None
        best_detour = 999999
        for sp in b_spots:
            sp_c = spot_cells[sp]
            for slot in range(ctx.n_patrols):
                cells = [ctx.start_of_patrol(slot)] + [spot_cells[s] for s in tours[slot]]
                for pos in range(len(tours[slot]) + 1):
                    prev_c = cells[pos]
                    nxt_c = cells[pos + 1] if pos + 1 < len(cells) else None
                    detour = table.cost(prev_c, sp_c) + (
                        table.cost(sp_c, nxt_c) - table.cost(prev_c, nxt_c)
                        if nxt_c is not None
                        else 0
                    )
                    if detour < best_detour:
                        best_detour = detour
                        best_cand = (slot, pos, sp)
        if best_cand is not None:
            slot, pos, sp = best_cand
            tours[slot].insert(pos, sp)
            covered_brands.add(b)

    # Hub Refuel
    hub_candidates = sorted(
        range(n),
        key=lambda s: sum(table.cost(spot_cells[s], spot_cells[o]) for o in range(n)),
    )
    car_start = ctx.start_of_car(0) if ctx.n_cars > 0 else 0
    best_hub = min(hub_candidates[:5], key=lambda h: table.cost(car_start, spot_cells[h]))

    meets = []
    if ctx.n_cars > 0:
        for slot in range(ctx.n_patrols):
            if best_hub in tours[slot]:
                idx = tours[slot].index(best_hub)
                meets.append(Meet(patrol=slot, stop_idx=idx, car=0))
            elif len(tours[slot]) >= 4:
                idx = len(tours[slot]) // 2
                meets.append(Meet(patrol=slot, stop_idx=idx, car=0))

    sol = trim_excess_stock(ctx, DaySolution(tours=tours, meets=meets, waits={}))
    return greedy_fill(ctx, sol)

print("=== 10-DAY SIMULATION: SMART OUTLIER PENALTY + ALNS ===")
total_servings = 0
total_daily = 0
for day in range(10):
    ctx = make_context(cfg, day, agents, {}, [s.stocks for s in cfg.spots], set())
    start_sol = build_smart_solution(ctx)
    res = improve(ctx, start=start_sol, max_iterations=500, seed=0)
    dec = res.decoded
    r = dec.result
    total_servings += r.servings
    total_daily += len(r.brands)
    print(f"Day {day:02d} (steps={cfg.day_steps[day]:3d}): brands={len(r.brands):2d}/{len(cfg.brands)}, servings={r.servings:2d}, ok={r.ok}, end_pos={r.end_pos}")
    agents = [AgentState(roles[i], r.end_pos[i], r.end_fuel[i]) for i in range(cfg.n_agents)]

print("=" * 60)
print(f"TOTAL: L=20 | D={total_daily}/200 | Q={total_servings}")
print("Team 77 Winning:  L=20 | D=200 | Q=737")
