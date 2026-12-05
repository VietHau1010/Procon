"""Replay accepted contest plans through the V1.0 segment pass."""

import argparse
import json
import statistics
import time
from pathlib import Path

from ..model import DayState, MatchConfig
from ..planner_contest.decoder import Decoded
from ..planner_contest.detours import polish_same_state
from ..planner_contest.engine import make_context
from ..planner_contest.objective import score_day
from ..simulator import run_day


def measure(path):
    summary = json.loads(path.with_name(path.stem + "-summary.json").read_text(encoding="utf-8"))
    replay = json.loads(path.with_name(path.stem + "-replay.json").read_text(encoding="utf-8"))
    states = {}
    cfg = None
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            payload = row.get("response") or {}
            if row.get("path") == "/api/game/config" and payload.get("map"):
                cfg = MatchConfig.from_json(payload)
            if row.get("path") == "/api/game/day" and "day" in payload:
                states[payload["day"]] = payload
    visited, daily, portions = set(), 0, 0
    elapsed, gains = [], []
    stocks = [s.stocks for s in cfg.spots]
    for day in range(cfg.n_days):
        state = DayState.from_json(states[day], summary["roles"], cfg.width, cfg.fuel_limits)
        ctx = make_context(cfg, day, state.agents, state.road_status, stocks, visited)
        team = next(t for t in replay["days"][day]["teams"] if str(t["team_id"]) == str(summary["team_id"]))
        frames = team["frames"]
        plan = []
        for aid, agent in enumerate(ctx.agents):
            cell, tick, actions = agent.pos, 0, []
            for frame in frames[1:]:
                dest = frame["agents"][aid]["cell"]
                if dest == cell:
                    continue
                slack = frame["step"] - tick - ctx.step_cost_of[cell]
                assert slack >= 0
                if slack:
                    actions.append(-slack)
                actions.append(cfg.dir_index[cell][dest])
                cell, tick = dest, frame["step"]
            if tick < ctx.steps:
                actions.append(tick - ctx.steps)
            plan.append(actions)
        trace = []
        original = run_day(cfg, ctx.steps, ctx.agents, plan, stocks, state.road_status,
                           trace=trace, strict_fuel=True)
        assert original.ok and original.servings == team["servings"]
        assert len(trace) == len(frames)
        for (tick, cells, fuels), frame in zip(trace, frames):
            assert tick == frame["step"] and cells == [a["cell"] for a in frame["agents"]]
            assert fuels == [a["fuel"] for a in frame["agents"]]
        before = Decoded(plan, original, score_day(ctx, original))
        start = time.monotonic()
        after = polish_same_state(ctx, before)
        elapsed.append(1000 * (time.monotonic() - start))
        out = run_day(cfg, ctx.steps, ctx.agents, after.plan, stocks, state.road_status,
                      strict_fuel=True)
        assert out.ok and out.brands == original.brands
        assert out.end_pos == original.end_pos and out.end_fuel == original.end_fuel
        assert all(out.stay.get(c, 0) == original.stay.get(c, 0) for c in cfg.road_cells)
        assert out.servings >= original.servings
        gains.append(out.servings - original.servings)
        visited.update(out.brands)
        daily += len(out.brands)
        portions += original.servings
    score = summary["score"]
    assert (len(visited), daily, portions) == (score["L"], score["D"], score["Q"])
    print(path.stem, (len(visited), daily, portions), gains, "new Q", portions + sum(gains))
    return elapsed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    durations = []
    for log in parser.parse_args().logs:
        durations.extend(measure(log))
    print("ms median/p95/max", statistics.median(durations),
          sorted(durations)[(95 * len(durations) + 99) // 100 - 1], max(durations))
