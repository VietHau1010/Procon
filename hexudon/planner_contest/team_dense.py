"""Joint multi-patrol orienteering & outlier-drop open-TSP search for max Q.

Combines three complementary techniques in a single bounded pass:
1. Precomputed directed step/fuel matrices and edge pass-through bitmasks so
   incidental spot collections along transit legs are accounted for in O(1).
2. Coverage-bucketed beam search with rare/missing-brand diversity quotas.
3. Outlier-dropping open-TSP (multi-start NN + O(1)-delta 2-opt + Or-opt) with
   missed-spot re-insertion on medium/long days.
4. Stock-aware Team Brand-Partition DP across patrols, followed by real-simulator
   validation (including tanker refuel rescue and dense-hub-safe Q checks).
"""

import random
import time
from typing import Dict, List, Optional, Sequence, Set, Tuple

from ..planner.solution import DayContext, DaySolution
from .bounds import reachable_brand_targets
from .construct import add_fuel_meets
from .decoder import Decoded, decode
from .objective import (
    end_value,
    is_ld_preserving,
    is_safe_q_upgrade,
    lexicographic_gain,
)

_INF_INT = 10**9
_INF = float("inf")


def _expired(deadline: Optional[float], margin: float = 0.0) -> bool:
    return deadline is not None and time.monotonic() + margin >= deadline


def is_safe_team_q_upgrade(ctx: DayContext, before: Decoded, after: Decoded) -> bool:
    """Allow safe Q upgrades including non-colliding dense-hub parking.

    Delegates to objective.is_safe_q_upgrade first. If rejected solely because
    of the overnight anti-stacking tie-breaker on spots whose stock >= agents
    parked there (so tomorrow morning has zero contention) AND all patrols end
    with healthy fuel and non-degraded road congestion, permit the Q upgrade.
    """
    if is_safe_q_upgrade(ctx, before, after):
        return True
    if ctx.days_left <= 0:
        return True
    if not before.result.ok or not after.result.ok or not ctx.patrols:
        return False

    b_res, a_res = before.result, after.result
    # Protect against fuel stranding (mirrors objective.is_safe_q_upgrade intent).
    low_floor = min(140, max(12, int(ctx.config.fuel_limits * 0.28)))
    for aid in ctx.patrols:
        bf, af = b_res.end_fuel[aid], a_res.end_fuel[aid]
        if af < low_floor and af < bf - 35:
            return False
    # Protect road congestion cost.
    park_w = float(getattr(ctx.weights, "road_park", 0.0) or 0.0)
    if park_w > 0.0:
        b_stay = sum(int(v) * int(v) for v in b_res.stay.values())
        a_stay = sum(int(v) * int(v) for v in a_res.stay.values())
        if (a_stay - b_stay) * park_w > 0.35 * float(ctx.weights.B):
            return False

    # Check if overnight stacking would create tomorrow-morning stock contention.
    spot_at = ctx.config.spot_index_at
    counts: Dict[int, int] = {}
    for aid in ctx.patrols:
        pos = a_res.end_pos[aid]
        counts[pos] = counts.get(pos, 0) + 1
    for pos, cnt in counts.items():
        if cnt > 1:
            si = spot_at.get(pos)
            if si is None or ctx.stocks[si] < cnt:
                return False
    # Compare total fuel sum scaled by patrol count: permit multi-patrol fuel
    # usage when compensated by higher Q while rejecting uncompensated collapses.
    b_fsum = sum(b_res.end_fuel[aid] for aid in ctx.patrols)
    a_fsum = sum(a_res.end_fuel[aid] for aid in ctx.patrols)
    q_gain = max(0, a_res.servings - b_res.servings)
    max_drop = max(120, int(ctx.config.fuel_limits * 0.35 * max(1, ctx.n_patrols))) + q_gain * 16
    if b_fsum - a_fsum > max_drop:
        return False
    return True


def _build_edge_data(ctx: DayContext):
    cells = ctx.spot_cells
    n = len(cells)
    spot_at = ctx.config.spot_index_at
    dstep = ctx.dist_step
    dmat = [[0] * n for _ in range(n)]
    fmat = [[0] * n for _ in range(n)]
    epass = [[0] * n for _ in range(n)]
    active_mask = 0
    for i in range(n):
        if ctx.stocks[i] > 0:
            active_mask |= (1 << i)
    for i, a in enumerate(cells):
        for j, b in enumerate(cells):
            if i == j:
                continue
            s, f = dstep.steps_fuel(a, b)
            dmat[i][j] = int(s) if s != _INF else _INF_INT
            fmat[i][j] = int(f) if f != _INF else _INF_INT
            m = 1 << j
            if s != _INF:
                for c in dstep.path(a, b):
                    si = spot_at.get(c)
                    if si is not None:
                        m |= (1 << si)
            epass[i][j] = m & active_mask
    return dmat, fmat, epass, active_mask


def _patrol_sd_sf(ctx: DayContext, start: int, active_mask: int):
    cells = ctx.spot_cells
    spot_at = ctx.config.spot_index_at
    dstep = ctx.dist_step
    sd = [int(dstep.cost(start, c)) if dstep.cost(start, c) != _INF else _INF_INT for c in cells]
    sf = [
        int(dstep.steps_fuel(start, c)[1]) if dstep.cost(start, c) != _INF else _INF_INT
        for c in cells
    ]
    spass = []
    for j, b in enumerate(cells):
        m = 1 << j
        if sd[j] < _INF_INT:
            for c in dstep.path(start, b):
                si = spot_at.get(c)
                if si is not None:
                    m |= (1 << si)
        spass.append(m & active_mask)
    return sd, sf, spass, spot_at.get(start)


def _eval_tour_mask(tour, dmat, fmat, epass, sd, sf, spass, init_sp, active_mask, max_steps, max_fuel):
    mask = ((1 << init_sp) & active_mask) if init_sp is not None else 0
    s_acc = 0
    f_acc = 0
    out: List[int] = []
    for x in tour:
        ds = sd[x] if not out else dmat[out[-1]][x]
        df = sf[x] if not out else fmat[out[-1]][x]
        if s_acc + ds > max_steps or f_acc + df > max_fuel:
            break
        pm = (spass[x] if not out else epass[out[-1]][x]) | (1 << x)
        s_acc += ds
        f_acc += df
        mask |= pm & active_mask
        out.append(x)
    return mask, s_acc, f_acc, tuple(out)


def _optimize_open_tour(
    dmat, sd, subset: Sequence[int], restarts: int = 8, rng_seed: int = 7, deadline: Optional[float] = None
) -> Tuple[List[int], int]:
    """Multi-start Nearest Neighbor + O(1)-delta directed 2-opt + Or-opt(1..3)."""
    def cost_of(t: Sequence[int]) -> int:
        if not t:
            return 0
        c = sd[t[0]]
        for k in range(len(t) - 1):
            c += dmat[t[k]][t[k + 1]]
        return c

    def ls(t: Sequence[int]) -> Tuple[List[int], int]:
        t = list(t)
        m = len(t)
        improved = True
        while improved and not _expired(deadline):
            improved = False
            fwd = [0] * m
            rev = [0] * m
            for k in range(m - 1):
                fwd[k + 1] = fwd[k] + dmat[t[k]][t[k + 1]]
                rev[k + 1] = rev[k] + dmat[t[k + 1]][t[k]]
            for i in range(m):
                a_prev = sd[t[0]] if i == 0 else dmat[t[i - 1]][t[i]]
                ti_prev = t[i - 1] if i > 0 else -1
                for j in range(i + 1, m):
                    b_next = 0 if j == m - 1 else dmat[t[j]][t[j + 1]]
                    old_sub = a_prev + (fwd[j] - fwd[i]) + b_next
                    new_a = sd[t[j]] if i == 0 else dmat[ti_prev][t[j]]
                    new_b = 0 if j == m - 1 else dmat[t[i]][t[j + 1]]
                    if new_a + (rev[j] - rev[i]) + new_b < old_sub:
                        t[i : j + 1] = t[i : j + 1][::-1]
                        improved = True
                        break
                if improved:
                    break
            if improved or _expired(deadline):
                continue
            for blk in (1, 2, 3):
                if m <= blk:
                    break
                for i in range(m - blk + 1):
                    seg0, seg1 = t[i], t[i + blk - 1]
                    rem_before = sd[t[0]] if i == 0 else dmat[t[i - 1]][seg0]
                    rem_after = 0 if i + blk == m else dmat[seg1][t[i + blk]]
                    rem_join = (
                        sd[t[i + blk]]
                        if i == 0 and i + blk < m
                        else (0 if i + blk == m else dmat[t[i - 1]][t[i + blk]])
                    )
                    save = rem_before + rem_after - rem_join
                    best_d, best_p = 0, -1
                    for pos in range(m + 1):
                        if i <= pos <= i + blk:
                            continue
                        if pos == 0:
                            add = sd[seg0] + dmat[seg1][t[0]] - sd[t[0]]
                        elif pos == m:
                            add = dmat[t[-1]][seg0]
                        else:
                            add = dmat[t[pos - 1]][seg0] + dmat[seg1][t[pos]] - dmat[t[pos - 1]][t[pos]]
                        if add - save < best_d:
                            best_d = add - save
                            best_p = pos
                    if best_p >= 0:
                        seg = t[i : i + blk]
                        rem = t[:i] + t[i + blk :]
                        npos = best_p if best_p < i else best_p - blk
                        t = rem[:npos] + seg + rem[npos:]
                        improved = True
                        break
                if improved:
                    break
        return t, cost_of(t)

    pool = list(subset)
    if not pool:
        return [], 0
    rng = random.Random(rng_seed)
    best_t: List[int] = list(pool)
    best_c = cost_of(best_t)
    for r in range(max(1, restarts)):
        if r > 0 and _expired(deadline):
            break
        unvis = list(pool)
        t = []
        cur = None
        while unvis:
            unvis.sort(key=lambda x: sd[x] if cur is None else dmat[cur][x])
            pick = (
                unvis[0]
                if r == 0 or len(unvis) == 1
                else unvis[min(len(unvis) - 1, rng.choices([0, 1, 2], weights=[6, 3, 1])[0])]
            )
            t.append(pick)
            unvis.remove(pick)
            cur = pick
        t, c = ls(t)
        if c < best_c:
            best_t, best_c = t, c
    return best_t, best_c


def _drop_outlier_tsp_tours(
    ctx: DayContext,
    edge_data,
    init_sp: Optional[int],
    sd: Sequence[int],
    sf: Sequence[int],
    spass: Sequence[int],
    fuel_cap: float,
    deadline: Optional[float] = None,
):
    dmat, fmat, epass, active_mask = edge_data
    n = len(ctx.spot_cells)
    active = [i for i in range(n) if ctx.stocks[i] > 0 and sd[i] < _INF_INT]
    if not active or _expired(deadline):
        return []

    def saving(t: Sequence[int], i: int) -> int:
        m = len(t)
        if m == 1:
            return sd[t[0]]
        if i == 0:
            return sd[t[0]] + dmat[t[0]][t[1]] - sd[t[1]]
        if i == m - 1:
            return dmat[t[m - 2]][t[m - 1]]
        return dmat[t[i - 1]][t[i]] + dmat[t[i]][t[i + 1]] - dmat[t[i - 1]][t[i + 1]]

    restarts0 = 8 if len(active) <= 36 else 4
    t0, c0 = _optimize_open_tour(dmat, sd, active, restarts=restarts0, deadline=deadline)
    results = []
    rec0 = _eval_tour_mask(t0, dmat, fmat, epass, sd, sf, spass, init_sp, active_mask, ctx.steps, fuel_cap)
    if rec0[3]:
        results.append(rec0)
    if len(rec0[3]) < len(t0) and len(active) <= 45 and not _expired(deadline):
        avg_step = max(2.0, c0 / max(1, len(t0)))
        est_drops = max(1, int((c0 - ctx.steps) / avg_step) + 1)
        if est_drops <= 9:
            beam_w = 3 if est_drops <= 4 else (2 if est_drops <= 6 else 1)
            cand_k = 4 if est_drops <= 4 else (3 if est_drops <= 6 else 2)
            rst = 4 if est_drops <= 4 else 2
            beam = [(c0, t0)]
            max_d = min(len(t0) - 2, est_drops + (3 if est_drops <= 4 else 2))
            for _ in range(max_d):
                if _expired(deadline):
                    break
                nxt_beam = []
                seen_sets = set()
                for _, cur_t in beam:
                    if _expired(deadline):
                        break
                    ranked = sorted(range(len(cur_t)), key=lambda idx: -saving(cur_t, idx))
                    for idx in list(dict.fromkeys(ranked[:cand_k] + [0, len(cur_t) - 1])):
                        if _expired(deadline):
                            break
                        sub = [x for k, x in enumerate(cur_t) if k != idx]
                        key = frozenset(sub)
                        if key in seen_sets:
                            continue
                        seen_sets.add(key)
                        nt, nc = _optimize_open_tour(dmat, sd, sub, restarts=rst, deadline=deadline)
                        nxt_beam.append((nc, nt))
                if not nxt_beam:
                    break
                nxt_beam.sort(key=lambda x: x[0])
                beam = nxt_beam[:beam_w]
                fitted = False
                for _, nt in beam:
                    rec = _eval_tour_mask(nt, dmat, fmat, epass, sd, sf, spass, init_sp, active_mask, ctx.steps, fuel_cap)
                    if rec[3]:
                        results.append(rec)
                    if len(rec[3]) == len(nt):
                        fitted = True
                if fitted:
                    for _, nt in beam:
                        if _expired(deadline):
                            break
                        rec = _eval_tour_mask(nt, dmat, fmat, epass, sd, sf, spass, init_sp, active_mask, ctx.steps, fuel_cap)
                        if len(rec[3]) == len(nt):
                            missing = [x for x in active if not (rec[0] & (1 << x))]
                            for mx in missing[:5]:
                                if _expired(deadline):
                                    break
                                nt2, nc2 = _optimize_open_tour(dmat, sd, list(nt) + [mx], restarts=2, deadline=deadline)
                                if nc2 <= ctx.steps:
                                    r2 = _eval_tour_mask(
                                        nt2, dmat, fmat, epass, sd, sf, spass, init_sp, active_mask, ctx.steps, fuel_cap
                                    )
                                    if r2[3]:
                                        results.append(r2)
                    break
    return results


def _tighten_and_expand(
    ctx: DayContext,
    edge_data,
    sd: Sequence[int],
    sf: Sequence[int],
    spass: Sequence[int],
    init_sp: Optional[int],
    fcap: float,
    tours: Sequence[Tuple[int, ...]],
    deadline: Optional[float] = None,
):
    dmat, fmat, epass, active_mask = edge_data
    n = len(ctx.spot_cells)
    active = [i for i in range(n) if ctx.stocks[i] > 0 and sd[i] < _INF_INT]
    out = []
    seen = set()
    for tr in tours:
        if _expired(deadline):
            break
        if not tr or tr in seen:
            continue
        seen.add(tr)
        opt_t, opt_c = _optimize_open_tour(dmat, sd, list(tr), restarts=2, rng_seed=3, deadline=deadline)
        rec = _eval_tour_mask(opt_t, dmat, fmat, epass, sd, sf, spass, init_sp, active_mask, ctx.steps, fcap)
        if not rec[3]:
            continue
        out.append(rec)
        rem_steps = ctx.steps - rec[1]
        if len(rec[3]) == len(opt_t) and rem_steps >= 2:
            m_cur = rec[0]
            last_c = opt_t[-1]
            cand_mx = sorted(
                (x for x in active if not (m_cur & (1 << x))),
                key=lambda x: min([sd[x]] + [dmat[y][x] for y in opt_t]),
            )[:6]
            for mx in cand_mx:
                if _expired(deadline):
                    break
                if opt_c + dmat[last_c][mx] <= ctx.steps + 6:
                    nt2, nc2 = _optimize_open_tour(
                        dmat, sd, list(opt_t) + [mx], restarts=1, rng_seed=5, deadline=deadline
                    )
                    if nc2 <= ctx.steps:
                        r2 = _eval_tour_mask(nt2, dmat, fmat, epass, sd, sf, spass, init_sp, active_mask, ctx.steps, fcap)
                        if len(r2[3]) > len(rec[3]):
                            out.append(r2)
    return out


def _bucket_beam(
    ctx: DayContext,
    edge_data,
    sd: Sequence[int],
    sf: Sequence[int],
    spass: Sequence[int],
    init_sp: Optional[int],
    fuel_cap: float,
    width: int = 256,
    spot_weights: Optional[Sequence[float]] = None,
    must_brands: Optional[Set[int]] = None,
    rare_bits: Optional[Sequence[int]] = None,
    deadline: Optional[float] = None,
):
    """Coverage-bucketed (k = popcount(mask)) beam with edge_pass and diversity retention."""
    if _expired(deadline):
        return []
    dmat, fmat, epass, _active_mask = edge_data
    n = len(ctx.spot_cells)
    w_of = spot_weights if spot_weights is not None else [1.0] * n
    must_idx = {b: i for i, b in enumerate(sorted(must_brands))} if must_brands else {}
    spot_must = [(1 << must_idx[ctx.spot_brand[i]]) if ctx.spot_brand[i] in must_idx else 0 for i in range(n)]
    all_must = (1 << len(must_idx)) - 1
    rb = rare_bits if rare_bits is not None else [0] * n
    active = [i for i in range(n) if ctx.stocks[i] > 0 and sd[i] < _INF_INT and w_of[i] > 0.0]
    must_spot_list = [i for i in active if spot_must[i]]

    def min_must_rem(last: int, mb: int) -> int:
        if not all_must or mb == all_must:
            return 0
        rem = all_must ^ mb
        best = _INF_INT
        opts = sd if last < 0 else dmat[last]
        for s in must_spot_list:
            if (rem & spot_must[s]) and opts[s] < best:
                best = opts[s]
        return 0 if best >= _INF_INT else best

    buckets: List[dict] = [{} for _ in range(n + 1)]
    if init_sp is None or ctx.stocks[init_sp] <= 0 or w_of[init_sp] <= 0.0:
        buckets[0][(0, -1)] = (0, 0, 0.0, 0, 0, ())
    else:
        im = 1 << init_sp
        buckets[1][(im, init_sp)] = (0, 0, float(w_of[init_sp]), spot_must[init_sp], rb[init_sp], (init_sp,))

    results = {}
    for k in range(n):
        if _expired(deadline):
            break
        layer = buckets[k]
        if not layer:
            continue
        items = [(v[0], v[1], v[2], v[3], v[4], key[0], key[1], v[5]) for key, v in layer.items()]
        if all_must:
            items.sort(key=lambda x: (-(x[3].bit_count()), x[0] + min_must_rem(x[6], x[3]), x[1], -x[2]))
        elif spot_weights is not None:
            items.sort(key=lambda x: (x[0] - x[2], x[0], x[1]))
        else:
            items.sort(key=lambda x: (x[0], x[1], -x[4].bit_count()))

        if k > 0:
            emit_k = 20 if rare_bits is not None else min(40, max(20, width // 6))
            for st in items[:emit_k]:
                if not all_must or st[3] == all_must:
                    tr = st[7]
                    prev = results.get(tr)
                    if prev is None or st[5].bit_count() > prev[0].bit_count():
                        results[tr] = (st[5], st[0], st[1], tr)
            if rare_bits is None:
                seen_end = set()
                for st in items:
                    if st[6] in seen_end:
                        continue
                    seen_end.add(st[6])
                    if not all_must or st[3] == all_must:
                        tr = st[7]
                        prev = results.get(tr)
                        if prev is None or st[5].bit_count() > prev[0].bit_count():
                            results[tr] = (st[5], st[0], st[1], tr)
                    if len(seen_end) >= 6:
                        break
            if rare_bits is not None:
                seen_r = set()
                for st in items:
                    rm = st[4]
                    if rm and rm not in seen_r:
                        seen_r.add(rm)
                        tr = st[7]
                        prev = results.get(tr)
                        if prev is None or st[5].bit_count() > prev[0].bit_count():
                            results[tr] = (st[5], st[0], st[1], tr)

        main_w = width if rare_bits is None else (width * 2) // 3
        front = items[:main_w]
        if rare_bits is not None and len(items) > main_w:
            seen_rf: Dict[int, int] = {}
            for st in items[main_w:]:
                rm = st[4]
                if rm and seen_rf.get(rm, 0) < 2:
                    front.append(st)
                    seen_rf[rm] = seen_rf.get(rm, 0) + 1
                    if len(front) >= width:
                        break

        for idx_s, (steps, fuel, gain, mb, rm, mask, last, tour) in enumerate(front):
            if idx_s % 32 == 0 and _expired(deadline):
                break
            opts_d = sd if last < 0 else dmat[last]
            opts_f = sf if last < 0 else fmat[last]
            pmasks = spass if last < 0 else epass[last]
            for nxt in active:
                if mask & (1 << nxt):
                    continue
                ns = steps + opts_d[nxt]
                if ns > ctx.steps:
                    continue
                nf = fuel + opts_f[nxt]
                if nf > fuel_cap:
                    continue
                if all_must and mb != all_must and ns + min_must_rem(nxt, mb | spot_must[nxt]) > ctx.steps:
                    continue
                pm = pmasks[nxt] | (1 << nxt)
                added = pm & ~mask
                nmask = mask | pm
                ng = gain
                nrm = rm
                b = added
                while b:
                    lsb = b & -b
                    si = lsb.bit_length() - 1
                    if ctx.stocks[si] > 0:
                        ng += float(w_of[si])
                        nrm |= rb[si]
                    b ^= lsb
                nk = nmask.bit_count()
                bkey = (nmask, nxt)
                cur = buckets[nk].get(bkey)
                if cur is None or (ns, nf) < (cur[0], cur[1]):
                    buckets[nk][bkey] = (ns, nf, ng, mb | spot_must[nxt], nrm, tour + (nxt,))
    if buckets[n]:
        for key, v in buckets[n].items():
            if not all_must or v[3] == all_must:
                results[v[5]] = (key[0], v[0], v[1], v[5])
    return list(results.values())


def improve_team_dense(
    ctx: DayContext,
    solution: DaySolution,
    decoded: Decoded,
    deadline: Optional[float] = None,
    width: int = 288,
    extra_out: Optional[List[Decoded]] = None,
    fast_proxy: bool = False,
) -> Tuple[DaySolution, Decoded]:
    """Improve team Q jointly across patrols preserving real L/D and fuel safety."""
    if (
        ctx.n_patrols <= 0
        or not ctx.spot_cells
        or ctx.steps <= 0
        or _expired(deadline)
    ):
        return solution, decoded
    if max((ctx.fuel_of_patrol(s) for s in range(ctx.n_patrols)), default=0) <= 0 and ctx.n_cars == 0:
        return solution, decoded

    n = len(ctx.spot_cells)
    edge_data = _build_edge_data(ctx)
    dmat, fmat, epass, active_mask = edge_data
    reach_new, reach_daily, _ = reachable_brand_targets(ctx)
    req_brands = sorted(reach_new | reach_daily)
    bidx = {b: i for i, b in enumerate(req_brands)}
    req_mask = (1 << len(req_brands)) - 1
    spot_bm = [1 << bidx[ctx.spot_brand[si]] if ctx.spot_brand[si] in bidx else 0 for si in range(n)]

    def full_bm(spot_mask: int) -> int:
        bm = 0
        b = spot_mask & active_mask
        while b:
            lsb = b & -b
            si = lsb.bit_length() - 1
            bm |= spot_bm[si]
            b ^= lsb
        return bm

    rare_init = sorted([b for b in req_brands if len(ctx.config.spots_by_brand.get(b, ())) <= 2])[:10]
    ridx = {b: i for i, b in enumerate(rare_init)}
    rbits = [1 << ridx[ctx.spot_brand[si]] if ctx.spot_brand[si] in ridx else 0 for si in range(n)]

    if fast_proxy:
        eff_w = max(16, width)
        tight_budget = False
    else:
        # Scale beam width cleanly by patrol count and remaining time so Q03/Q06 also explore deep.
        eff_w = min(width, 288 if ctx.n_patrols <= 3 else 224)
        tight_budget = False
        if deadline is not None:
            rem_total = deadline - time.monotonic()
            if rem_total < 0.45:
                eff_w = min(eff_w, 64 if ctx.n_patrols >= 4 else 96)
                tight_budget = True
            elif rem_total < 1.2:
                eff_w = min(eff_w, 64 if ctx.n_patrols >= 5 else (96 if ctx.n_patrols >= 4 else 160))
                tight_budget = ctx.n_patrols >= 4
            elif rem_total < 2.2 and ctx.n_patrols > 3:
                eff_w = min(eff_w, 160)

    slot_pools: List[Dict[Tuple[int, ...], tuple]] = [{} for _ in range(ctx.n_patrols)]
    slot_meta = []

    def add_pool(slot: int, recs) -> None:
        pool = slot_pools[slot]
        for m, s, f, tr in recs:
            if tr:
                prev = pool.get(tr)
                if prev is None or m.bit_count() > prev[0].bit_count():
                    pool[tr] = (m, s, f, tr)

    for slot in range(ctx.n_patrols):
        start = ctx.start_of_patrol(slot)
        init_f = ctx.fuel_of_patrol(slot)
        sd, sf, spass, init_sp = _patrol_sd_sf(ctx, start, active_mask)
        slot_meta.append((sd, sf, spass, init_sp))
        if solution.tours[slot]:
            inc_rec = _eval_tour_mask(
                solution.tours[slot], dmat, fmat, epass, sd, sf, spass, init_sp, active_mask, ctx.steps, _INF_INT
            )
            add_pool(slot, [inc_rec])
        if _expired(deadline):
            continue
        needs_extra = ctx.n_cars > 0 and (
            init_f < min(ctx.config.fuel_limits, int(ctx.steps * 1.25))
            or ctx.steps > ctx.config.fuel_limits
        )
        if needs_extra:
            extra_tanks = max(
                1,
                (int(ctx.steps * 1.25) - init_f + max(1, ctx.config.fuel_limits) - 1)
                // max(1, ctx.config.fuel_limits),
            )
            extra_cap = init_f + min(3, extra_tanks) * ctx.config.fuel_limits
            if fast_proxy or ctx.steps > ctx.config.fuel_limits and init_f < ctx.steps:
                caps = [extra_cap]
            else:
                caps = [extra_cap, init_f]
        else:
            caps = [init_f]

        for c_idx, fcap in enumerate(caps):
            if _expired(deadline):
                break
            is_sec_cap = c_idx > 0
            # Always include an unweighted full-width beam so pure max-Q tours are never crowded out by rare_bits.
            bb_raw = _bucket_beam(
                ctx, edge_data, sd, sf, spass, init_sp, fcap,
                width=eff_w if not is_sec_cap else min(eff_w, 128), rare_bits=None, deadline=deadline,
            )
            add_pool(slot, bb_raw)
            bb_rare = []
            if not fast_proxy and not is_sec_cap and not tight_budget and rbits and not _expired(deadline, 0.15):
                bb_rare = _bucket_beam(
                    ctx, edge_data, sd, sf, spass, init_sp, fcap,
                    width=min(eff_w, 160), rare_bits=rbits, deadline=deadline,
                )
                add_pool(slot, bb_rare)
            if not fast_proxy and not is_sec_cap and not tight_budget:
                comb = bb_raw + bb_rare
                top_tr = [x[3] for x in sorted(comb, key=lambda x: (-x[0].bit_count(), x[1]))[:4]]
                add_pool(slot, _tighten_and_expand(ctx, edge_data, sd, sf, spass, init_sp, fcap, top_tr, deadline=deadline))
                add_pool(slot, _drop_outlier_tsp_tours(ctx, edge_data, init_sp, sd, sf, spass, fcap, deadline=deadline))

    top_bm = 0
    for slot in range(ctx.n_patrols):
        if slot_pools[slot]:
            best_rec = max(slot_pools[slot].values(), key=lambda x: (x[0].bit_count(), -x[1]))
            top_bm |= full_bm(best_rec[0])
    missing = [b for b in req_brands if not ((1 << bidx[b]) & top_bm)]
    miss_mask_bits = 0
    for b in missing:
        miss_mask_bits |= (1 << bidx[b])

    if missing and not _expired(deadline, 0.08):
        midx = {b: i for i, b in enumerate(missing[:10])}
        mbits = [1 << midx[ctx.spot_brand[si]] if ctx.spot_brand[si] in midx else 0 for si in range(n)]
        w_miss = [6.0 if ctx.spot_brand[si] in missing else 1.0 for si in range(n)]
        sub_targets: List[Set[int]] = []
        if not fast_proxy:
            sub_targets = [{b} for b in missing[:6]]
            for i in range(min(4, len(missing))):
                for j in range(i + 1, min(4, len(missing))):
                    sub_targets.append({missing[i], missing[j]})
            if 2 <= len(missing) <= 4:
                sub_targets.append(set(missing))
        miss_w = min(48, eff_w) if fast_proxy else min(192, eff_w)
        must_w = min(96, eff_w)
        for slot in range(ctx.n_patrols):
            if _expired(deadline):
                break
            sd, sf, spass, init_sp = slot_meta[slot]
            fcap = ctx.fuel_of_patrol(slot)
            if ctx.n_cars > 0 and fcap < int(ctx.steps * 1.25):
                fcap = fcap + min(3, 1 + ctx.steps // max(1, ctx.config.fuel_limits)) * ctx.config.fuel_limits
            add_pool(
                slot,
                _bucket_beam(
                    ctx, edge_data, sd, sf, spass, init_sp, fcap,
                    width=miss_w, spot_weights=w_miss, rare_bits=mbits, deadline=deadline,
                ),
            )
            # Also try zero-sacrifice / minimal-loss single-spot insertion/swap around top tours.
            if not fast_proxy:
                top_tr = [x[3] for x in sorted(slot_pools[slot].values(), key=lambda r: (-r[0].bit_count(), r[1]))[:3]]
                for mb in missing[:6]:
                    m_spots = [si for si in range(n) if ctx.spot_brand[si] == mb and ctx.stocks[si] > 0 and sd[si] < _INF_INT]
                    for tr in top_tr:
                        for u in m_spots[:3]:
                            if u in tr:
                                continue
                            for pos in (len(tr), 0, len(tr) // 2):
                                nt = tr[:pos] + (u,) + tr[pos:]
                                r_ins = _eval_tour_mask(nt, dmat, fmat, epass, sd, sf, spass, init_sp, active_mask, ctx.steps, fcap)
                                if r_ins[3] and (r_ins[0] & (1 << u)):
                                    add_pool(slot, [r_ins])
            for mb_set in sub_targets:
                if _expired(deadline):
                    break
                recs_mb = _bucket_beam(
                    ctx, edge_data, sd, sf, spass, init_sp, fcap,
                    width=must_w, must_brands=mb_set, deadline=deadline,
                )
                add_pool(slot, recs_mb[:4])

    cand_cap = 48 if fast_proxy else 96
    state_cap = 160 if fast_proxy else 320
    tight_cap = 112 if fast_proxy else 224
    all_cands = []
    for slot in range(ctx.n_patrols):
        items = [(full_bm(m), (m & active_mask).bit_count(), -s, m & active_mask, tr) for m, s, _f, tr in slot_pools[slot].values()]
        items.sort(key=lambda x: (-x[1], -x[2], -x[0].bit_count()))
        kept = items[: (12 if fast_proxy else 14)]
        seen_tr = {it[4] for it in kept}
        best_by_miss = {}
        for it in items:
            mm = it[0] & miss_mask_bits
            if mm not in best_by_miss or it[1] > best_by_miss[mm][1]:
                best_by_miss[mm] = it
        for it in sorted(best_by_miss.values(), key=lambda x: (-((x[0] & miss_mask_bits).bit_count()), -x[1])):
            if it[4] not in seen_tr:
                kept.append(it)
                seen_tr.add(it[4])
        # Retain endpoint-diverse variants at top Q so multi-day lookahead sees better parking options.
        if not fast_proxy and extra_out is not None and ctx.days_left > 0 and kept:
            max_q = kept[0][1]
            seen_end = {it[4][-1] for it in kept}
            for it in items:
                if it[1] < max_q - 1:
                    break
                end_sp = it[4][-1]
                if end_sp not in seen_end and it[4] not in seen_tr:
                    kept.append(it)
                    seen_tr.add(it[4])
                    seen_end.add(end_sp)
                    if len(kept) >= 24:
                        break
        best_by_bm = {}
        for it in items:
            if it[0] not in best_by_bm or it[1] > best_by_bm[it[0]][1]:
                best_by_bm[it[0]] = it
        for it in sorted(best_by_bm.values(), key=lambda x: (-x[0].bit_count(), -x[1])):
            if it[4] not in seen_tr:
                kept.append(it)
                seen_tr.add(it[4])
            if len(kept) >= cand_cap:
                break
        if not kept:
            kept = [(0, 0, 0, 0, ())]
        all_cands.append(kept)

    def _run_dp(pools_list, step_limit: Optional[int] = None):
        tight_local = [si for si in range(n) if 0 < ctx.stocks[si] < ctx.n_patrols]
        if not tight_local:
            front_l: Dict[int, List[Tuple[int, tuple]]] = {0: [(0, ())]}
            for slot in range(ctx.n_patrols):
                nxt_f: Dict[int, List[Tuple[int, tuple]]] = {}
                cands_s = [it for it in pools_list[slot] if step_limit is None or -it[2] <= step_limit]
                if not cands_s:
                    cands_s = pools_list[slot][:4]
                for bm, cand_list in front_l.items():
                    for q, ts in cand_list:
                        for cbm, cq, _ns, _m, ct in cands_s:
                            nxt_f.setdefault(bm | cbm, []).append((q + cq, ts + (ct,)))
                pruned: Dict[int, List[Tuple[int, tuple]]] = {}
                lk = (2 if fast_proxy else 4) if slot == ctx.n_patrols - 1 else (2 if fast_proxy else 3)
                for bm, lst in nxt_f.items():
                    lst.sort(key=lambda x: -x[0])
                    uniq = []
                    seen_u = set()
                    for row in lst:
                        if row[1] not in seen_u:
                            uniq.append(row)
                            seen_u.add(row[1])
                        if len(uniq) >= lk:
                            break
                    pruned[bm] = uniq
                ordered_bms = sorted(
                    pruned,
                    key=lambda m: (-(m & miss_mask_bits).bit_count(), -m.bit_count(), -pruned[m][0][0]),
                )[:state_cap]
                front_l = {m: pruned[m] for m in ordered_bms}
            res_flat = [(bm, q, ts) for bm, lst in front_l.items() for q, ts in lst]
        else:
            front_s: Dict[tuple, List[Tuple[int, tuple]]] = {(0, (0,) * len(tight_local)): [(0, ())]}
            for slot in range(ctx.n_patrols):
                nxt_s: Dict[tuple, List[Tuple[int, tuple]]] = {}
                cands_s = [it for it in pools_list[slot] if step_limit is None or -it[2] <= step_limit]
                if not cands_s:
                    cands_s = pools_list[slot][:4]
                for (bm, cnts), cand_list in front_s.items():
                    for q, ts in cand_list:
                        for cbm, cq, _ns, cmask, ct in cands_s:
                            new_cnts = list(cnts)
                            lost = 0
                            for ti, si in enumerate(tight_local):
                                if cmask & (1 << si):
                                    if new_cnts[ti] < ctx.stocks[si]:
                                        new_cnts[ti] += 1
                                    else:
                                        lost += 1
                            k_st = (bm | cbm, tuple(new_cnts))
                            nxt_s.setdefault(k_st, []).append((q + cq - lost, ts + (ct,)))
                pruned_s: Dict[tuple, List[Tuple[int, tuple]]] = {}
                lk = (2 if fast_proxy else 4) if slot == ctx.n_patrols - 1 else (2 if fast_proxy else 3)
                for k_st, lst in nxt_s.items():
                    lst.sort(key=lambda x: -x[0])
                    uniq = []
                    seen_u = set()
                    for row in lst:
                        if row[1] not in seen_u:
                            uniq.append(row)
                            seen_u.add(row[1])
                        if len(uniq) >= lk:
                            break
                    pruned_s[k_st] = uniq
                ordered_k = sorted(
                    pruned_s,
                    key=lambda k: (-(k[0] & miss_mask_bits).bit_count(), -k[0].bit_count(), -pruned_s[k][0][0]),
                )[:tight_cap]
                front_s = {k: pruned_s[k] for k in ordered_k}
            res_flat = [(k_st[0], q, ts) for k_st, lst in front_s.items() for q, ts in lst]
        res_flat.sort(key=lambda x: (x[0] != req_mask, -x[0].bit_count(), -x[1]))
        return res_flat

    flat = _run_dp(all_cands)

    best_sol, best_dec = solution, decoded
    low_fuel_gate = min(160, max(15, int(ctx.config.fuel_limits * 0.30)))
    top_q_seen = None
    best_rank = (lexicographic_gain(ctx, decoded.result), end_value(ctx, decoded.result))
    multi_refuel = ctx.n_cars > 0 and ctx.steps > ctx.config.fuel_limits
    eval_limit = (6 if multi_refuel else 10) if fast_proxy else (28 if multi_refuel else 22)

    from .decoder import decode_with_tanker_schedules

    def _try_candidates(cand_rows) -> None:
        nonlocal best_sol, best_dec, top_q_seen, best_rank
        for _, q_est, win_tours in cand_rows:
            if _expired(deadline):
                break
            if (
                top_q_seen is not None
                and best_dec.truncated == 0
                and best_dec.dropped_meets == 0
                and q_est < top_q_seen - 1
            ):
                break
            sol = ctx.empty_solution()
            sol.tours = [list(t) for t in win_tours]
            for m in solution.meets:
                if m.patrol < len(win_tours) and list(win_tours[m.patrol]) == solution.tours[m.patrol]:
                    sol.meets.append(m)
            dec = decode(ctx, sol)
            if (
                dec.truncated > 0
                or (ctx.days_left > 0 and min((dec.result.end_fuel[a] for a in ctx.patrols), default=999) < low_fuel_gate)
            ) and ctx.n_cars > 0:
                if fast_proxy:
                    max_r = 2
                    orig_tos = getattr(ctx, "tanker_order_search", False)
                    ctx.tanker_order_search = False
                    try:
                        sol_m = add_fuel_meets(ctx, sol, max_rounds=max_r, deadline=deadline)
                    finally:
                        ctx.tanker_order_search = orig_tos
                else:
                    max_r = max(4, ctx.n_patrols * 2) if ctx.steps > ctx.config.fuel_limits else max(3, ctx.n_patrols + 1)
                    sol_m = add_fuel_meets(ctx, sol, max_rounds=max_r, deadline=deadline)
                dec_m = decode_with_tanker_schedules(ctx, sol_m)
                if (lexicographic_gain(ctx, dec_m.result), end_value(ctx, dec_m.result)) > (
                    lexicographic_gain(ctx, dec.result),
                    end_value(ctx, dec.result),
                ):
                    sol, dec = sol_m, dec_m
            elif ctx.n_cars == 1 and dec.truncated > 0 and sol.meets:
                dec = decode_with_tanker_schedules(ctx, sol)
            if not dec.result.ok:
                continue
            if not is_ld_preserving(ctx, decoded, dec):
                continue
            if top_q_seen is None or (dec.truncated == 0 and dec.dropped_meets == 0 and dec.result.servings > top_q_seen):
                top_q_seen = dec.result.servings
            if extra_out is not None and lexicographic_gain(ctx, dec.result) >= best_rank[0]:
                extra_out.append(dec)
            if dec.result.servings > decoded.result.servings and not is_safe_team_q_upgrade(ctx, decoded, dec):
                continue
            cand_rank = (lexicographic_gain(ctx, dec.result), end_value(ctx, dec.result))
            if cand_rank > best_rank:
                best_sol, best_dec = sol, dec
                best_rank = cand_rank

    _try_candidates(flat[:eval_limit])

    # On multi-refuel days where full-step tours still suffered truncation, try step-slack
    # tours reserving steps for tanker meeting waits.
    if (
        not fast_proxy
        and multi_refuel
        and best_dec.truncated > 0
        and not _expired(deadline, 0.15)
        and ctx.steps >= 30
    ):
        slack = max(6, int(ctx.steps * 0.08))
        flat_slack = _run_dp(all_cands, step_limit=ctx.steps - slack)
        if flat_slack:
            _try_candidates(flat_slack[:8])

    return best_sol, best_dec
