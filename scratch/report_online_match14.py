"""Audit full DAU 2 results against server frames, the 24/11 baseline and daily bounds."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hexudon.model import AgentState, MatchConfig
from hexudon.client.replay_check import check
from hexudon.planner_contest.bounds import day_bounds
from hexudon.planner_contest.engine import make_context


def read(path):
    return json.loads(path.read_bytes())


def inspect_run(path, result, config, bound_seconds):
    replay = read(path.with_name(path.name.replace("-summary.json", "-replay.json")))
    days = sorted(replay["days"], key=lambda day: day["day"])
    if [d["day"] for d in days] != list(range(config.n_days)):
        raise ValueError(f"Incomplete server replay: {path}")
    qs, limits, types = [], [], []
    for day in days:
        team = next(t for t in day["teams"] if str(t["team_id"]) == "78")
        frames = sorted(team["frames"], key=lambda f: f["step"])
        if (not team.get("submitted") or frames[0]["step"] != 0
                or frames[-1]["step"] != day["steps"]):
            raise ValueError(f"Missing submitted day or terminal frames: {path}")
        agents = [AgentState(k, a["cell"], a["fuel"]) for k, a in zip(team["kinds"], frames[0]["agents"])]
        roads = {int(c): s for c, s in day["road_condition"].items()}
        ctx = make_context(config, day["day"], agents, roads, [s.stocks for s in config.spots], set(),
                           steps_override=day["steps"])
        upper = day_bounds(ctx)["servings"]
        q = frames[-1]["servings"]
        if bound_seconds and upper > q:
            from hexudon.offline.route_bound import serving_bound
            upper = serving_bound(ctx, upper, bound_seconds)
        if q != team["servings"] or q > upper:
            raise ValueError(f"Invalid Q or upper bound: {path}, day {day['day'] + 1}")
        qs.append(q)
        types.append(frames[-1]["types"])
        limits.append(upper)
    if (sum(qs), sum(types)) != (result["score"]["Q"], result["score"]["D"]):
        raise ValueError(f"Official total mismatch: {path}")
    return qs, limits


def verify_attempts(path, cfg):
    """Match the actual movements to locally attempted plans after a lost ACK."""
    attempts = {}
    log = path.with_name(path.name.replace("-summary.json", ".jsonl"))
    with log.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if "plan" in row and "day" in row:
                attempts.setdefault(row["day"], []).append(row["plan"])
    replay = read(path.with_name(path.name.replace("-summary.json", "-replay.json")))
    for day in replay["days"]:
        team = next((t for t in day["teams"] if str(t["team_id"]) == "78"), {})
        frames = team.get("frames", [])
        if (not team.get("submitted") or len(frames) != day["steps"] + 1
                or {f["step"] for f in frames} != set(range(day["steps"] + 1))
                or any(len(f.get("agents", [])) != cfg.n_agents
                       or any(a.get("cell") is None or a.get("fuel") is None for a in f["agents"])
                       for f in frames)):
            return False
        d = day["day"]
        if not any(check(cfg, 78, {"days": [day]}, {d: plan}).ok for plan in reversed(attempts.get(d, []))):
            return False
    return len(replay["days"]) == cfg.n_days


def audit_run(path, summary, ref, bound_seconds=0):
    cfg = MatchConfig.from_json(ref["config"])
    score = summary.get("score") or {}
    if (str(summary.get("team_id")) != "78" or summary.get("mode") != "contest"
            or summary.get("replay_days") != cfg.n_days or score.get("days_submitted") != cfg.n_days):
        return None
    checked = summary.get("replay_check") or {}
    acked = (summary.get("accepted_days") == list(range(cfg.n_days))
             and checked.get("days_checked") == cfg.n_days and checked.get("ok") is True)
    if not acked and not verify_attempts(path, cfg):
        return None
    q, bounds = inspect_run(path, summary, cfg, bound_seconds)
    return dict(score=score, q=q, upper=bounds, reference=[r["servings"] for r in ref["days"]], acked=acked)


def report(since, bound_seconds=0, latest=False, maps=None):
    rows = []
    seen = set()
    for path in sorted((ROOT / "replays").glob("contest-m14-Q*-t78-*-summary.json"), reverse=latest):
        name = path.name.split("-")[2]
        if (maps and name not in maps) or (latest and name in seen):
            continue
        stamp = path.name.split("-t78-")[1].removesuffix("-summary.json")
        if stamp < since:
            continue
        summary = read(path)
        ref_path = ROOT / "data/mock_references" / (summary["game_id"] + ".json")
        ref = read(ref_path)
        verified = audit_run(path, summary, ref, bound_seconds)
        if verified is None:
            continue
        seen.add(name)
        old = read(ROOT / "artifacts/q-daily-20261124" / ref_path.name)
        base = [d["baseline_servings"] for d in old["days"]]
        rows.append(dict(map=path.name.split("-")[2], stamp=stamp, baseline=base,
                         summary=path.relative_to(ROOT).as_posix(), **verified))
    return sorted(rows, key=lambda r: (r["map"], r["stamp"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", required=True, help="First run timestamp (YYYYMMDD-HHMMSS)")
    parser.add_argument("--bound-seconds", type=float, default=0, help="Optional MIP time per patrol (SciPy)")
    parser.add_argument("--latest", action="store_true", help="Last verified full run per map")
    parser.add_argument("--maps", nargs="+", help="Restrict the audit to named maps")
    args = parser.parse_args()
    print(json.dumps(report(args.since, args.bound_seconds, args.latest, args.maps), ensure_ascii=False, indent=2))
