import unittest
from unittest.mock import patch

from hexudon.model import AgentState, DayState, MatchConfig, Spot
from hexudon.offline.route_target import target
from hexudon.planner_contest.decoder import Decoded
from hexudon.planner_contest.detours import improve_between_stops, improve_detours, improve_final_team
from hexudon.planner_contest.engine import make_context
from hexudon.planner_contest.strategy import MatchStrategist
from hexudon.simulator import run_day


class ReplayQTest(unittest.TestCase):
    def setUp(self):
        self.cfg = MatchConfig(width=5, height=1, cells=[0]*5, spots=[Spot(2, 1, 1), Spot(2, 2, 1)],
                               agent_starts=[0, 4], fuel_limits=6, day_steps=[4], day_seconds=[5],
                               players=1, busy_threshold=2, jammed_threshold=5)
        self.agents = [AgentState(0, 0, 6), AgentState(1, 4, 0)]
        self.ctx = make_context(self.cfg, 0, self.agents, {}, [1, 1], set())
        self.idle = [[-4], [-4]]

    def test_overnight_parking_and_shared_stock_on_next_day(self):
        for stock in (1, 2):
            with self.subTest(stock=stock):
                cfg = MatchConfig(width=5, height=1, cells=[0]*5, spots=[Spot(7, 3, stock)],
                                  agent_starts=[0, 2, 4], fuel_limits=20, day_steps=[4, 4],
                                  day_seconds=[5, 5], players=1, busy_threshold=2, jammed_threshold=5)
                roles = [0, 0, 1]
                agents = [AgentState(k, p, 20 if k == 0 else 0) for k, p in zip(roles, cfg.agent_starts)]
                rows = []
                for plan in ([[-4], [-4], [-4]], [[-4], [cfg.dir_index[2][3], -2], [-4]]):
                    out = run_day(cfg, 4, agents, plan, [stock], strict_fuel=True)
                    self.assertTrue(out.ok)
                    rows.append(dict(start_pos=[a.pos for a in agents], start_fuel=[a.fuel for a in agents],
                                     end_pos=out.end_pos, end_fuel=out.end_fuel, roads={}, plan=plan,
                                     servings=out.servings, brands=sorted(out.brands)))
                    agents = [AgentState(*v) for v in zip(roles, out.end_pos, out.end_fuel)]
                ref = dict(config=cfg.to_json(), roles=roles, days=rows)
                changed = target(ref, 0, 0, gain=0, seconds=.15, next_gain=1, heuristic_only=True)
                self.assertEqual(changed, stock == 2)
                self.assertEqual([r["servings"] for r in rows], [0, stock])

    def test_final_day_picks_up_two_servings_and_respects_deadline(self):
        original = Decoded(self.idle, run_day(self.cfg, 4, self.agents, self.idle, [1, 1]), 0)
        self.assertIs(improve_detours(self.ctx, original, deadline=0), original)
        improved = improve_detours(self.ctx, original)
        self.assertEqual(improved.result.servings, 2)
        self.assertEqual(improved.result.brands, {2})
        self.assertEqual(original.plan, self.idle)

    def test_extra_visit_rejoins_in_time_and_preserves_tomorrows_fuel(self):
        cfg = MatchConfig(width=5, height=1, cells=[0]*5, spots=[Spot(2, 1, 1)],
                          agent_starts=[0, 4], fuel_limits=6, day_steps=[4, 4],
                          day_seconds=[5, 5], players=1, busy_threshold=2, jammed_threshold=5)
        ctx = make_context(cfg, 0, self.agents, {}, [1], set())
        idle = Decoded(self.idle, run_day(cfg, 4, self.agents, self.idle, [1]), 0)
        self.assertIs(improve_between_stops(ctx, idle), idle)
        self.assertIs(improve_between_stops(ctx, idle, deadline=0, fuel_floor=[0, 0]), idle)
        extra = improve_between_stops(ctx, idle, fuel_floor=[0, 0])
        self.assertEqual(extra.result.servings, 1)
        self.assertEqual(extra.result.end_pos, idle.result.end_pos)
        self.assertLess(extra.result.end_fuel[0], idle.result.end_fuel[0])

    def test_submit_reference_or_replan_if_fuel_changes(self):
        old = Decoded(self.idle, run_day(self.cfg, 4, self.agents, self.idle, [1, 1]), 0)
        improved = improve_detours(self.ctx, old)
        ref = dict(config=self.cfg.to_json(), roles=[0, 1], days=[dict(
            start_pos=[0, 4], plan=improved.plan, servings=2, brands=[2],
            end_pos=improved.result.end_pos, end_fuel=improved.result.end_fuel)])
        strategist = MatchStrategist(self.cfg, search_iterations=0)
        self.assertTrue(strategist.load_reference(ref))
        self.assertEqual(strategist.select_roles(), [0, 1])
        with patch("hexudon.planner_contest.strategy.plan_day", return_value=old) as search:
            sent = []
            chosen = strategist.plan_day(DayState(0, self.agents, {}), record=False,
                                         submit=lambda p: sent.append(p) or True)
            self.assertEqual(sent, [improved.plan])
            self.assertEqual(chosen.result.servings, 2)
            search.assert_not_called()
            strategist.plan_day(DayState(0, [AgentState(0, 0, 0), self.agents[1]], {}), record=False)
            search.assert_called_once()
        ref["config"]["fuelLimits"] += 1
        self.assertFalse(strategist.load_reference(ref))
        self.assertIsNone(strategist.reference)

    def test_two_alternative_routes_jointly_preserve_a_rare_brand(self):
        cfg = MatchConfig(width=6, height=1, cells=[0]*6,
                          spots=[Spot(0, 2, 2), Spot(1, 4, 2), Spot(1, 5, 2)],
                          agent_starts=[3, 3], fuel_limits=10, day_steps=[4], day_seconds=[5],
                          players=1, busy_threshold=2, jammed_threshold=5)
        agents = [AgentState(0, 3, 10), AgentState(0, 3, 10)]
        ctx = make_context(cfg, 0, agents, {}, [2, 2, 2], set())
        west = [cfg.dir_index[3][2], -2]
        east = [cfg.dir_index[3][4], -2]
        before = [west, east]
        both_east = [cfg.dir_index[3][4], cfg.dir_index[4][5]]
        incumbent = Decoded(before, run_day(cfg, 4, agents, before, ctx.stocks), 0)
        self.assertEqual(incumbent.result.servings, 2)
        alternatives = [[both_east], [west]]
        with patch("hexudon.planner_contest.detours._suffixes",
                   side_effect=lambda ctx, dec, aid, *args: alternatives[aid]):
            improved = improve_final_team(ctx, incumbent)
        self.assertEqual(improved.result.brands, {0, 1})
        self.assertEqual(improved.result.servings, 3)
