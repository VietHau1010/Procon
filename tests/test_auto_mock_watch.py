"""Unit and local E2E tests for scripts/auto_mock_watch.py."""

import json
import os
import tempfile
import time
import unittest

from hexudon.client.tokens import TeamToken
from hexudon.client.web_api import FINISHED, IN_PROGRESS, SELECTING, GameStatus
from hexudon.client.web_games import CONTEST, GameRef
from hexudon.offline.mapgen import generate
from hexudon.offline.web_server import WebWorld, serve_web

from scripts import auto_mock_watch as watch


def _small_config(days=2, day_seconds=1.5):
    config = generate(seed=41, size=8, agents=3, days=days)
    config.day_seconds = [day_seconds] * config.n_days
    config.__post_init__()
    return config


class AutoMockWatchUnitTest(unittest.TestCase):
    def test_filter_questions_all_names_and_ids(self):
        refs = [
            GameRef("11111111-1111-1111-1111-111111111111", "Q01", 14, "Mock Contest", CONTEST),
            GameRef("22222222-2222-2222-2222-222222222222", "Q03", 14, "Mock Contest", CONTEST),
            GameRef("33333333-3333-3333-3333-333333333333", "Q18", 14, "Mock Contest", CONTEST),
        ]
        self.assertEqual(len(watch.filter_questions(refs, "all")), 3)
        picked = watch.filter_questions(refs, "q01, Q18")
        self.assertEqual([r.question for r in picked], ["Q01", "Q18"])
        by_id = watch.filter_questions(refs, "22222222-2222-2222-2222-222222222222")
        self.assertEqual([r.question for r in by_id], ["Q03"])

    def test_is_start_ready_rules_for_selecting_and_day0(self):
        # Selecting open right now with 35s left -> ready
        ok, why = watch.is_start_ready(
            GameStatus(SELECTING, day=-1, selection_opens_in=0.0, selection_deadline_in=35.0, selection_limit=40.0)
        )
        self.assertTrue(ok)
        self.assertEqual(why, "selecting")

        # Countdown far in future -> wait
        ok, why = watch.is_start_ready(
            GameStatus(SELECTING, day=-1, selection_opens_in=120.0, selection_deadline_in=160.0),
            max_open_wait=30.0,
        )
        self.assertFalse(ok)
        self.assertTrue(why.startswith("wait_open"))

        # Selecting almost closed -> skip
        ok, _ = watch.is_start_ready(
            GameStatus(SELECTING, day=-1, selection_opens_in=0.0, selection_deadline_in=2.0, selection_limit=40.0),
            min_select_left=5.0,
        )
        self.assertFalse(ok)

        # Short local test selection window (4s total, 3.5s left) -> allowed via effective_min
        ok, _ = watch.is_start_ready(
            GameStatus(SELECTING, day=-1, selection_opens_in=0.0, selection_deadline_in=3.5, selection_limit=4.0),
            min_select_left=5.0,
        )
        self.assertTrue(ok)

        # In progress day 0: off by default, allowed with allow_day0
        d0 = GameStatus(IN_PROGRESS, day=0, day_deadline_in=30.0)
        self.assertFalse(watch.is_start_ready(d0, allow_day0=False)[0])
        self.assertTrue(watch.is_start_ready(d0, allow_day0=True)[0])

        # Midgame / finished blocked unless allow_midgame
        d3 = GameStatus(IN_PROGRESS, day=3, day_deadline_in=30.0)
        self.assertFalse(watch.is_start_ready(d3, allow_day0=True, allow_midgame=False)[0])
        self.assertTrue(watch.is_start_ready(d3, allow_midgame=True)[0])
        self.assertFalse(watch.is_start_ready(GameStatus(FINISHED, day=5), allow_midgame=True)[0])

    def test_pick_ready_prioritizes_untested_maps_then_oldest_done(self):
        args = watch.parse_args([])
        tok = TeamToken(var="TEST_DAU_01", value="x", env_path=".env", team_id=97)
        state = watch.WatcherState(args=args, token=tok)
        r1 = GameRef("id-1", "Q01", 14, "Mock Contest", CONTEST)
        r2 = GameRef("id-2", "Q02", 14, "Mock Contest", CONTEST)
        r3 = GameRef("id-3", "Q03", 14, "Mock Contest", CONTEST)
        state.run_counts["id-1"] = 2
        state.run_counts["id-2"] = 0
        state.run_counts["id-3"] = 1
        state.last_done_at["id-1"] = 100.0
        state.last_done_at["id-3"] = 50.0
        st_sel = GameStatus(SELECTING, day=-1, selection_opens_in=0.0)
        st_d0 = GameStatus(IN_PROGRESS, day=0)
        ordered = state.pick_ready([
            (r1, st_sel, "selecting"),
            (r3, st_d0, "day0"),
            (r2, st_sel, "selecting"),
        ])
        self.assertEqual([r.question for r, _ in ordered], ["Q02", "Q03", "Q01"])

    def test_build_child_command_never_passes_live(self):
        args = watch.parse_args(["--match", "14", "--planner", "contest", "--search-seconds", "12"])
        self.assertEqual(args.out_dir, os.path.join("experiments", "mock_watch"))
        ref = GameRef("gid-1", "Q18", 14, "Mock Contest", CONTEST)
        cmd = watch.build_child_command(args, ref, "TEST_DAU_01", "/tmp/x-summary.json", "Mock Contest/Q18")
        self.assertNotIn("--live", cmd)
        self.assertIn("--token-env", cmd)
        self.assertIn("TEST_DAU_01", cmd)
        self.assertIn("--planner", cmd)
        self.assertIn("12.0", cmd)

    def test_rejects_live_token_variable(self):
        args = watch.parse_args(["--token-env", "TOKEN"])
        logs = []
        self.assertEqual(watch.run_watch(args, log=logs.append), 2)
        self.assertTrue(any("TOKEN" in msg for msg in logs))

    def test_auto_picks_available_test_var_and_handles_missing_token_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = os.path.join(tmp, ".env")
            with open(env_path, "w", encoding="utf-8") as fh:
                fh.write("TOKEN=live_tok\nTEST_DAU_02=test2_tok\n")
            self.assertEqual(watch._choose_test_token_var(env_path, None), "TEST_DAU_02")
            self.assertEqual(watch._choose_test_token_var(env_path, "TEST_DAU_01"), "TEST_DAU_01")

            args = watch.parse_args(["--env", env_path, "--token-env", "TEST_DAU_01"])
            logs = []
            self.assertEqual(watch.run_watch(args, log=logs.append), 2)
            self.assertTrue(any("TEST_DAU_01" in msg for msg in logs))

    def test_analyze_run_and_build_report_shows_per_day_gaps_against_top1(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = os.path.join(tmp, "watch-q03")
            sum_path = base + "-summary.json"
            rep_path = base + "-replay.json"
            summary = {
                "game_id": "gid-3",
                "team_id": 97,
                "score": {"L": 20, "D": 200, "Q": 790, "rank": 2, "teams": 61},
                "result": {
                    "ranking": ["61", "97"],
                    "detail": {
                        "61": {"distinct_types": 20, "cumulative_daily_types": 200, "total_servings": 879, "cumulative_response_time": 271.0},
                        "97": {"distinct_types": 20, "cumulative_daily_types": 200, "total_servings": 790, "cumulative_response_time": 83.0},
                    },
                },
                "replay_check": {"ok": True, "days_with_mismatch": []},
            }
            replay = {
                "days": [
                    {"day": 0, "steps": 117, "teams": [{"team_id": 61, "types": 20, "servings": 68}, {"team_id": 97, "types": 20, "servings": 66}]},
                    {"day": 1, "steps": 132, "teams": [{"team_id": 61, "types": 20, "servings": 80}, {"team_id": 97, "types": 20, "servings": 72}]},
                ]
            }
            with open(sum_path, "w", encoding="utf-8") as fh:
                json.dump(summary, fh)
            with open(rep_path, "w", encoding="utf-8") as fh:
                json.dump(replay, fh)

            ref = GameRef("gid-3", "Q03", 14, "Mock Contest", CONTEST)
            rec = watch.analyze_run(ref, sum_path, base + ".log", 0, "TEST_DAU_01", 100.0, 183.0)
            self.assertEqual(rec["q_gap_vs_top"], -89)
            self.assertEqual([g["q_diff"] for g in rec["day_gaps"]], [-2, -8])
            line = watch.format_run_line(rec)
            self.assertIn("THUA Team 61", line)
            self.assertIn("D0:-2Q", line)
            self.assertIn("D1:-8Q", line)

            payload, md = watch.build_report([rec], {"match_label": "trận 14", "url": "https://example", "token_var": "TEST_DAU_01"})
            self.assertEqual(payload["by_question"][0]["losses"], 1)
            self.assertIn("| Q03 |", md)
            self.assertIn("Team 61 (20/200/879)", md)

    def test_sync_cycle_rotates_all_maps_and_unblocks_after_cycle_timeout(self):
        args = watch.parse_args([])
        tok = TeamToken(var="TEST_DAU_01", value="x", env_path=".env", team_id=97)
        logs = []
        state = watch.WatcherState(args=args, token=tok, log=logs.append, last_cycle_advance_at=100.0)
        r1 = GameRef("id-1", "Q01", 14, "Mock Contest", CONTEST)
        r2 = GameRef("id-2", "Q02", 14, "Mock Contest", CONTEST)
        r3 = GameRef("id-3", "Q03", 14, "Mock Contest", CONTEST)
        refs = [r1, r2, r3]

        state.done_in_cycle.add("id-2")
        state.sync_cycle(refs, cycle_timeout=720.0, now=150.0)
        self.assertEqual(state.cycle_num, 1)
        self.assertIn("id-2", state.done_in_cycle)

        # Completing all remaining maps advances to cycle 2 and unlocks id-2 again.
        state.done_in_cycle.update({"id-1", "id-3"})
        state.sync_cycle(refs, cycle_timeout=720.0, now=200.0)
        self.assertEqual(state.cycle_num, 2)
        self.assertEqual(state.done_in_cycle, set())

        # If one map stays disabled beyond cycle_timeout, unlock the cycle anyway.
        state.done_in_cycle.add("id-2")
        state.last_cycle_advance_at = 200.0
        state.sync_cycle(refs, cycle_timeout=720.0, now=950.0)
        self.assertEqual(state.cycle_num, 3)
        self.assertEqual(state.done_in_cycle, set())

        # Default cycle_timeout=0.0 never resets early: must finish all maps first.
        default_args = watch.parse_args([])
        self.assertEqual(default_args.cycle_timeout, 0.0)
        strict_state = watch.WatcherState(args=default_args, token=tok, log=logs.append, last_cycle_advance_at=100.0)
        strict_state.done_in_cycle.update({"id-1", "id-2"})
        strict_state.sync_cycle(refs, cycle_timeout=default_args.cycle_timeout, now=10000.0)
        self.assertEqual(strict_state.cycle_num, 1)
        self.assertEqual(strict_state.done_in_cycle, {"id-1", "id-2"})
        strict_state.done_in_cycle.add("id-3")
        strict_state.sync_cycle(refs, cycle_timeout=default_args.cycle_timeout, now=10005.0)
        self.assertEqual(strict_state.cycle_num, 2)
        self.assertEqual(strict_state.done_in_cycle, set())


class AutoMockWatchEndToEndTest(unittest.TestCase):
    def setUp(self):
        self.world = WebWorld([(77, "DAU 1")])
        self.httpd, _, self.url = serve_web(self.world)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.env = os.path.join(self.dir, ".env")
        tok = self.world.issue_token(77)
        with open(self.env, "w", encoding="utf-8") as fh:
            fh.write(f"TEST_DAU_01={tok}\n")

    def test_e2e_watches_all_questions_in_match_14_and_writes_report(self):
        q1 = self.world.add_question("Q01", _small_config(), 14, "Mock Contest",
                                     selection_seconds=3.0, pre_window=1.0)
        q2 = self.world.add_question("Q02", _small_config(), 14, "Mock Contest",
                                     selection_seconds=3.0, pre_window=1.5)
        rep_json = os.path.join(self.dir, "report.json")
        rep_md = os.path.join(self.dir, "report.md")
        args = watch.parse_args([
            "--url", self.url,
            "--env", self.env,
            "--token-env", "TEST_DAU_01",
            "--match", "14",
            "--questions", "all",
            "--jobs", "2",
            "--once-per-question",
            "--max-open-wait", "30",
            "--poll-seconds", "0.25",
            "--refresh-seconds", "1.0",
            "--search-seconds", "0.5",
            "--role-seconds", "0.3",
            "--net-margin", "0.3",
            "--out-dir", os.path.join(self.dir, "replays"),
            "--report-json", rep_json,
            "--report-md", rep_md,
        ])
        logs = []
        code = watch.run_watch(args, log=logs.append)
        self.assertEqual(code, 0)
        for qid in (q1, q2):
            team = self.world.contests[qid].board.teams[77]
            self.assertTrue(team.types_selected, f"{qid} missed selection")
            self.assertEqual(team.days_submitted, 2)

        with open(rep_json, encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertEqual(report["total_runs"], 2)
        questions_seen = {row["question"] for row in report["by_question"]}
        self.assertEqual(questions_seen, {"Q01", "Q02"})
        for run in report["runs"]:
            self.assertEqual(run["exit_code"], 0)
            self.assertEqual(run["mismatch_days"], [])
        self.assertTrue(os.path.isfile(rep_md))
        with open(rep_md, encoding="utf-8") as fh:
            md_text = fh.read()
        self.assertIn("Q01", md_text)
        self.assertIn("Q02", md_text)

    def test_e2e_distinct_cycle_skips_fast_reset_q02_to_catch_other_maps(self):
        # Q02 resets fast (every 5s), while Q01 opens later at 7s; jobs=1 must still test both.
        self.world.add_question("Q02", _small_config(days=1, day_seconds=1.0), 14, "Mock Contest",
                                selection_seconds=2.5, pre_window=0.5, auto_reset=5.0)
        self.world.add_question("Q01", _small_config(days=1, day_seconds=1.0), 14, "Mock Contest",
                                selection_seconds=3.0, pre_window=7.0)
        rep_json = os.path.join(self.dir, "cycle-report.json")
        rep_md = os.path.join(self.dir, "cycle-report.md")
        args = watch.parse_args([
            "--url", self.url,
            "--env", self.env,
            "--token-env", "TEST_DAU_01",
            "--match", "14",
            "--questions", "all",
            "--jobs", "1",
            "--max-runs", "2",
            "--cooldown-seconds", "0.1",
            "--max-open-wait", "2",
            "--poll-seconds", "0.25",
            "--refresh-seconds", "1.0",
            "--search-seconds", "0.3",
            "--role-seconds", "0.2",
            "--net-margin", "0.2",
            "--out-dir", os.path.join(self.dir, "cycle-replays"),
            "--report-json", rep_json,
            "--report-md", rep_md,
        ])
        code = watch.run_watch(args, log=lambda _: None)
        self.assertEqual(code, 0)
        with open(rep_json, encoding="utf-8") as fh:
            report = json.load(fh)
        self.assertEqual(report["total_runs"], 2)
        self.assertEqual({row["question"] for row in report["by_question"]}, {"Q01", "Q02"})


if __name__ == "__main__":
    unittest.main()
