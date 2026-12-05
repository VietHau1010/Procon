"""Tự động canh và test liên tục tất cả các map đang mở trên Mock Contest (mặc định match 14).

Ví dụ:
    python scripts/auto_mock_watch.py
    python scripts/auto_mock_watch.py --match 14 --jobs 2 --allow-day0
    python scripts/auto_mock_watch.py --match 14 --questions Q01,Q03,Q18 --once-per-question
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from hexudon.cli import _utf8_streams
from hexudon.client.net import load_env
from hexudon.client.tokens import DEFAULT_TEST_VAR, TeamToken, TokenError, pick_tokens
from hexudon.client.web_api import DEFAULT_URL, FINISHED, IN_PROGRESS, SELECTING, GameStatus, WebApi
from hexudon.client.web_games import CONTEST, GameRef, ResolveError, fetch_questions, resolve
from hexudon.client.web_runner import MAX_CHILD_FAILURES, make_api, question_status, slug
from hexudon.procs import child_env, detached_kwargs, install_break_as_interrupt


Log = Callable[[str], None]


def _default_log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def _auto_arg(value: Optional[float]) -> str:
    return "auto" if value is None else repr(float(value))


def filter_questions(refs: Sequence[GameRef], raw_filter: str) -> List[GameRef]:
    """Lọc danh sách câu theo 'all' hoặc danh sách tên câu / game_id phân tách dấu phẩy."""
    text = (raw_filter or "all").strip()
    if not text or text.lower() == "all":
        return list(refs)
    wanted = {part.strip().casefold() for part in text.split(",") if part.strip()}
    return [
        r for r in refs
        if (r.question or "").casefold() in wanted or r.game_id.casefold() in wanted
    ]


def is_start_ready(
    st: GameStatus,
    *,
    max_open_wait: float = 30.0,
    min_select_left: float = 5.0,
    allow_day0: bool = False,
    allow_midgame: bool = False,
) -> Tuple[bool, str]:
    """Chỉ kích hoạt khi câu sắp/đang chọn xe hoặc vừa vào đầu ngày 0."""
    if st.status == SELECTING:
        opens_in = float(st.selection_opens_in or 0.0)
        if opens_in > max_open_wait:
            return False, f"wait_open:{opens_in:.0f}s"
        eff_min = (
            min(min_select_left, 0.5 * float(st.selection_limit))
            if st.selection_limit and st.selection_limit > 0
            else min_select_left
        )
        if st.selection_deadline_in is not None and st.selection_deadline_in < eff_min:
            return False, f"select_closing:{st.selection_deadline_in:.1f}s"
        return True, "selecting"
    if st.status == IN_PROGRESS:
        if allow_midgame:
            return True, f"midgame_d{st.day}"
        if allow_day0 and st.day == 0:
            if st.day_deadline_in is not None and st.day_deadline_in < 15.0:
                return False, f"day0_closing:{st.day_deadline_in:.1f}s"
            return True, "day0"
        return False, f"in_progress_d{st.day}"
    return False, st.status or "unknown"


def _read_json(path: str) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _replay_path_for(summary_path: str) -> str:
    if summary_path.endswith("-summary.json"):
        return summary_path[:-len("-summary.json")] + "-replay.json"
    return summary_path + "-replay.json"


def analyze_run(
    ref: GameRef,
    summary_path: str,
    log_path: str,
    exit_code: int,
    token_var: str,
    started_at: float,
    finished_at: float,
) -> dict:
    """Đọc summary + replay để chấm kết quả, kiểm lệch simulator và chênh lệch Q vs Top 1."""
    summary = _read_json(summary_path) or {}
    score = summary.get("score") or {}
    result = summary.get("result") or {}
    detail = result.get("detail") or {}
    ranking = [str(x) for x in (result.get("ranking") or [])]

    team_id = summary.get("team_id")
    our_key = str(team_id) if team_id is not None else None
    our_detail = detail.get(our_key) if our_key else {}
    if not isinstance(our_detail, dict):
        our_detail = {}

    top_team_id = ranking[0] if ranking else None
    top_detail = detail.get(top_team_id) if top_team_id else {}
    if not isinstance(top_detail, dict):
        top_detail = {}

    top_score = None
    if top_team_id is not None and top_detail:
        top_score = {
            "team_id": top_team_id,
            "L": int(top_detail.get("distinct_types") or 0),
            "D": int(top_detail.get("cumulative_daily_types") or 0),
            "Q": int(top_detail.get("total_servings") or 0),
            "resp": top_detail.get("cumulative_response_time"),
        }

    replay_check = summary.get("replay_check") or {}
    mismatch_days = replay_check.get("days_with_mismatch")
    replay_ok = replay_check.get("ok")

    day_gaps = []
    replay_data = _read_json(_replay_path_for(summary_path))
    if isinstance(replay_data, dict) and our_key and top_team_id:
        for d in replay_data.get("days") or []:
            teams_by_id = {str(t.get("team_id")): t for t in (d.get("teams") or [])}
            ours_t = teams_by_id.get(our_key)
            top_t = teams_by_id.get(top_team_id)
            if not ours_t or not top_t:
                continue
            our_d = int(ours_t.get("types") or 0)
            top_d = int(top_t.get("types") or 0)
            our_q = int(ours_t.get("servings") or 0)
            top_q = int(top_t.get("servings") or 0)
            day_gaps.append({
                "day": int(d.get("day", len(day_gaps))),
                "steps": int(d.get("steps") or 0),
                "our_D": our_d,
                "top_D": top_d,
                "our_Q": our_q,
                "top_Q": top_q,
                "q_diff": our_q - top_q,
            })

    rank = score.get("rank")
    q_gap_total = None
    if score and top_score and top_team_id != our_key:
        q_gap_total = int(score.get("Q") or 0) - top_score["Q"]

    return {
        "question": ref.question or ref.game_id[:8],
        "game_id": ref.game_id,
        "match_id": ref.match_id,
        "match_name": ref.match_name,
        "token_var": token_var,
        "team_id": team_id,
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_s": round(max(0.0, finished_at - started_at), 2),
        "exit_code": exit_code,
        "L": score.get("L"),
        "D": score.get("D"),
        "Q": score.get("Q"),
        "rank": rank,
        "teams": score.get("teams"),
        "resp": our_detail.get("cumulative_response_time"),
        "top_team": top_score,
        "q_gap_vs_top": q_gap_total,
        "day_gaps": day_gaps,
        "replay_ok": replay_ok,
        "mismatch_days": mismatch_days,
        "summary_path": summary_path,
        "log_path": log_path,
    }


def format_run_line(rec: dict) -> str:
    """Một dòng log dễ đọc ngay khi câu vừa chạy xong."""
    qname = rec.get("question", "?")
    if rec.get("Q") is None:
        return (
            f"[{qname}] XONG KHÔNG CÓ ĐIỂM (exit={rec.get('exit_code')}, "
            f"log={rec.get('log_path')})"
        )
    rank = rec.get("rank")
    teams = rec.get("teams")
    top = rec.get("top_team")
    sim_note = (
        "sim=OK"
        if rec.get("mismatch_days") == []
        else f"sim=LỆCH({len(rec['mismatch_days'])})"
        if rec.get("mismatch_days")
        else "sim=?"
    )
    base = (
        f"[{qname}] L={rec['L']} D={rec['D']} Q={rec['Q']} | "
        f"hạng {rank}/{teams} | {sim_note} | {rec['duration_s']:.0f}s"
    )
    if rank and rank > 1 and top:
        worse_days = [
            f"D{row['day']}:{row['q_diff']:+d}Q"
            for row in (rec.get("day_gaps") or [])
            if row["q_diff"] < 0 or row["our_D"] < row["top_D"]
        ]
        gap_txt = ", ".join(worse_days[:6]) if worse_days else "khác L/resp"
        return (
            f"{base} | THUA Team {top['team_id']} "
            f"({top['L']}/{top['D']}/{top['Q']}, gap={rec['q_gap_vs_top']:+d}Q: {gap_txt})"
        )
    return base


def build_report(runs: Sequence[dict], meta: dict) -> Tuple[dict, str]:
    """Tổng hợp báo cáo JSON và bảng Markdown theo từng câu + lịch sử các lần chạy."""
    by_question: Dict[str, dict] = {}
    for rec in runs:
        q = rec["question"]
        entry = by_question.setdefault(
            q,
            {
                "question": q,
                "game_id": rec["game_id"],
                "runs": 0,
                "wins": 0,
                "losses": 0,
                "sim_mismatches": 0,
                "best_score": None,
                "latest": None,
            },
        )
        entry["runs"] += 1
        entry["latest"] = rec
        if rec.get("rank") == 1:
            entry["wins"] += 1
        elif rec.get("rank") is not None and rec["rank"] > 1:
            entry["losses"] += 1
        if rec.get("mismatch_days"):
            entry["sim_mismatches"] += 1
        if rec.get("Q") is not None:
            triple = (int(rec["L"] or 0), int(rec["D"] or 0), int(rec["Q"] or 0))
            if entry["best_score"] is None or triple > tuple(entry["best_score"]):
                entry["best_score"] = list(triple)

    payload = {
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "meta": meta,
        "total_runs": len(runs),
        "by_question": list(by_question.values()),
        "runs": list(runs),
    }

    lines = [
        f"# Mock Watch Report — {meta.get('match_label', 'Match')}",
        "",
        f"- Cập nhật: `{payload['updated_at']}`",
        f"- URL: `{meta.get('url', '')}` | Token: `{meta.get('token_var', '')}` | Tổng lượt xong: **{len(runs)}**",
        "",
        "## Tổng hợp theo từng map",
        "",
        "| Map | Lượt | Hạng 1 | Thua | Lần gần nhất (L/D/Q) | Hạng gần nhất | Gap vs Top 1 | Lệch sim |",
        "|---|---:|---:|---:|---|---|---|---|",
    ]
    for q in sorted(by_question):
        info = by_question[q]
        lat = info["latest"]
        score_s = f"{lat['L']}/{lat['D']}/{lat['Q']}" if lat.get("Q") is not None else "-"
        rank_s = f"{lat['rank']}/{lat['teams']}" if lat.get("rank") is not None else "-"
        gap_s = f"{lat['q_gap_vs_top']:+d} Q" if lat.get("q_gap_vs_top") is not None else ("#1" if lat.get("rank") == 1 else "-")
        lines.append(
            f"| {q} | {info['runs']} | {info['wins']} | {info['losses']} | "
            f"{score_s} | {rank_s} | {gap_s} | {info['sim_mismatches']} |"
        )

    lines.extend([
        "",
        "## Lịch sử chi tiết các lượt gần nhất",
        "",
        "| Thời điểm | Map | Điểm (L/D/Q) | Hạng | Đối thủ Top 1 | Ngày thua Q | Summary |",
        "|---|---|---|---|---|---|---|",
    ])
    for rec in runs[-30:][::-1]:
        ts = time.strftime("%H:%M:%S", time.localtime(rec["finished_at"]))
        score_s = f"{rec['L']}/{rec['D']}/{rec['Q']}" if rec.get("Q") is not None else f"err({rec.get('exit_code')})"
        rank_s = f"{rec['rank']}/{rec['teams']}" if rec.get("rank") is not None else "-"
        top = rec.get("top_team")
        top_s = f"Team {top['team_id']} ({top['L']}/{top['D']}/{top['Q']})" if top else "-"
        worse = ", ".join(
            f"D{row['day']}:{row['q_diff']:+d}"
            for row in (rec.get("day_gaps") or [])
            if row["q_diff"] < 0 or row["our_D"] < row["top_D"]
        ) or ("-" if rec.get("rank") == 1 else "")
        lines.append(
            f"| {ts} | {rec['question']} | {score_s} | {rank_s} | {top_s} | {worse} | `{os.path.basename(rec['summary_path'])}` |"
        )
    return payload, "\n".join(lines) + "\n"


def write_reports(runs: Sequence[dict], meta: dict, report_json: str, report_md: str) -> None:
    payload, md_text = build_report(runs, meta)
    for path, content in (
        (report_json, json.dumps(payload, ensure_ascii=False, indent=2)),
        (report_md, md_text),
    ):
        if not path:
            continue
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)


def build_child_command(args, ref: GameRef, token_var: str, summary_path: str, label: str) -> List[str]:
    """Dựng lệnh chạy bot an toàn (tuyệt đối không gắn --live)."""
    cmd = [
        sys.executable, "-m", "hexudon", "web",
        "--game", ref.game_id,
        "--label", label,
        "--summary", summary_path,
        "--url", args.url,
        "--env", os.path.abspath(args.env),
        "--token-env", token_var,
        "--timeout", repr(float(args.timeout)),
        "--net-margin", repr(float(args.net_margin)),
        "--poll-seconds", repr(float(args.poll_seconds)),
        "--give-up-seconds", repr(float(args.give_up_seconds)),
        "--seed", str(args.seed),
        "--search-seconds", _auto_arg(args.search_seconds),
        "--role-seconds", _auto_arg(args.role_seconds),
        "--planner", args.planner,
    ]
    if getattr(args, "weights_run", None):
        cmd += ["--weights-run", os.path.abspath(args.weights_run)]
    return cmd


@dataclass
class ActiveChild:
    ref: GameRef
    proc: subprocess.Popen
    summary_path: str
    log_path: str
    started_at: float


@dataclass
class WatcherState:
    args: argparse.Namespace
    token: TeamToken
    log: Log = field(default=_default_log)
    active: Dict[str, ActiveChild] = field(default_factory=dict)
    failures: Dict[str, int] = field(default_factory=dict)
    run_counts: Dict[str, int] = field(default_factory=dict)
    last_done_at: Dict[str, float] = field(default_factory=dict)
    cooldown_until: Dict[str, float] = field(default_factory=dict)
    done_in_cycle: set = field(default_factory=set)
    cycle_num: int = 1
    last_cycle_advance_at: float = field(default_factory=time.monotonic)
    runs: List[dict] = field(default_factory=list)
    stopping: bool = False

    def is_blocked(self, game_id: str) -> bool:
        return self.failures.get(game_id, 0) >= MAX_CHILD_FAILURES

    def sync_cycle(self, refs: Sequence[GameRef], cycle_timeout: float, now: Optional[float] = None) -> None:
        """Xoay vòng qua đủ mọi map rồi mới lặp lại map đã chạy; tự mở khóa nếu map khác bị tắt."""
        if getattr(self.args, "allow_repeat", False):
            return
        now_t = time.monotonic() if now is None else now
        eligible = {r.game_id for r in refs if not self.is_blocked(r.game_id)}
        if not eligible or not self.done_in_cycle:
            return
        if eligible.issubset(self.done_in_cycle):
            self.done_in_cycle.clear()
            self.cycle_num += 1
            self.last_cycle_advance_at = now_t
            self.log(f"Hoàn thành vòng {self.cycle_num - 1} đủ {len(eligible)} map — bắt đầu vòng {self.cycle_num}")
            return
        if not self.active and cycle_timeout > 0 and (now_t - self.last_cycle_advance_at) >= cycle_timeout:
            pending = [
                r.question or r.game_id[:8]
                for r in refs
                if r.game_id in eligible and r.game_id not in self.done_in_cycle
            ]
            self.log(
                f"Quá {cycle_timeout:.0f}s chưa thấy các map còn lại mở ({', '.join(pending)}) — chuyển sang vòng {self.cycle_num + 1}"
            )
            self.done_in_cycle.clear()
            self.cycle_num += 1
            self.last_cycle_advance_at = now_t

    def spawn(self, ref: GameRef, reason: str) -> ActiveChild:
        label = f"{ref.match_name}/{ref.question}" if ref.question else ref.game_id[:8]
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out_dir = os.path.abspath(self.args.out_dir)
        os.makedirs(out_dir, exist_ok=True)
        base = os.path.join(out_dir, f"watch-{slug(label)}-{slug(self.token.var)}-{stamp}")
        summary_path = base + "-summary.json"
        log_path = base + ".log"
        cmd = build_child_command(self.args, ref, self.token.var, summary_path, label)
        with open(log_path, "a", encoding="utf-8") as fh:
            proc = subprocess.Popen(
                cmd, stdout=fh, stderr=subprocess.STDOUT, cwd=str(PROJECT_ROOT),
                env=child_env(str(PROJECT_ROOT)), **detached_kwargs(),
            )
        child = ActiveChild(ref=ref, proc=proc, summary_path=summary_path,
                            log_path=log_path, started_at=time.monotonic())
        self.active[ref.game_id] = child
        self.done_in_cycle.add(ref.game_id)
        self.last_cycle_advance_at = time.monotonic()
        self.log(f"BẮT ĐẦU {label} ({reason}) — log: {log_path}")
        return child

    def reap(self, meta: dict) -> List[dict]:
        finished: List[dict] = []
        now_wall = time.time()
        now_mono = time.monotonic()
        for gid, child in list(self.active.items()):
            code = child.proc.poll()
            if code is None:
                continue
            del self.active[gid]
            self.failures[gid] = 0 if code == 0 else self.failures.get(gid, 0) + 1
            if code != 0 and not self.is_blocked(gid):
                self.done_in_cycle.discard(gid)
            self.run_counts[gid] = self.run_counts.get(gid, 0) + 1
            self.last_done_at[gid] = now_mono
            self.cooldown_until[gid] = now_mono + float(self.args.cooldown_seconds)
            rec = analyze_run(
                child.ref, child.summary_path, child.log_path, code, self.token.var,
                now_wall - max(0.0, now_mono - child.started_at), now_wall,
            )
            self.runs.append(rec)
            finished.append(rec)
            self.log(format_run_line(rec))
            if self.failures[gid] == MAX_CHILD_FAILURES:
                self.log(f"{child.ref.label()} lỗi {MAX_CHILD_FAILURES} lần liên tiếp — tạm khóa tự mở lại")
        if finished:
            write_reports(self.runs, meta, self.args.report_json, self.args.report_md)
        return finished

    def terminate_all(self, meta: dict, grace: float = 5.0) -> None:
        for child in self.active.values():
            if child.proc.poll() is None:
                child.proc.terminate()
        deadline = time.monotonic() + grace
        for child in self.active.values():
            try:
                child.proc.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.proc.kill()
        self.reap(meta)

    def pick_ready(self, ready: Sequence[Tuple[GameRef, GameStatus, str]]) -> List[Tuple[GameRef, str]]:
        """Ưu tiên các câu chưa chạy / chạy ít nhất để đảm bảo phủ đều mọi map."""
        ranked = sorted(
            ready,
            key=lambda item: (
                self.run_counts.get(item[0].game_id, 0),
                self.last_done_at.get(item[0].game_id, 0.0),
                0 if item[1].status == SELECTING else 1,
                float(item[1].selection_opens_in or 0.0),
                item[0].question or item[0].game_id,
            ),
        )
        return [(ref, reason) for ref, _, reason in ranked]


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Tự động canh mọi map sắp/vừa bắt đầu trên Mock Contest và tổng hợp kết quả."
    )
    p.add_argument("--url", default=DEFAULT_URL, help="server thi (mặc định %(default)s)")
    p.add_argument("--env", default=".env", help="file chứa token")
    p.add_argument("--token-env", default=None,
                   help="biến token test trong .env (mặc định tự chọn TEST_DAU_01 hoặc TEST_* có sẵn)")
    p.add_argument("--match", default="14", help="ID trận (vd 14) hoặc tên trận (vd 'Mock Contest')")
    p.add_argument("--questions", default="all", help="'all' hoặc danh sách như Q01,Q03,Q18")
    p.add_argument("--jobs", type=int, default=1, help="số câu chạy song song tối đa (mặc định 1 để giữ mạng/CPU ổn định; dùng 2 nếu muốn quét nhanh hơn)")
    p.add_argument("--poll-seconds", type=float, default=5.0, help="nhịp hỏi trạng thái các câu")
    p.add_argument("--refresh-seconds", type=float, default=15.0, help="nhịp làm mới danh sách câu từ manager API")
    p.add_argument("--max-open-wait", type=float, default=30.0,
                   help="chỉ nhận câu khi cửa sổ chọn xe mở sau tối đa chừng này giây")
    p.add_argument("--min-select-left", type=float, default=5.0,
                   help="bỏ qua nếu thời gian chọn xe còn lại ít hơn chừng này giây")
    p.add_argument("--cooldown-seconds", type=float, default=20.0,
                   help="nghỉ tối thiểu giữa 2 lần chạy cùng một câu")
    p.add_argument("--allow-repeat", action="store_true",
                   help="cho phép lặp lại ngay một map đã test trước khi các map khác chạy xong vòng")
    p.add_argument("--cycle-timeout", type=float, default=0.0,
                   help="tự mở vòng mới nếu quá chừng này giây không có map còn lại nào mở (mặc định 0 = chờ đủ tất cả map xong vòng mới lặp lại)")
    p.add_argument("--allow-day0", action="store_true",
                   help="cho phép vào cả khi câu vừa sang in_progress ở ngày 0")
    p.add_argument("--allow-midgame", action="store_true",
                   help="cho phép nhảy vào câu đang chạy ở mọi ngày")
    p.add_argument("--max-runs", type=int, default=0,
                   help="dừng tự động sau N lượt chạy xong (0 = chạy liên tục tới Ctrl-C)")
    p.add_argument("--once-per-question", action="store_true",
                   help="tự dừng khi mọi câu được chọn đều đã chạy xong ít nhất 1 lần")
    p.add_argument("--search-seconds", type=lambda s: None if s.strip().lower() == "auto" else float(s),
                   default=None, help="ngân sách tìm kiếm mỗi ngày; mặc định auto")
    p.add_argument("--role-seconds", type=lambda s: None if s.strip().lower() == "auto" else float(s),
                   default=None, help="ngân sách chọn vai trò; mặc định auto")
    p.add_argument("--net-margin", type=float, default=2.0)
    p.add_argument("--timeout", type=float, default=8.0,
                   help="hạn cứng mỗi cuộc gọi HTTP của bot con (mặc định 8s để tránh đứt ACK khi server chậm 5-7s)")
    p.add_argument("--give-up-seconds", type=float, default=300.0,
                   help="chờ tối đa chừng này giây khi server lag liên tục trước khi bỏ ván (mặc định 300s)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--planner", choices=["contest", "alns"], default="contest")
    p.add_argument("--weights-run", default=None)
    p.add_argument("--out-dir", default=os.path.join("experiments", "mock_watch"),
                   help="thư mục lưu log/summary/replay của lượt watch (mặc định %(default)s, tách khỏi replays/)")
    p.add_argument("--report-json", default="experiments/mock-watch-report.json")
    p.add_argument("--report-md", default="experiments/mock-watch-report.md")
    return p.parse_args(argv)


def _fetch_match_refs(api: WebApi, match_spec: str, raw_filter: str, log: Log) -> List[GameRef]:
    refs = resolve(api, match=match_spec, log=log)
    if refs[0].mode != CONTEST:
        raise ResolveError(f"trận {match_spec!r} là {refs[0].mode}; script chỉ chạy trận contest")
    picked = filter_questions(refs, raw_filter)
    if not picked:
        raise ResolveError(f"không có câu nào khớp bộ lọc {raw_filter!r} trong trận {match_spec!r}")
    return picked


def _choose_test_token_var(env_path: str, requested: Optional[str]) -> str:
    if requested:
        return requested
    env = load_env(env_path)
    if env.get(DEFAULT_TEST_VAR):
        return DEFAULT_TEST_VAR
    for name in sorted(env):
        if name.startswith("TEST_") and env.get(name):
            return name
    return DEFAULT_TEST_VAR


def run_watch(
    args: argparse.Namespace,
    *,
    log: Log = _default_log,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    chosen_var = _choose_test_token_var(args.env, args.token_env)
    if chosen_var.strip() == "TOKEN":
        log("Từ chối --token-env TOKEN: hãy dùng biến test (ví dụ TEST_DAU_01 / TEST_DAU_02) cho auto_mock_watch.")
        return 2
    try:
        [tok] = pick_tokens(args.env, [chosen_var], live=False)
    except TokenError as exc:
        log(str(exc))
        return 2
    for w in tok.warnings:
        log("CẢNH BÁO: " + w)

    api = make_api(args.url, tok, max(float(args.timeout), 8.0), log)
    while True:
        try:
            refs = _fetch_match_refs(api, args.match, args.questions, log)
            break
        except ResolveError as exc:
            if not exc.retry:
                log(str(exc))
                return 2
            log(f"{exc} — thử lại sau {args.refresh_seconds:g}s")
            sleep(args.refresh_seconds)
            tok.reload()

    match_id = refs[0].match_id
    match_label = f"trận {match_id} «{refs[0].match_name}»"
    known_refs: Dict[str, GameRef] = {r.game_id: r for r in refs}
    meta = {
        "url": args.url,
        "match_id": match_id,
        "match_label": match_label,
        "token_var": tok.var,
        "team_id": tok.team_id,
        "questions": [r.question or r.game_id[:8] for r in refs],
    }
    state = WatcherState(args=args, token=tok, log=log)
    reported: set = set()
    presses = {"n": 0}
    last_refresh = time.monotonic()

    def _on_sigint(_signum, _frame):
        presses["n"] += 1
        if presses["n"] == 1:
            state.stopping = True
            log("Ctrl-C: ngừng nhận câu mới, chờ các câu đang chạy hoàn tất (nhấn lần 2 để dừng ngay).")
            return
        raise KeyboardInterrupt

    try:
        prev_sig = signal.signal(signal.SIGINT, _on_sigint)
    except ValueError:
        prev_sig = None

    log(
        f"Canh {match_label}: {len(refs)} map ({', '.join(meta['questions'])}), "
        f"jobs={max(1, args.jobs)}, poll={args.poll_seconds:g}s, allow_day0={args.allow_day0}, "
        f"distinct_cycle={not args.allow_repeat}"
    )

    try:
        while True:
            state.reap(meta)

            done_total = len(state.runs)
            if args.max_runs > 0 and done_total + len(state.active) >= args.max_runs:
                state.stopping = True
            if args.once_per_question and all(
                state.run_counts.get(r.game_id, 0) + (1 if r.game_id in state.active else 0) >= 1
                or state.is_blocked(r.game_id)
                for r in refs
            ):
                state.stopping = True

            if state.stopping:
                if not state.active:
                    break
                sleep(0.5)
                continue

            now = time.monotonic()
            state.sync_cycle(refs, float(args.cycle_timeout), now=now)
            if now - last_refresh >= args.refresh_seconds:
                last_refresh = now
                try:
                    refreshed = [
                        r for r in fetch_questions(api, log) if r.match_id == match_id
                    ]
                    filtered = filter_questions(refreshed, args.questions)
                    if filtered:
                        for ref in filtered:
                            known_refs[ref.game_id] = ref
                        refs = sorted(
                            known_refs.values(),
                            key=lambda r: (r.match_id or 0, r.question or r.game_id),
                        )
                        meta["questions"] = [r.question or r.game_id[:8] for r in refs]
                except ResolveError as exc:
                    log(f"không làm mới được danh sách câu ({exc}); dùng lại danh sách cũ")

            congested = False
            slots_free = max(1, args.jobs) - len(state.active)
            if slots_free > 0:
                poll_refs = sorted(
                    refs,
                    key=lambda r: (
                        state.run_counts.get(r.game_id, 0),
                        state.last_done_at.get(r.game_id, 0.0),
                        r.question or r.game_id,
                    ),
                )
                ready = []
                consec_errors = 0
                for ref in poll_refs:
                    if ref.game_id in state.active or state.is_blocked(ref.game_id):
                        continue
                    if not args.allow_repeat and ref.game_id in state.done_in_cycle:
                        continue
                    if now < state.cooldown_until.get(ref.game_id, 0.0):
                        continue
                    st = question_status(api, ref, [tok], log, reported)
                    if st is None:
                        consec_errors += 1
                        if consec_errors >= 2:
                            congested = True
                            log("Server phản hồi chậm/lỗi liên tiếp — tạm nghỉ 10s trước khi quét tiếp.")
                            break
                        continue
                    consec_errors = 0
                    ok, reason = is_start_ready(
                        st,
                        max_open_wait=args.max_open_wait,
                        min_select_left=args.min_select_left,
                        allow_day0=args.allow_day0,
                        allow_midgame=args.allow_midgame,
                    )
                    if ok:
                        ready.append((ref, st, reason))

                for ref, reason in state.pick_ready(ready)[:slots_free]:
                    if args.max_runs > 0 and len(state.runs) + len(state.active) >= args.max_runs:
                        break
                    if args.once_per_question and state.run_counts.get(ref.game_id, 0) >= 1:
                        continue
                    if not args.allow_repeat and ref.game_id in state.done_in_cycle:
                        continue
                    state.spawn(ref, reason)

            sleep(max(10.0, args.poll_seconds) if congested else max(0.2, args.poll_seconds))
    except KeyboardInterrupt:
        log("Đang dừng tất cả tiến trình con...")
        state.terminate_all(meta)
    finally:
        if prev_sig is not None:
            signal.signal(signal.SIGINT, prev_sig)
        write_reports(state.runs, meta, args.report_json, args.report_md)
    log(f"Hoàn tất {len(state.runs)} lượt; báo cáo tại {args.report_md} và {args.report_json}")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    _utf8_streams()
    install_break_as_interrupt()
    args = parse_args(argv)
    return run_watch(args)


if __name__ == "__main__":
    raise SystemExit(main())
