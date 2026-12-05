import os, sys
sys.path.insert(0, os.path.abspath('.'))
import time
import subprocess
from hexudon.client import tokens, web_api, web_runner

tok = tokens.pick_tokens('.env', ['TEST_DAU_02'], False)[0]
api = web_runner.make_api('https://hexudon.hairbui76.id.vn', tok, timeout=5.0, log=print)

print("Monitoring Match 14 for an opening in car selection...")
while True:
    try:
        refs = web_runner.fetch_questions(api, print)
        m14_refs = [r for r in refs if r.match_id == 14]
        for r in m14_refs:
            resp = api.state(r.game_id)
            if resp.status == 200 and isinstance(resp.payload, dict):
                st = resp.payload.get('status')
                sel_dl = resp.payload.get('selection_deadline_in')
                print(f"[{time.strftime('%H:%M:%S')}] {r.question} ({r.game_id[:8]}): status={st}, selection_deadline_in={sel_dl}")
                if 'select' in str(st) and sel_dl and sel_dl >= 10.0:
                    print(f"\n>>> FOUND ACTIVE CAR SELECTION FOR {r.question} ({r.game_id})! Starting bot! <<<\n")
                    cmd = [
                        sys.executable, "-m", "hexudon.cli", "web",
                        "--game", r.game_id,
                        "--token-env", "TEST_DAU_02",
                        "--planner", "contest"
                    ]
                    subprocess.run(cmd)
                    sys.exit(0)
    except Exception as e:
        print(f"Poll error: {e}")
    time.sleep(3.0)
