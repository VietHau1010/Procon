import time
import unittest
from unittest.mock import patch

from hexudon import rules
from hexudon.model import AgentState, MatchConfig, Spot
from hexudon.offline.mapgen import generate
from hexudon.planner.solution import Meet
from hexudon.planner_contest.construct import add_fuel_meets
from hexudon.planner_contest.decoder import decode, decode_with_tanker_schedules
from hexudon.planner_contest.engine import make_context, safe_solution
from hexudon.planner_contest.lookahead import choose_terminal_plan
from hexudon.planner_contest.roles import select_roles
from hexudon.planner_contest.team_dense import improve_team_dense


def _sparse_linear_config(width=10, height=4, fuel_limits=60, day_steps=(20, 20)):
    cells = [rules.ROAD] * (width * height)
    spots = [
        Spot(brand=0, pos=width + 1, stocks=2),
        Spot(brand=1, pos=width + 3, stocks=2),
        Spot(brand=2, pos=width + 5, stocks=2),
        Spot(brand=3, pos=width + 7, stocks=2),
    ]
    return MatchConfig(
        width=width,
        height=height,
        cells=cells,
        spots=spots,
        agent_starts=[width + 0, width + 8, width + 4],
        fuel_limits=fuel_limits,
        day_steps=list(day_steps),
        day_seconds=[10] * len(day_steps),
        players=2,
        busy_threshold=2,
        jammed_threshold=4,
    )


class ContestQUpgradesTest(unittest.TestCase):
    def test_improve_team_dense_preserves_unweighted_beam_alongside_rare_bits(self):
        # 2 patrols, 6 spots (2 rare brands + dense common brand cluster); ensure unweighted Q is retained.
        cfg = generate(seed=31, size=14, agents=3, days=2)
        cfg.day_steps = [18, 18]
        cfg.fuel_limits = 200
        cfg.__post_init__()
        agents = [AgentState(rules.REFUEL, cfg.agent_starts[0], 200)] + [
            AgentState(rules.PATROL, cfg.agent_starts[i], 200) for i in range(1, 3)
        ]
        ctx = make_context(cfg, 0, agents, {}, [s.stocks for s in cfg.spots], set())
        inc_sol, inc_dec = safe_solution(ctx, seed=0)
        best_sol, best_dec = improve_team_dense(
            ctx, inc_sol, inc_dec, deadline=time.monotonic() + 2.0, width=128
        )
        self.assertTrue(best_dec.result.ok)
        self.assertGreaterEqual(len(best_dec.result.brands), len(inc_dec.result.brands))
        self.assertGreaterEqual(best_dec.result.servings, inc_dec.result.servings)
        self.assertIsNotNone(best_sol)

    def test_decode_with_tanker_schedules_and_add_fuel_meets_handle_truncated_multi_meets(self):
        cfg = generate(seed=19, size=16, agents=4, days=2)
        cfg.day_steps = [56, 20]
        cfg.fuel_limits = 22
        cfg.__post_init__()
        agents = [AgentState(rules.REFUEL, cfg.agent_starts[0], 0)] + [
            AgentState(rules.PATROL, cfg.agent_starts[i], 22) for i in range(1, 4)
        ]
        ctx = make_context(cfg, 0, agents, {}, [s.stocks for s in cfg.spots], set(), tanker_order_search=True)
        sol, dec0 = safe_solution(ctx, seed=0)
        fixed = add_fuel_meets(ctx, sol, max_rounds=4, deadline=time.monotonic() + 2.0)
        # Ensure mid-tour waits were not artificially fixed from car start at t=0.
        for (slot, stop_idx), w in fixed.waits.items():
            if stop_idx >= 0:
                self.fail(f"Unexpected synthetic wait {(slot, stop_idx)}={w}")
        dec1 = decode_with_tanker_schedules(ctx, fixed)
        self.assertTrue(dec1.result.ok)
        self.assertGreaterEqual(dec1.result.servings, dec0.result.servings)

    def test_select_roles_evaluates_all_five_agents_within_budget(self):
        cfg = generate(seed=41, size=12, agents=5, days=3)
        cfg.fuel_limits = 60
        cfg.day_steps = [20, 20, 20]
        cfg.__post_init__()
        chosen, opts = select_roles(cfg, budget_seconds=5.0)
        self.assertEqual(chosen.count(rules.REFUEL), 1)
        self.assertEqual(len(opts), 5)
        self.assertTrue(all(o.evaluated for o in opts))

    def test_select_roles_allocates_equal_refinement_slices_to_finalists(self):
        cfg = generate(seed=41, size=12, agents=5, days=3)
        cfg.fuel_limits = 200
        cfg.day_steps = [20, 20, 20]
        cfg.__post_init__()
        seen_slices = []

        def fake_rollout(c, kinds, weights=None, seed=0, deadline=None, iterations_per_day=None, **kwargs):
            if iterations_per_day is not None or kwargs.get("dense_width", 0) > 0:
                if deadline is not None:
                    seen_slices.append((tuple(kinds), kwargs.get("dense_width", 0), deadline - time.monotonic()))
                return (10, 30, 100), cfg.n_days
            return (10, 30, 90), cfg.n_days

        with patch("hexudon.planner_contest.roles._rollout_contest", fake_rollout), \
             patch("hexudon.planner_contest.roles._ORIGINAL_ROLLOUT", fake_rollout):
            chosen, _ = select_roles(cfg, budget_seconds=12.0)
        self.assertEqual(chosen.count(rules.REFUEL), 1)
        self.assertGreaterEqual(len(seen_slices), 2)
        widths = {w for _, w, _ in seen_slices}
        self.assertEqual(len(widths), 1)
        budgets = [s for _, _, s in seen_slices]
        self.assertLess(max(budgets) - min(budgets), 0.3)

    def test_choose_terminal_plan_uses_dense_proxy_when_budget_allows(self):
        cfg = _sparse_linear_config(width=10, height=4, fuel_limits=80, day_steps=(14, 14))
        agents = [
            AgentState(rules.PATROL, cfg.agent_starts[0], 80),
            AgentState(rules.PATROL, cfg.agent_starts[1], 80),
            AgentState(rules.REFUEL, cfg.agent_starts[2], 0),
        ]
        ctx = make_context(cfg, 0, agents, {}, [s.stocks for s in cfg.spots], set(), tanker_order_search=True)
        sol, inc = safe_solution(ctx, seed=0)
        alt_sol, alt_dec = improve_team_dense(
            ctx, sol, inc, deadline=time.monotonic() + 1.5, width=64, fast_proxy=True
        )
        best = alt_dec if alt_dec.result.servings >= inc.result.servings else inc
        seen_proxy_flags = []
        orig_proj = __import__("hexudon.planner_contest.lookahead", fromlist=["project_next_day"]).project_next_day

        def spy_proj(c, dec, seed, iterations, use_dense_proxy=False):
            seen_proxy_flags.append(use_dense_proxy)
            return orig_proj(c, dec, seed, iterations, use_dense_proxy=use_dense_proxy)

        with patch("hexudon.planner_contest.lookahead.project_next_day", spy_proj), \
             patch("hexudon.planner_contest.lookahead._ORIGINAL_PROJECT_NEXT_DAY", spy_proj):
            chosen, report = choose_terminal_plan(ctx, best, deadline=time.monotonic() + 3.0)
        self.assertTrue(chosen.result.ok)
        self.assertIn(report["status"], {"complete", "no_candidates"})
        if report["status"] == "complete":
            self.assertTrue(seen_proxy_flags)
            self.assertTrue(all(seen_proxy_flags))


if __name__ == "__main__":
    unittest.main()
