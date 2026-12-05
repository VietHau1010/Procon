import os
import sys
sys.path.insert(0, ".")
from hexudon.client import tokens, web_runner

tok = tokens.pick_tokens(".env", ["TEST_DAU_02"], False)[0]
api = web_runner.make_api("https://hexudon.hairbui76.id.vn", tok, timeout=5.0, log=lambda *args: None)
refs = web_runner.fetch_questions(api, log=lambda *args: None)
m14 = [r for r in refs if getattr(r, "match_id", None) == 14]
print(f"Total questions: {len(refs)}, Match 14 questions: {len(m14)}")

for r in sorted(m14, key=lambda x: x.question):
    resp = api.state(r.game_id)
    if resp.status == 200:
        p = resp.payload
        st = p.get("status")
        day = p.get("day")
        deadline = p.get("selection_deadline_in") or p.get("day_deadline_in")
        print(f"{r.question:5s} | gid={r.game_id[:8]} | status={st:15s} | day={str(day):4s} | deadline={str(deadline)}")
