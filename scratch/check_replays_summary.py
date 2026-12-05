import json
import glob
import os
import sys
sys.path.insert(0, ".")

print("=== CHECKING REPLAY SUMMARIES ===")
replays = glob.glob("replays/*summary.json")
# Sort by mtime
replays.sort(key=os.path.getmtime, reverse=True)
for r in replays[:20]:
    try:
        with open(r, encoding="utf-8") as f:
            d = json.load(f)
            gid = d.get("game_id", os.path.basename(r))
            L = d.get("L", d.get("brands_served", "?"))
            D = d.get("D", "?")
            Q = d.get("total_servings", d.get("Q", "?"))
            rank = d.get("rank", "?")
            score = d.get("score", "?")
            mtime = os.path.getmtime(r)
            import datetime
            dt = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")
            print(f"{dt} | {os.path.basename(r)[:35]:35s} | game={gid[:8]} | L={L} | D={D} | Q={Q} | rank={rank} | score={score}")
    except Exception as e:
        print(f"Error reading {r}: {e}")
