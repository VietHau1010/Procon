"""Unit tests for team_dense joint orienteering, outlier-drop TSP, and safe hub upgrades."""

import time
import unittest
from unittest.mock import patch

from hexudon import rules
from hexudon.model import AgentState, MatchConfig, Spot
from hexudon.planner.solution import DaySolution
from hexudon.planner_contest import engine
from hexudon.planner_contest.decoder import Decoded, decode
from hexudon.planner_contest.team_dense import (
    improve_team_dense,
    is_safe_team_q_upgrade,
)
from hexudon.simulator import DayResult, run_day


class TeamDenseTests(unittest.TestCase):
    def test_improve_team_dense_brand_partitions_across_patrols(self):
        # 2 patrols at center cell 4 on a 9x1 grid (steps=5):
        # Brand 0 is at left cell 0 (dist 4 -> uses full budget for 1 patrol),
        # Brand 1..3 are clustered tightly on the right (cells 5, 6, 7 -> 3 spots in 3 steps!).
        cfg = MatchConfig(
            width=9,
            height=1,
            cells=[rules.PLAIN] * 9,
            spots=[
                Spot(0, 0, 2),  # spot 0 (left rare brand 0, dist 4)
                Spot(1, 5, 2),  # spot 1
                Spot(2, 6, 2),  # spot 2
                Spot(3, 7, 2),  # spot 3
            ],
            agent_starts=[4, 4],
            fuel_limits=20,
            day_steps=[8],
            day_seconds=[5],
            players=1,
            busy_threshold=1,
            jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 4, 20), AgentState(rules.PATROL, 4, 20)]
        ctx = engine.make_context(cfg, 0, agents, {}, [2, 2, 2, 2], set())
        inc_sol = DaySolution(tours=[[0], [1]])
        inc_dec = decode(ctx, inc_sol)
        self.assertEqual(inc_dec.result.servings, 2)

        best_sol, best_dec = improve_team_dense(ctx, inc_sol, inc_dec, deadline=time.monotonic() + 2.0)
        self.assertTrue(best_dec.result.ok)
        self.assertEqual(best_dec.result.brands, {0, 1, 2, 3})
        self.assertEqual(best_dec.result.servings, 4)
        self.assertTrue(run_day(cfg, 8, agents, best_dec.plan, [2, 2, 2, 2], strict_fuel=True).ok)

    def test_drop_outlier_tsp_skips_far_spot_to_pack_cluster(self):
        # 1D grid 0..19: far outlier at cell 19 (dist 18 steps from 10),
        # cluster at cells 1..6 (6 spots; 10 -> 6 -> 1 takes 18 steps total!).
        cfg = MatchConfig(
            width=20,
            height=1,
            cells=[rules.PLAIN] * 20,
            spots=[
                Spot(0, 1, 2),
                Spot(1, 2, 2),
                Spot(2, 3, 2),
                Spot(3, 4, 2),
                Spot(4, 5, 2),
                Spot(5, 6, 2),
                Spot(0, 19, 2),  # duplicate-brand outlier far away
            ],
            agent_starts=[10],
            fuel_limits=40,
            day_steps=[18],
            day_seconds=[5],
            players=1,
            busy_threshold=1,
            jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 10, 40)]
        ctx = engine.make_context(cfg, 0, agents, {}, [2] * 7, set())
        inc_sol = DaySolution(tours=[[6]])  # bad start toward outlier
        inc_dec = decode(ctx, inc_sol)
        self.assertEqual(inc_dec.result.servings, 1)

        _, best_dec = improve_team_dense(ctx, inc_sol, inc_dec, deadline=time.monotonic() + 2.0)
        self.assertTrue(best_dec.result.ok)
        self.assertEqual(best_dec.result.brands, {0, 1, 2, 3, 4, 5})
        self.assertEqual(best_dec.result.servings, 6)

    def test_respects_tight_stock_contention_without_overcounting(self):
        cfg = MatchConfig(
            width=7,
            height=1,
            cells=[rules.PLAIN] * 7,
            spots=[Spot(0, 1, 1), Spot(1, 2, 1), Spot(2, 4, 1), Spot(3, 5, 1)],
            agent_starts=[0, 6],
            fuel_limits=20,
            day_steps=[6],
            day_seconds=[5],
            players=1,
            busy_threshold=1,
            jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 0, 20), AgentState(rules.PATROL, 6, 20)]
        ctx = engine.make_context(cfg, 0, agents, {}, [1, 1, 1, 1], set())
        inc_sol = DaySolution(tours=[[0], [3]])
        inc_dec = decode(ctx, inc_sol)
        _, best_dec = improve_team_dense(ctx, inc_sol, inc_dec, deadline=time.monotonic() + 2.0)
        self.assertTrue(best_dec.result.ok)
        self.assertEqual(best_dec.result.brands, {0, 1, 2, 3})
        self.assertEqual(best_dec.result.servings, 4)

    def test_is_safe_team_q_upgrade_allows_dense_hub_stacking_but_blocks_stranding(self):
        cfg = MatchConfig(
            width=8,
            height=1,
            cells=[rules.PLAIN] * 8,
            spots=[Spot(0, 1, 4), Spot(1, 6, 4)],
            agent_starts=[1, 6],
            fuel_limits=500,
            day_steps=[10, 10],
            day_seconds=[5, 5],
            players=1,
            busy_threshold=1,
            jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 1, 500), AgentState(rules.PATROL, 6, 500)]
        ctx_dense = engine.make_context(cfg, 0, agents, {}, [4, 4], set())
        spread = Decoded(
            [[-1], [-1]],
            DayResult(ok=True, end_pos=[1, 6], end_fuel=[450, 450], brands={0, 1}, collections=[(1, 0, 0), (1, 1, 1)]),
            1000.0,
        )
        dense_stacked = Decoded(
            [[-1], [-1]],
            DayResult(
                ok=True,
                end_pos=[1, 1],
                end_fuel=[490, 490],
                brands={0, 1},
                collections=[(1, 0, 0), (1, 1, 1), (2, 1, 0)],
            ),
            900.0,
        )
        self.assertTrue(is_safe_team_q_upgrade(ctx_dense, spread, dense_stacked))

        # Stacking on scarce stock=1 spot must still be blocked
        ctx_scarce = engine.make_context(cfg, 0, agents, {}, [1, 1], set())
        self.assertFalse(is_safe_team_q_upgrade(ctx_scarce, spread, dense_stacked))

        # Low-fuel stranding must still be blocked before the last day
        stranded = Decoded(
            [[-1], [-1]],
            DayResult(
                ok=True,
                end_pos=[1, 6],
                end_fuel=[20, 450],
                brands={0, 1},
                collections=[(1, 0, 0), (1, 1, 1), (2, 0, 0)],
            ),
            900.0,
        )
        self.assertFalse(is_safe_team_q_upgrade(ctx_dense, spread, stranded))

    def test_handles_zero_fuel_and_expired_deadline_and_enable_dense_flag(self):
        cfg = MatchConfig(
            width=6,
            height=1,
            cells=[rules.PLAIN] * 6,
            spots=[Spot(0, 1, 2), Spot(1, 2, 2)],
            agent_starts=[0],
            fuel_limits=20,
            day_steps=[5],
            day_seconds=[5],
            players=1,
            busy_threshold=1,
            jammed_threshold=3,
        )
        ctx_zero = engine.make_context(cfg, 0, [AgentState(rules.PATROL, 0, 0)], {}, [2, 2], set())
        sol0 = ctx_zero.empty_solution()
        dec0 = decode(ctx_zero, sol0)
        self.assertIs(improve_team_dense(ctx_zero, sol0, dec0)[1], dec0)

        ctx = engine.make_context(cfg, 0, [AgentState(rules.PATROL, 0, 20)], {}, [2, 2], set())
        dec = decode(ctx, sol0)
        self.assertIs(improve_team_dense(ctx, sol0, dec, deadline=0.0)[1], dec)

        with patch.object(engine, "improve_team_dense", wraps=improve_team_dense) as td:
            res = engine.plan_day(ctx, max_iterations=1, enable_dense=False)
        td.assert_not_called()
        self.assertTrue(res.result.ok)

        with patch.object(engine, "improve_team_dense", wraps=improve_team_dense) as td:
            res2 = engine.plan_day(ctx, max_iterations=1, enable_dense=True)
        td.assert_called_once()
        self.assertTrue(res2.result.ok)


if __name__ == "__main__":
    unittest.main()
