"""Regression tests for L/D ceiling firewall, Q-ceiling passers, traffic & response time."""

import time
import unittest
from unittest.mock import patch

from hexudon import rules
from hexudon.client.session import MatchEnded, MatchSession
from hexudon.model import Ack, AgentState, DayState, MatchConfig, Spot
from hexudon.offline.mapgen import generate
from hexudon.planner.solution import DaySolution
from hexudon.planner_contest.alns import improve
from hexudon.planner_contest.bounds import reachable_brand_targets
from hexudon.planner_contest.construct import add_fuel_meets, construct
from hexudon.planner_contest.coverage import rescue_coverage, rescue_servings
from hexudon.planner_contest.decoder import Decoded, decode
from hexudon.planner_contest.dense_search import abundant, beam_tours, improve_beam_mixed
from hexudon.planner_contest.engine import make_context, plan_day
from hexudon.planner_contest.local_search import shortcut_and_fill
from hexudon.planner_contest.lookahead import choose_terminal_plan
from hexudon.planner_contest.objective import (
    end_value, firewall_accepts, is_ld_preserving, is_safe_q_upgrade, score_day,
)
from hexudon.planner_contest.roles import select_roles
from hexudon.planner_contest.strategy import MatchStrategist
from hexudon.simulator import DayResult, run_day


class CeilingAndResponseTests(unittest.TestCase):
    def test_reachable_brand_targets_respects_stock_and_single_tank_fuel(self):
        cfg = MatchConfig(
            width=6, height=1, cells=[rules.PLAIN] * 6,
            spots=[Spot(0, 1, 2), Spot(1, 2, 0), Spot(2, 5, 2)],
            agent_starts=[0], fuel_limits=20, day_steps=[20], day_seconds=[5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        # Fuel=2 is enough for cell 1 (1 fuel), not cell 5 (5 fuel) with 0 tankers.
        ctx = make_context(cfg, 0, [AgentState(0, 0, 2)], {}, [2, 0, 2], {0})
        new_b, daily_b, q_up = reachable_brand_targets(ctx)
        self.assertEqual(daily_b, {0})
        self.assertEqual(new_b, set())
        self.assertEqual(q_up, 1)

    def test_add_fuel_meets_sets_wait_beyond_8_steps_for_stranded_patrol(self):
        cfg = MatchConfig(
            width=14, height=1, cells=[rules.PLAIN] * 14,
            spots=[Spot(0, 1, 2)],
            agent_starts=[0, 12], fuel_limits=20, day_steps=[30], day_seconds=[5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        # Tanker at cell 12 is 24 steps away from patrol at cell 0 (> 8-step slack!).
        # Patrol has 0 fuel at start of day.
        agents = [AgentState(rules.PATROL, 0, 0), AgentState(rules.REFUEL, 12, 0)]
        ctx = make_context(cfg, 0, agents, {}, [2], set())
        sol = DaySolution(tours=[[0]])
        fixed = add_fuel_meets(ctx, sol)
        dec = decode(ctx, fixed)
        self.assertTrue(dec.result.ok)
        self.assertEqual(dec.result.brands, {0})
        self.assertEqual(dec.result.servings, 1)
        self.assertEqual(dec.dropped_meets, 0)

    def test_construct_compares_standard_when_master_misses_reachable_brand(self):
        cfg = MatchConfig(
            width=5, height=1, cells=[rules.PLAIN] * 5,
            spots=[Spot(0, 1, 2), Spot(1, 2, 2)],
            agent_starts=[0], fuel_limits=20, day_steps=[6], day_seconds=[5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        ctx = make_context(cfg, 0, [AgentState(0, 0, 20)], {}, [2, 2], set())
        with patch("hexudon.planner_contest.construct.construct_master",
                   return_value=DaySolution(tours=[[0]])):
            sol = construct(ctx)
        dec = decode(ctx, sol)
        self.assertEqual(dec.result.brands, {0, 1})

    def test_rescue_coverage_accepts_new_global_brand_even_if_end_value_dips(self):
        cfg = MatchConfig(
            width=5, height=1, cells=[rules.PLAIN] * 5,
            spots=[Spot(0, 0, 2), Spot(1, 3, 2)],
            agent_starts=[0], fuel_limits=20, day_steps=[8, 8], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        # Brand 1 is NOT in visited_brands (new L!).
        ctx = make_context(cfg, 0, [AgentState(0, 0, 20)], {}, [2, 2], {0})
        sol = DaySolution(tours=[[0]])
        before = decode(ctx, sol)
        with patch("hexudon.planner_contest.coverage.end_value",
                   side_effect=lambda c, r: -100 if 1 in r.brands else 0):
            _, after = rescue_coverage(ctx, sol, before)
        self.assertEqual(after.result.brands, {0, 1})

    def test_firewall_blocks_ld_drop_and_allows_safe_q_gain(self):
        cfg = MatchConfig(
            width=5, height=2, cells=[rules.PLAIN] * 10,
            spots=[Spot(0, 1, 2), Spot(1, 3, 2), Spot(0, 6, 2)],
            agent_starts=[0], fuel_limits=20, day_steps=[10, 10], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        ctx = make_context(cfg, 0, [AgentState(0, 0, 20)], {}, [2, 2, 2], set())
        base = decode(ctx, DaySolution(tours=[[0, 1]]))
        drop_d = decode(ctx, DaySolution(tours=[[0, 2]]))
        gain_q = decode(ctx, DaySolution(tours=[[0, 2, 1]]))
        self.assertFalse(is_ld_preserving(ctx, base, drop_d))
        self.assertFalse(firewall_accepts(ctx, base, drop_d))
        self.assertTrue(firewall_accepts(ctx, base, gain_q))

    def test_improve_early_stop_waits_for_target_brands_then_exits_fast(self):
        cfg = MatchConfig(
            width=6, height=1, cells=[rules.PLAIN] * 6,
            spots=[Spot(0, 1, 1), Spot(1, 2, 1), Spot(2, 3, 1)],
            agent_starts=[0], fuel_limits=40, day_steps=[10], day_seconds=[5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        ctx = make_context(cfg, 0, [AgentState(0, 0, 40)], {}, [1, 1, 1], set())
        t0 = time.monotonic()
        res = improve(
            ctx,
            start=DaySolution(tours=[[0, 1, 2]]),
            deadline=t0 + 3.0,
            early_stop=True,
            target_brands={0, 1, 2},
            q_upper=3,
            min_seconds=0.1,
            plateau_seconds=0.1,
        )
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 1.0)
        self.assertEqual(res.decoded.result.brands, {0, 1, 2})

        # Unmet unreachable target_brands prevents early stop until deadline
        t1 = time.monotonic()
        res2 = improve(
            ctx,
            start=DaySolution(tours=[[0, 1, 2]]),
            deadline=t1 + 0.15,
            early_stop=True,
            target_brands={0, 1, 2, 99},
            q_upper=3,
            min_seconds=0.01,
            plateau_seconds=0.01,
        )
        self.assertGreaterEqual(time.monotonic() - t1, 0.12)
        self.assertEqual(res2.decoded.result.brands, {0, 1, 2})

    def test_improve_beam_mixed_boosts_q_when_not_abundant(self):
        cfg = MatchConfig(
            width=6, height=1, cells=[rules.PLAIN] * 6,
            spots=[Spot(0, 1, 0), Spot(0, 2, 1), Spot(1, 3, 1), Spot(2, 4, 1)],
            agent_starts=[0], fuel_limits=40, day_steps=[10], day_seconds=[5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        ctx = make_context(cfg, 0, [AgentState(0, 0, 40)], {}, [0, 1, 1, 1], set())
        self.assertFalse(abundant(ctx))
        sol = DaySolution(tours=[[1, 2]])
        before = decode(ctx, sol)
        _, after = improve_beam_mixed(ctx, sol, before, width=32)
        self.assertEqual(after.result.brands, {0, 1, 2})
        self.assertEqual(after.result.servings, 3)

    def test_final_day_never_resubmits_equal_ldq_and_tracks_active_others(self):
        cfg = generate(seed=5, size=10, agents=4, days=2)
        cfg.players = 60
        strat = MatchStrategist(cfg, search_iterations=0, role_iterations=0, net_margin=0.0)
        strat.kinds = [rules.PATROL, rules.PATROL, rules.PATROL, rules.REFUEL]
        agents = [AgentState(k, p, cfg.fuel_limits) for k, p in zip(strat.kinds, cfg.agent_starts)]
        others = [[AgentState(rules.PATROL, p, cfg.fuel_limits) for p in cfg.agent_starts] for _ in range(10)]
        others[0][0].pos = cfg.spots[0].pos  # 1 active team out of 60

        state = DayState(day=1, agents=agents, road_status={}, others=others)
        base = Decoded([[-1], [-1], [-1], [-1]],
                       DayResult(ok=True, end_pos=[a.pos for a in agents],
                                 end_fuel=[a.fuel for a in agents],
                                 collections=[(1, 0, 0)], brands={0}), 1000.0)
        higher_heur = Decoded([[-2], [-1], [-1], [-1]],
                              DayResult(ok=True, end_pos=[a.pos for a in agents],
                                        end_fuel=[a.fuel for a in agents],
                                        collections=[(1, 0, 0)], brands={0}), 5000.0)
        sent = []

        def fake_plan_day(ctx, on_plan=None, **kwargs):
            on_plan(base)
            on_plan(higher_heur)
            return base

        with patch("hexudon.planner_contest.strategy.plan_day", fake_plan_day):
            strat.plan_day(state, submit=lambda p: sent.append(p) or True)
        self.assertEqual(len(sent), 1, "Final day must not resubmit equal L/D/Q for heuristic score")
        self.assertIsNotNone(strat._prev_others)

    def test_select_roles_evaluates_all_single_tanker_positions(self):
        cfg = generate(seed=11, size=10, agents=4, days=2)
        _, evaluated = select_roles(cfg, iterations_per_day=0)
        tanker_indices = {c.kinds.index(rules.REFUEL) for c in evaluated}
        self.assertEqual(tanker_indices, {0, 1, 2, 3})

    def test_anti_stacking_prefers_spread_overnight_parking_when_more_spots_than_patrols(self):
        cfg = MatchConfig(
            width=10, height=1, cells=[rules.PLAIN] * 10,
            spots=[Spot(0, 1, 2), Spot(0, 3, 2), Spot(1, 6, 2), Spot(2, 8, 2)],
            agent_starts=[1, 3], fuel_limits=40, day_steps=[5, 5], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 1, 40), AgentState(rules.PATROL, 3, 40)]
        ctx = make_context(cfg, 0, agents, {}, [2, 2, 2, 2], set())
        stacked = DayResult(ok=True, end_pos=[1, 1], end_fuel=[30, 30], brands={0},
                            collections=[(1, 0, 0), (1, 1, 0)])
        spread = DayResult(ok=True, end_pos=[1, 3], end_fuel=[30, 30], brands={0},
                           collections=[(1, 0, 0), (1, 1, 1)])
        self.assertGreater(end_value(ctx, spread), end_value(ctx, stacked))

    def test_multi_strand_fuel_guard_penalizes_excess_low_fuel_patrols(self):
        cfg = MatchConfig(
            width=6, height=1, cells=[rules.PLAIN] * 6,
            spots=[Spot(0, 1, 2), Spot(1, 4, 2)],
            agent_starts=[0, 1, 2], fuel_limits=100, day_steps=[10, 72], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 0, 100), AgentState(rules.PATROL, 1, 100), AgentState(rules.REFUEL, 1, 0)]
        ctx = make_context(cfg, 0, agents, {}, [2, 2], set())
        one_low = DayResult(ok=True, end_pos=[1, 4, 1], end_fuel=[20, 80, 0], brands={0, 1},
                            collections=[(1, 0, 0), (1, 1, 1)])
        two_low = DayResult(ok=True, end_pos=[1, 1, 1], end_fuel=[20, 20, 0], brands={0, 1},
                            collections=[(1, 0, 0), (1, 1, 0)])
        one_low_same_pos = DayResult(ok=True, end_pos=[1, 1, 1], end_fuel=[20, 80, 0], brands={0, 1},
                                     collections=[(1, 0, 0), (1, 1, 0)])
        self.assertGreater(end_value(ctx, one_low), end_value(ctx, two_low))
        self.assertGreater(end_value(ctx, one_low_same_pos), end_value(ctx, two_low))

    def test_safe_q_upgrade_blocks_stranding_before_last_day(self):
        cfg = MatchConfig(
            width=8, height=1, cells=[rules.PLAIN] * 8,
            spots=[Spot(0, 1, 2), Spot(1, 7, 2)],
            agent_starts=[0, 0], fuel_limits=68, day_steps=[10, 10], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 0, 68), AgentState(rules.REFUEL, 0, 0)]
        ctx_mid = make_context(cfg, 0, agents, {}, [2, 2], set())
        healthy = Decoded([[-1], [-1]], DayResult(ok=True, end_pos=[1, 0], end_fuel=[50, 0],
                                                  brands={0}, collections=[(1, 0, 0)]), 1000.0)
        stranded_q = Decoded([[-1], [-1]], DayResult(ok=True, end_pos=[7, 0], end_fuel=[10, 0],
                                                     brands={0}, collections=[(1, 0, 0), (2, 0, 0)]), 900.0)
        safe_q = Decoded([[-1], [-1]], DayResult(ok=True, end_pos=[1, 0], end_fuel=[40, 0],
                                                 brands={0}, collections=[(1, 0, 0), (2, 0, 0)]), 1010.0)
        self.assertFalse(is_safe_q_upgrade(ctx_mid, healthy, stranded_q))
        self.assertTrue(is_safe_q_upgrade(ctx_mid, healthy, safe_q))
        ctx_last = make_context(cfg, 1, agents, {}, [2, 2], {0})
        self.assertTrue(is_safe_q_upgrade(ctx_last, healthy, stranded_q))

    def test_beam_pass_with_tanker_refuel_rescues_low_start_patrol(self):
        cfg = MatchConfig(
            width=12, height=1, cells=[rules.PLAIN] * 12,
            spots=[Spot(0, 4, 1), Spot(0, 10, 1), Spot(1, 2, 1), Spot(2, 3, 1)],
            agent_starts=[0, 0], fuel_limits=20, day_steps=[20], day_seconds=[5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        # Patrol starts with fuel=6 (can reach cell 4 only); tanker at cell 0 can refuel up to 20
        agents = [AgentState(rules.PATROL, 0, 6), AgentState(rules.REFUEL, 0, 0)]
        ctx = make_context(cfg, 0, agents, {}, [1, 1, 1, 1], set())
        sol = DaySolution(tours=[[2, 3, 0]])
        before = decode(ctx, sol)
        _, after = improve_beam_mixed(ctx, sol, before, width=32)
        self.assertTrue(after.result.ok)
        self.assertEqual(after.result.servings, 4)

    def test_alns_terminal_archive_and_lookahead_evaluate_extra_candidates(self):
        cfg = MatchConfig(
            width=8, height=1, cells=[rules.PLAIN] * 8,
            spots=[Spot(0, 1, 2), Spot(1, 5, 2), Spot(2, 7, 2)],
            agent_starts=[0, 0], fuel_limits=40, day_steps=[6, 6], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 0, 40), AgentState(rules.REFUEL, 0, 0)]
        ctx = make_context(cfg, 0, agents, {}, [2, 2, 2], set())
        res = improve(ctx, start=DaySolution(tours=[[0]]), max_iterations=40, seed=1)
        self.assertIsInstance(res.terminal_archive, tuple)

        # Compare two equal-L/D/Q Day 0 plans where one parks closer to day 1's spot
        incumbent = decode(ctx, DaySolution(tours=[[0]]))
        # Reached spot 0 at step 1 -> ends at cell 1 (wait -5); alternative walks closer via tour or parked
        # Use [1] vs [0]: construct another config where two tours give same (L=1, D=1, Q=1) but diff end_pos
        cfg2 = MatchConfig(
            width=8, height=1, cells=[rules.PLAIN] * 8,
            spots=[Spot(0, 1, 2), Spot(0, 5, 2), Spot(1, 7, 2)],
            agent_starts=[3, 0], fuel_limits=40, day_steps=[6, 4], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        agents2 = [AgentState(rules.PATROL, 3, 40), AgentState(rules.REFUEL, 0, 0)]
        ctx2 = make_context(cfg2, 0, agents2, {}, [2, 2, 2], set())
        inc2 = decode(ctx2, DaySolution(tours=[[0]]))  # ends at cell 1 (dist 6 from brand 1 at cell 7)
        better_end = decode(ctx2, DaySolution(tours=[[1]]))  # ends at cell 5 (dist 2 from brand 1 at cell 7)
        chosen, report = choose_terminal_plan(
            ctx2, inc2, iterations=4, max_candidates=2, extra_candidates=[better_end]
        )
        self.assertEqual(chosen.result.end_pos[0], 5)
        self.assertTrue(report["selected"])

    def test_first_submit_runs_after_hard_deadline_and_auto_lookahead_enables_for_long_days(self):
        cfg = generate(seed=5, size=8, agents=4, days=2)
        cfg.day_seconds = [20.0, 20.0]
        cfg.__post_init__()
        sent_actions = []

        class StubTransport:
            def __init__(self, config):
                self.config = config

            def get_setup(self):
                return self.config

            def selection_window(self):
                return None

            def send_assignment(self, kinds, deadline=None):
                return Ack(True)

            def wait_day_state(self, kinds=None):
                raise MatchEnded("done")

            def send_actions(self, day, plan, deadline=None):
                sent_actions.append((day, plan, deadline))
                return Ack(True)

            def get_result(self):
                return {"standings": []}

        transport = StubTransport(cfg)
        sess = MatchSession(transport, search_seconds=None, role_seconds=0.0, net_margin=1.0)
        sess.run()
        self.assertTrue(sess.strategist.enable_lookahead)
        self.assertTrue(sess.planner_context["enable_lookahead"])

        # Emergency first-submit when hard_deadline has already elapsed
        state = DayState(
            day=0,
            agents=[AgentState(k, p, cfg.fuel_limits) for k, p in zip(sess.strategist.kinds, cfg.agent_starts)],
            road_status={},
            ends_at=time.time() - 5.0,
        )
        results = []

        def fake_plan_day(st, submit=None, deadline=None, **kwargs):
            plan = [[-1] for _ in st.agents]
            results.append(submit(plan))
            results.append(submit(plan))
            return Decoded(plan, DayResult(ok=True, end_pos=[a.pos for a in st.agents],
                                           end_fuel=[a.fuel for a in st.agents]), 0.0)

        with patch.object(sess.strategist, "plan_day", side_effect=fake_plan_day):
            sess.play_day(state)
        self.assertEqual(results, [True, False], "First emergency submit allowed; second blocked")
        self.assertEqual(len(sent_actions), 1)

    def test_add_fuel_meets_inserts_multiple_refuels_across_long_tour(self):
        cfg = MatchConfig(
            width=13, height=1, cells=[rules.PLAIN] * 13,
            spots=[Spot(0, 4, 2), Spot(1, 8, 2), Spot(2, 12, 2)],
            agent_starts=[0, 0], fuel_limits=4, day_steps=[30], day_seconds=[5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 0, 4), AgentState(rules.REFUEL, 0, 0)]
        ctx = make_context(cfg, 0, agents, {}, [2, 2, 2], set())
        sol = DaySolution(tours=[[0, 1, 2]])
        fixed = add_fuel_meets(ctx, sol, max_rounds=3)
        dec = decode(ctx, fixed)
        self.assertTrue(dec.result.ok)
        self.assertEqual(dec.result.servings, 3)
        self.assertEqual(dec.dropped_meets, 0)
        self.assertGreaterEqual(len(fixed.meets), 2)

    def test_beam_tours_respects_spot_weights_and_must_brands(self):
        cfg = MatchConfig(
            width=8, height=1, cells=[rules.PLAIN] * 8,
            spots=[Spot(0, 1, 2), Spot(1, 5, 2), Spot(2, 6, 2), Spot(3, 7, 2)],
            agent_starts=[4], fuel_limits=20, day_steps=[7], day_seconds=[5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        ctx = make_context(cfg, 0, [AgentState(rules.PATROL, 4, 20)], {}, [2, 2, 2, 2], set())
        # Zeroing spots 1..3 leaves only spot 0 reachable within 7 steps.
        weighted = beam_tours(ctx, 0, spot_weights=[1.0, 0.0, 0.0, 0.0])
        self.assertTrue(weighted)
        self.assertNotIn(1, weighted[0])
        # Requiring rare brand 0 puts a tour containing spot 0 first despite shorter alternatives.
        must = beam_tours(ctx, 0, must_brands={0})
        self.assertTrue(must)
        self.assertIn(0, must[0])

    def test_safe_drop_unlocks_q_gain_in_rescue_servings_and_shortcut_and_fill(self):
        cfg = MatchConfig(
            width=5, height=3, cells=[rules.PLAIN] * 15,
            spots=[Spot(0, 1, 2), Spot(1, 14, 2), Spot(0, 2, 2), Spot(0, 10, 2)],
            agent_starts=[0], fuel_limits=30, day_steps=[18, 18], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        ctx = make_context(cfg, 0, [AgentState(rules.PATROL, 0, 30)], {}, [2, 2, 2, 2], set())
        # Rescue servings: [0, 2, 1] has end_fuel=25 > [0, 2, 1, 3] (end_fuel=21); adding spot 3 trims fuel_bonus.
        base_sol = DaySolution(tours=[[0, 2, 1]])
        base_dec = decode(ctx, base_sol)
        self.assertEqual(base_dec.result.servings, 3)

        _, strict_rescue = rescue_servings(ctx, base_sol, base_dec, allow_safe_drop=False)
        _, safe_rescue = rescue_servings(ctx, base_sol, base_dec, allow_safe_drop=True)
        self.assertEqual(strict_rescue.result.servings, 3)
        self.assertEqual(safe_rescue.result.servings, 4)

        # Shortcut + fill: reordering frees steps for spot 4, with small road_park terminal dip.
        cfg_sf = MatchConfig(
            width=6, height=3, cells=[rules.PLAIN] * 12 + [rules.ROAD] * 6,
            spots=[Spot(0, 1, 2), Spot(1, 17, 2), Spot(0, 2, 2), Spot(0, 16, 2), Spot(0, 12, 2)],
            agent_starts=[0], fuel_limits=30, day_steps=[20, 20], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        ctx_sf = make_context(cfg_sf, 0, [AgentState(rules.PATROL, 0, 30)], {}, [2, 2, 2, 2, 2], set())
        sol = DaySolution(tours=[[0, 1, 2, 3]])
        dec = decode(ctx_sf, sol)
        self.assertEqual(dec.result.servings, 4)

        _, strict_short = shortcut_and_fill(ctx_sf, sol, dec, allow_safe_drop=False)
        _, safe_short = shortcut_and_fill(ctx_sf, sol, dec, allow_safe_drop=True)
        self.assertEqual(strict_short.result.servings, 4)
        self.assertEqual(safe_short.result.servings, 5)

    def test_improve_beam_mixed_improves_later_slots_without_dropping_unique_brand(self):
        cfg = MatchConfig(
            width=12, height=1, cells=[rules.PLAIN] * 12,
            spots=[Spot(0, 0, 2), Spot(1, 2, 2), Spot(2, 9, 2), Spot(2, 10, 2)],
            agent_starts=[0, 8], fuel_limits=20, day_steps=[8, 8], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 0, 20), AgentState(rules.PATROL, 8, 20)]
        ctx = make_context(cfg, 0, agents, {}, [2, 2, 2, 2], set())
        sol = DaySolution(tours=[[0, 1], []])
        dec = decode(ctx, sol)
        self.assertEqual(dec.result.brands, {0, 1})
        improved_sol, improved_dec = improve_beam_mixed(ctx, sol, dec, deadline=time.monotonic() + 1.5)
        self.assertTrue(improved_dec.result.brands.issuperset({0, 1}))
        self.assertEqual(improved_dec.result.servings, 4)
        self.assertEqual(len(improved_sol.tours[1]), 2)

    def test_plan_day_lookahead_guard_rejects_q_or_survival_downgrade(self):
        cfg = MatchConfig(
            width=5, height=2, cells=[rules.PLAIN] * 10,
            spots=[Spot(0, 1, 2), Spot(0, 6, 2), Spot(1, 2, 2)],
            agent_starts=[0, 9], fuel_limits=20, day_steps=[8, 5], day_seconds=[5, 5],
            players=1, busy_threshold=1, jammed_threshold=3,
        )
        agents = [AgentState(rules.PATROL, 0, 20), AgentState(rules.REFUEL, 9, 0)]
        ctx = make_context(cfg, 0, agents, {}, [2, 2, 2], set())
        low_sol = DaySolution(tours=[[0, 2]])
        high_sol = DaySolution(tours=[[0, 2, 1]])
        low_dec = decode(ctx, low_sol)
        high_dec = decode(ctx, high_sol)
        self.assertLess(low_dec.result.servings, high_dec.result.servings)
        self.assertTrue(is_ld_preserving(ctx, high_dec, low_dec))

        fake_result = type("FakeRes", (), {
            "solution": high_sol, "decoded": high_dec, "iterations": 1, "terminal_archive": [],
        })()
        with (
            patch("hexudon.planner_contest.engine.safe_solution", return_value=(low_sol, low_dec)),
            patch("hexudon.planner_contest.engine.improve", return_value=fake_result),
            patch("hexudon.planner_contest.lookahead.choose_terminal_plan", return_value=(low_dec, {"selected": True})),
        ):
            chosen = plan_day(ctx, deadline=time.monotonic() + 4.0, enable_dense=False, enable_lookahead=True)
        self.assertGreaterEqual(chosen.result.servings, high_dec.result.servings)


if __name__ == "__main__":
    unittest.main()
