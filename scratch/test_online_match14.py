"""Play one complete DAU 2 cycle on each of the eight Mock Contest 14 maps."""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hexudon.client.tokens import pick_tokens
from hexudon.client.web_api import SELECTING
from hexudon.client.web_runner import fetch_questions, make_api
from scratch.report_online_match14 import ROOT, audit_run


@contextmanager
def campaign_lock():
    """Release automatically on exit, including an interrupted desktop session."""
    with (Path(tempfile.gettempdir()) / "hexudon-match14-team78.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise SystemExit("Another DAU 2 test campaign is active") from exc
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", nargs="+",
                        default="Q01 Q02 Q03 Q04 Q05 Q06 Q11 Q18".split())
    args = parser.parse_args()
    pending = set(args.questions)
    tok = pick_tokens(".env", ["TEST_DAU_02"], False)[0]
    if str(tok.team_id) != "78":
        raise SystemExit("Unexpected team")
    api = make_api("https://hexudon.hairbui76.id.vn", tok, 5, print)
    refs = {r.question: r for r in fetch_questions(api, print)
            if r.match_id == 14 and r.match_name == "Mock Contest"}
    if not pending <= refs.keys():
        raise SystemExit("Unknown question")
    running = {}
    attempts = dict.fromkeys(pending, 0)
    failed = []
    try:
        while pending or running:
            for name in sorted(pending.copy()):
                if len(running) >= 2:
                    break
                resp = api.state(refs[name].game_id)
                time.sleep(0.3)
                if resp.status != 200 or not isinstance(resp.payload, dict):
                    continue
                status = resp.payload
                if status.get("status") != SELECTING:
                    continue
                if (status.get("selection_opens_in") or 0) > 8:
                    continue
                print(f"Starting {name} from selection", flush=True)
                attempts[name] += 1
                summary = Path("replays") / f"contest-m14-{name}-t78-{time.strftime('%Y%m%d-%H%M%S')}-summary.json"
                reference = json.loads((ROOT / "data/mock_references" / (refs[name].game_id + ".json")).read_bytes())
                proc = subprocess.Popen([
                    sys.executable, "-B", "-X", "utf8", "-u", "-m", "hexudon", "web",
                    "--match", "14", "--question", name, "--token-env", "TEST_DAU_02",
                    "--poll-seconds", "2", "--timeout", "8", "--summary", str(summary)])
                running[name] = proc, summary, reference
                pending.remove(name)
            for name, (process, summary, reference) in list(running.items()):
                if process.poll() is not None:
                    del running[name]
                    verified = None
                    if not process.returncode and summary.is_file():
                        try:
                            verified = audit_run(summary, json.loads(summary.read_bytes()), reference)
                        except (OSError, ValueError, KeyError, IndexError, StopIteration) as exc:
                            print(f"{name} replay: {exc}", flush=True)
                    if verified:
                        below = [(i, q, target) for i, (q, target) in
                                 enumerate(zip(verified["q"], verified["reference"]), 1) if q < target]
                        print(f"Verified {name}: {verified['score']}", flush=True)
                        if below:
                            print(f"{name} days below reference (day, server Q, target): {below}", flush=True)
                            failed.append(name)
                    elif attempts[name] < 2:
                        print(f"Incomplete {name}; waiting for next selection", flush=True)
                        pending.add(name)
                    else:
                        failed.append(name)
            if pending or running:
                time.sleep(3)
    finally:
        for process, _, _ in running.values():
            if process.poll() is None:
                process.terminate()
                process.wait()
    if failed:
        raise SystemExit(f"Incomplete or below daily target: {', '.join(failed)}")


if __name__ == "__main__":
    with campaign_lock():
        main()
