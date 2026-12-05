"""Bounded beam search for stock-rich maps: maximize distinct spot visits.

This is not used on stock-scarce maps where independent patrol routes compete
for portions. Whole-team decoding remains authoritative for fuel/meet timing.
"""

import time

from .. import rules
from ..planner.solution import Meet
from .decoder import decode
from .objective import day_rank, end_value, firewall_accepts, is_safe_q_upgrade, lexicographic_gain


def abundant(ctx):
    # Count-oriented independent patrol beams are a poor fit when most brands
    # are unique remote obligations. Keep the original solver on that family.
    repeated = sum(len(spots) > 1 for spots in ctx.config.spots_by_brand.values())
    return (ctx.n_patrols > 0 and bool(ctx.stocks)
            and all(s >= ctx.n_patrols for s in ctx.stocks)
            and repeated * 2 >= len(ctx.config.brands))


def beam_tours(ctx, slot, deadline=None, width=64, end_spot=None, allowed_spots=None,
               max_fuel_override=None, spot_weights=None, must_brands=None):
    """Open directed orienteering with a bitmask and bounded frontier per depth.

    Paths are proposed using step-shortest legs and REAL starting fuel by default.
    When ``max_fuel_override`` is given, longer refuel-assisted tours up to that
    fuel bound are explored so the caller can pair them with tanker meets.
    When ``must_brands`` is given, Pareto dominance and terminal selection
    preserve states covering those slot-unique brands to avoid L/D losses.
    """
    if width < 1:
        return []
    start, initial_fuel = ctx.start_of_patrol(slot), ctx.fuel_of_patrol(slot)
    fuel_cap = initial_fuel if max_fuel_override is None else max(initial_fuel, max_fuel_override)
    cells = ctx.spot_cells
    n = len(cells)
    w_of = spot_weights if spot_weights is not None else [1.0] * n
    must_idx = {b: i for i, b in enumerate(sorted(must_brands))} if must_brands else {}
    spot_must = [
        (1 << must_idx[ctx.config.spots[i].brand])
        if ctx.config.spots[i].brand in must_idx else 0
        for i in range(n)
    ]
    all_must = (1 << len(must_idx)) - 1
    # Stop at most once per spot; zero-time starting-spot credit is consistent
    # with leaving a plain spot taking two steps (free collection at step 1).
    initial = ctx.config.spot_index_at.get(start)
    if initial is None or (allowed_spots is not None and initial not in allowed_spots):
        front = [(0, -1, 0.0, 0.0, (), 0.0, 0)]
    else:
        front = [(1 << initial, initial, 0.0, 0.0, (initial,), float(w_of[initial]), spot_must[initial])]
    distance = [[ctx.dist_step.steps_fuel(a, b) for b in cells] for a in cells]
    starts = [ctx.dist_step.steps_fuel(start, b) for b in cells]
    terminal = []
    for _ in range(n):
        if deadline is not None and time.monotonic() >= deadline:
            break
        expanded = {}
        for state_index, (mask, last, steps, fuel, tour, gain, mb) in enumerate(front):
            if (state_index % 32 == 0 and deadline is not None
                    and time.monotonic() >= deadline):
                break
            options = starts if last < 0 else distance[last]
            for nxt, (ds, df) in enumerate(options):
                if nxt == end_spot or (allowed_spots is not None and nxt not in allowed_spots):
                    continue  # reserve parking or skip unstocked spots
                if spot_weights is not None and w_of[nxt] <= 0.0:
                    continue
                if mask & (1 << nxt) or steps+ds > ctx.steps or fuel+df > fuel_cap:
                    continue
                if end_spot is not None:
                    back_steps, back_fuel = distance[nxt][end_spot]
                    if steps+ds+back_steps > ctx.steps or fuel+df+back_fuel > fuel_cap:
                        continue
                ngain = gain + float(w_of[nxt])
                nmb = mb | spot_must[nxt]
                candidate = (mask | (1 << nxt), nxt, steps+ds, fuel+df, tour+(nxt,), ngain, nmb)
                key = (candidate[0], nxt)
                labels = expanded.setdefault(key, [])
                if any(t <= candidate[2] and f <= candidate[3] and (nmb & ~lm) == 0
                       for t, f, lm, _ in labels):
                    continue
                labels[:] = [(t, f, lm, s) for t, f, lm, s in labels
                             if not (candidate[2] <= t and candidate[3] <= f and (lm & ~nmb) == 0)]
                labels.append((candidate[2], candidate[3], nmb, candidate))
        if not expanded:
            break
        ranked = [s for labels in expanded.values() for _, _, _, s in labels]
        if all_must:
            ranked.sort(key=lambda s: (-s[6].bit_count(), s[2], -s[5], s[3], s[4]))
        elif spot_weights is not None:
            ranked.sort(key=lambda s: (s[2], -s[5], s[3], s[4]))
        else:
            ranked.sort(key=lambda s: (s[2], s[3], s[4]))
        # Retain a few alternatives for every depth. Different end spots and
        # brand coverage can beat the minimum-step route in the real simulator.
        if end_spot is None:
            by_end = {}
            for state in ranked:
                by_end.setdefault((state[1], state[6] == all_must if all_must else 0), state)
            terminal.extend(by_end.values())
        else:
            for mask, last, steps, fuel, tour, gain, mb in ranked[:min(16, width)]:
                back_steps, back_fuel = distance[last][end_spot]
                # The return may be a repeated starting spot: it preserves
                # parking, but does not count as another collectible serving.
                terminal.append((mask | (1 << end_spot), end_spot,
                                 steps+back_steps, fuel+back_fuel, tour+(end_spot,), gain, mb))
        if (all_must or spot_weights is not None) and len(ranked) > width:
            main_w = max(1, (width * 3) // 5) if all_must else max(1, (width * 4) // 5)
            front = ranked[:main_w]
            chosen = {id(s) for s in front}
            extra = sorted(
                ranked[main_w:],
                key=(lambda s: (s[2], -s[6].bit_count(), -s[5], s[3], s[4]))
                if all_must
                else (lambda s: (-s[5] / max(1.0, s[2]), s[2], s[3], s[4])),
            )
            for s in extra:
                if len(front) >= width:
                    break
                if id(s) not in chosen:
                    chosen.add(id(s))
                    front.append(s)
        else:
            front = ranked[:width]
    if all_must:
        terminal.sort(key=lambda s: (s[6] != all_must, -s[6].bit_count(), -s[5], -s[0].bit_count(), s[2], s[3], s[4]))
    elif spot_weights is not None:
        terminal.sort(key=lambda s: (-s[5], -s[0].bit_count(), s[2], s[3], s[4]))
    else:
        terminal.sort(key=lambda s: (-s[0].bit_count(), s[2], s[3], s[4]))
    by_end = {}
    for state in terminal:
        by_end.setdefault(state[1], state)
    selected = list(by_end.values()) + terminal[:24]
    if all_must:
        selected.sort(key=lambda s: (s[6] != all_must, -s[6].bit_count(), -s[5], -s[0].bit_count(), s[2], s[3], s[4]))
    elif spot_weights is not None:
        selected.sort(key=lambda s: (-s[5], -s[0].bit_count(), s[2], s[3], s[4]))
    else:
        selected.sort(key=lambda s: (-s[0].bit_count(), s[2], s[3], s[4]))
    return [list(tour) for tour in dict.fromkeys(s[4] for s in selected)]


def replace_tour(solution, slot, tour):
    trial = solution.copy()
    old = trial.tours[slot]
    trial.tours[slot] = list(tour)
    mapped = []
    for m in trial.meets:
        if m.patrol != slot or m.stop_idx < 0:
            mapped.append(m)
        elif m.stop_idx < len(old) and old[m.stop_idx] in tour:
            mapped.append(Meet(slot, tour.index(old[m.stop_idx]), m.car))
    trial.meets = mapped
    waits = {}
    for (p, i), value in trial.waits.items():
        if p != slot or i < 0:
            waits[(p, i)] = value
        elif i < len(old) and old[i] in tour:
            waits[(p, tour.index(old[i]))] = value
    trial.waits = waits
    return trial


def _run_beam_pass(ctx, solution, decoded, deadline=None, width=None, allowed_spots=None,
                   max_passes=1):
    from .construct import add_fuel_meets

    if width is None:
        width = 1024 if deadline is None or deadline - time.monotonic() >= 6 else 512
    best_sol, best = solution, decoded
    floor = end_value(ctx, decoded.result)
    cfg_fuel = ctx.config.fuel_limits
    reserve = min(45, max(14, int(0.35 * cfg_fuel)))

    def _is_fuel_safe(cand_dec):
        if not cand_dec.result.ok:
            return False
        return all(
            cand_dec.result.end_fuel[i] >= min(best.result.end_fuel[i], reserve)
            for i in ctx.patrols
        )

    def _try_accept(tour, slot, allow_refuel):
        nonlocal best_sol, best
        trial = replace_tour(best_sol, slot, tour)
        candidate = decode(ctx, trial)
        if ((not candidate.result.ok or candidate.truncated > 0)
                and any(m.patrol == slot for m in trial.meets)):
            stripped = trial.copy()
            stripped.meets = [m for m in stripped.meets if m.patrol != slot]
            stripped.waits = {k: v for k, v in stripped.waits.items() if k[0] != slot}
            s_dec = decode(ctx, stripped)
            if s_dec.result.ok and (
                not candidate.result.ok or day_rank(ctx, s_dec) > day_rank(ctx, candidate)
            ):
                trial, candidate = stripped, s_dec
        fuel_safe = _is_fuel_safe(candidate)
        if allow_refuel and (
            not candidate.result.ok
            or candidate.truncated > 0
            or not fuel_safe
            or candidate.result.servings <= best.result.servings
        ):
            clean = trial.copy()
            clean.meets = [m for m in clean.meets if m.patrol != slot]
            clean.waits = {k: v for k, v in clean.waits.items() if k[0] != slot}
            rescued = add_fuel_meets(ctx, clean, max_rounds=2)
            res_dec = decode(ctx, rescued)
            if res_dec.result.ok and (
                not candidate.result.ok
                or day_rank(ctx, res_dec) > day_rank(ctx, candidate)
            ):
                trial, candidate = rescued, res_dec
                fuel_safe = _is_fuel_safe(candidate)
        if not candidate.result.ok:
            return
        gain_q = candidate.result.servings - best.result.servings
        tol = max(0.55 * ctx.weights.B, max(0, gain_q) * ctx.weights.serving * 1.5)
        min_term = floor - tol
        if (day_rank(ctx, candidate) > day_rank(ctx, best)
                and firewall_accepts(ctx, best, candidate, min_terminal=min_term if (ctx.days_left > 0 and fuel_safe) else None)
                and (ctx.days_left <= 0 or (fuel_safe and is_safe_q_upgrade(ctx, best, candidate) and end_value(ctx, candidate.result) >= min_term))):
            best_sol, best = trial, candidate

    multi_fuel_cap = min(
        ctx.steps * rules.FUEL_ROAD,
        cfg_fuel * max(2, 1 + ctx.steps // max(1, cfg_fuel)),
    )

    for pass_idx in range(max(1, max_passes)):
        before_q = best.result.servings
        passes_left = max(1, max_passes - pass_idx)
        for slot in range(ctx.n_patrols):
            now = time.monotonic()
            if deadline is not None and now >= deadline:
                break
            slot_dl = None
            if deadline is not None:
                remaining = max(0.0, deadline - now)
                slot_dl = now + remaining / max(1, (ctx.n_patrols - slot) * passes_left)
            other_used = {}
            other_brands = set()
            agent = ctx.patrol_agent(slot)
            for _, a, si in best.result.collections:
                if a != agent:
                    other_used[si] = other_used.get(si, 0) + 1
                    other_brands.add(ctx.config.spots[si].brand)
            must_brands = best.result.brands - other_brands
            if not must_brands or len(must_brands) > 6:
                must_brands = None
            spot_weights = [
                (1.2 if other_used.get(si, 0) == 0 else 1.0)
                if ctx.stocks[si] > other_used.get(si, 0) else 0.0
                for si in range(len(ctx.spot_cells))
            ]
            needs_refuel = (
                ctx.n_cars > 0
                and (ctx.fuel_of_patrol(slot) < int(0.85 * cfg_fuel)
                     or ctx.steps > int(0.85 * cfg_fuel))
            )
            beam_deadline = None
            if slot_dl is not None:
                beam_rem = max(0.0, slot_dl - time.monotonic())
                beam_deadline = time.monotonic() + beam_rem * (0.35 if needs_refuel else 0.55)
            tours = beam_tours(ctx, slot, deadline=beam_deadline, width=width,
                               allowed_spots=allowed_spots, spot_weights=spot_weights,
                               must_brands=must_brands)
            seen_tours = set()
            for tour in tours:
                if slot_dl is not None and time.monotonic() >= slot_dl:
                    break
                seen_tours.add(tuple(tour))
                _try_accept(tour, slot, allow_refuel=False)

            if needs_refuel and (slot_dl is None or time.monotonic() < slot_dl):
                refuel_dl = None
                if slot_dl is not None:
                    rem = max(0.0, slot_dl - time.monotonic())
                    refuel_dl = time.monotonic() + min(rem * 0.50, 1.2)
                refuel_tours = beam_tours(
                    ctx, slot, deadline=refuel_dl, width=min(width, 320),
                    allowed_spots=allowed_spots, max_fuel_override=multi_fuel_cap,
                    spot_weights=spot_weights, must_brands=must_brands,
                )
                cur_len = len(best_sol.tours[slot])
                promising = [
                    t for t in refuel_tours
                    if tuple(t) not in seen_tours and (sum(spot_weights[s] for s in t) > 0 or len(t) >= cur_len)
                ]
                def _must_miss(t):
                    if not must_brands:
                        return 0
                    tb = {ctx.config.spots[s].brand for s in t}
                    return len(must_brands - tb)
                promising.sort(key=lambda t: (_must_miss(t), -sum(spot_weights[s] for s in t), -len(t), t))
                for tour in promising[:10]:
                    if slot_dl is not None and time.monotonic() >= slot_dl:
                        break
                    _try_accept(tour, slot, allow_refuel=True)
        if best.result.servings <= before_q:
            break
    return best_sol, best


def improve_dense(ctx, solution, decoded, deadline=None, width=None):
    if not abundant(ctx):
        return solution, decoded
    rem = 10.0 if deadline is None else max(0.0, deadline - time.monotonic())
    max_passes = 2 if rem >= 2.5 else 1
    return _run_beam_pass(ctx, solution, decoded, deadline=deadline, width=width, max_passes=max_passes)


def improve_beam_mixed(ctx, solution, decoded, deadline=None, width=None):
    """Beam Q-maximization for non-abundant maps, strictly preserving L/D."""
    if ctx.n_patrols <= 0 or not ctx.stocks:
        return solution, decoded
    if deadline is not None and time.monotonic() >= deadline:
        return solution, decoded
    allowed = {si for si, stock in enumerate(ctx.stocks) if stock > 0}
    if not allowed:
        return solution, decoded
    rem = 10.0 if deadline is None else max(0.0, deadline - time.monotonic())
    if width is None:
        width = 640 if rem >= 6.0 else (384 if rem >= 2.5 else 256)
    max_passes = 2 if rem >= 2.5 else 1
    return _run_beam_pass(ctx, solution, decoded, deadline=deadline, width=width,
                          allowed_spots=allowed, max_passes=max_passes)
