"""Time-limited upper bound on Q for a recorded morning, ignoring fuel."""

import math
import time
from itertools import combinations


def _patrol_bound(ctx, start, seconds):
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import csr_matrix

    table = ctx.dist_step
    shops = {cell for cell, stock in zip(ctx.spot_cells, ctx.stocks)
             if stock and table.cost(start, cell) <= ctx.steps}
    initial = int(start in shops)
    shops.discard(start)
    if not shops:
        return initial
    cells = [start, *sorted(shops)]
    sink = len(cells)
    edges = list(combinations(range(sink + 1), 2))
    variables = len(edges) + len(shops)
    rows = np.zeros((sink + 2, variables))
    w = ctx.step_cost_of
    for k, (a, b) in enumerate(edges):
        rows[a, k] = rows[b, k] = 1
        # On the undirected map the step cost of a move is that of its
        # source cell. Symmetrization telescopes along a path. The free
        # sink restores the directed cost from start to the last shop.
        if b == sink:
            length = (w[start] - w[cells[a]]) / 2
        else:
            length = table.cost(cells[a], cells[b]) + (w[cells[b]] - w[cells[a]]) / 2
        rows[-1, k] = length
    for i in range(len(shops)):
        rows[i + 1, len(edges) + i] = -2
    lo = np.zeros(sink + 2)
    lo[0] = lo[sink] = 1
    hi = lo.copy()
    lo[-1], hi[-1] = -np.inf, ctx.steps
    constraints = [LinearConstraint(csr_matrix(rows), lo, hi)]
    objective = np.array([0] * len(edges) + [-1] * len(shops))
    upper = len(shops)
    stop = time.monotonic() + seconds
    while (left := stop - time.monotonic()) > 0.01:
        result = milp(objective, integrality=np.ones(variables), bounds=Bounds(0, 1),
                      constraints=constraints, options={"time_limit": left})
        dual = getattr(result, "mip_dual_bound", None)
        if dual is not None and math.isfinite(dual):
            upper = min(upper, math.floor(-dual + 1e-5))
        if result.x is None:
            break
        neighbors = [set() for _ in range(sink + 1)]
        for (a, b), value in zip(edges, result.x):
            if value > .5:
                neighbors[a].add(b)
                neighbors[b].add(a)
        unseen = {v for v, ns in enumerate(neighbors) if ns}
        found_cycle = False
        while unseen:
            component = {unseen.pop()}
            queue = list(component)
            while queue:
                add = neighbors[queue.pop()] & unseen
                component.update(add)
                unseen.difference_update(add)
                queue.extend(add)
            if 0 in component or sink in component:
                continue
            # Every connected route uses at most |S|-1 internal edges.
            cut = [int(a in component and b in component) for a, b in edges] + [0] * len(shops)
            constraints.append(LinearConstraint(csr_matrix([cut]), -np.inf, len(component) - 1))
            found_cycle = True
        if not found_cycle:
            break
    return upper + initial


def serving_bound(ctx, relaxed, seconds):
    limits = {}
    for aid in ctx.patrols:
        start = ctx.agents[aid].pos
        if start not in limits:
            limits[start] = _patrol_bound(ctx, start, seconds)
    return min(relaxed, sum(limits[ctx.agents[i].pos] for i in ctx.patrols))
