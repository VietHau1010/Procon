import glob
import json
import os
from collections import defaultdict

summaries = glob.glob("replays/*summary.json")
by_game = defaultdict(list)

for s in summaries:
    try:
        with open(s, encoding="utf-8") as f:
            d = json.load(f)
            gid = d.get("game_id", "")
            lbl = d.get("label", "")
            score = d.get("score", {})
            mtime = os.path.getmtime(s)
            import datetime
            dt = datetime.datetime.fromtimestamp(mtime).strftime("%m-%d %H:%M")
            by_game[gid[:8]].append((dt, os.path.basename(s), lbl, score))
    except Exception as e:
        pass

print("=== ALL HISTORICAL SCORES GROUPED BY GAME ID ===")
for gid, runs in sorted(by_game.items()):
    print(f"\nGame {gid}:")
    for dt, fname, lbl, sc in sorted(runs, key=lambda x: x[0]):
        print(f"  [{dt}] {fname[:40]:40s} | {lbl[:30]:30s} | L={sc.get('L')}, D={sc.get('D')}, Q={sc.get('Q')}, rank={sc.get('rank')}, days={sc.get('days_submitted')}")
