import unittest
from dataclasses import replace
from unittest.mock import patch

from hexudon.model import AgentState, DayState, MatchConfig, Spot
from hexudon.planner_contest.decoder import Decoded
from hexudon.planner_contest.detours import _same_state_gain, polish_same_state
from hexudon.planner_contest.engine import make_context
from hexudon.planner_contest.strategy import MatchStrategist
from hexudon.simulator import run_day


class SegmentTest(unittest.TestCase):
    def setUp(self):
        cfg = MatchConfig(width=3, height=3, cells=[0]*8 + [1], spots=[],
                          agent_starts=[0, 8], fuel_limits=12, day_steps=[4, 4],
                          day_seconds=[5, 5], players=1, busy_threshold=2, jammed_threshold=4)
        # Two equal-length routes connect the same endpoints.
        for dst in range(1, 8):
            common = sorted(cfg.dir_index[0].keys() & cfg.dir_index[dst].keys())
            if len(common) >= 2:
                break
        via, shop = common[:2]
        cfg.spots = [Spot(3, 0, 1), Spot(3, shop, 1)]
        cfg.__post_init__()
        agents = [AgentState(0, 0, 12), AgentState(1, 8, 0)]
        self.ctx = make_context(cfg, 0, agents, {}, [1, 1], set())
        plan = [[cfg.dir_index[0][via], cfg.dir_index[via][dst]], [-4]]
        out = run_day(cfg, 4, agents, plan, [1, 1], strict_fuel=True)
        self.base = Decoded(plan, out, 0)

    def test_gain_and_individual_state_guards(self):
        before = self.base.result
        after = polish_same_state(self.ctx, self.base).result
        self.assertEqual((before.servings, after.servings), (1, 2))
        self.assertTrue(_same_state_gain(self.ctx, before, after))
        for changed in (dict(end_fuel=[9, 0]), dict(end_pos=[0, 8]),
                        dict(brands={4}), dict(stay={8: 5}), dict(ok=False)):
            self.assertFalse(_same_state_gain(self.ctx, before, replace(after, **changed)))
        self.assertIs(polish_same_state(self.ctx, self.base, deadline=0), self.base)

    def test_last_accepted_plan_is_recorded(self):
        def plan(ctx, **kw):
            kw["on_plan"](self.base)
            return self.base
        for accepted, expected in ((True, 2), (False, 1)):
            with self.subTest(accepted=accepted), patch(
                    "hexudon.planner_contest.strategy.plan_day", side_effect=plan):
                bot = MatchStrategist(self.ctx.config, enable_segment_v1=True, search_seconds=1)
                replies = iter([True, accepted])
                result = bot.plan_day(DayState(0, self.ctx.agents, {}),
                                      submit=lambda _: next(replies))
                self.assertEqual(result.result.servings, expected)
                self.assertIs(result, bot.last_sent)
                self.assertEqual(bot.servings_total, expected)
