import json
import sys
sys.path.insert(0, ".")

with open("replays/contest-m14-Q06-t78-20261122-093858.jsonl") as f:
    for line in f:
        obj = json.loads(line)
        if obj.get("method") == "POST" and obj.get("path") == "/api/game/actions":
            body = obj.get("body", {})
            day = body.get("day")
            actions = body.get("actions", [])
            print(f"Replay POST actions Day {day}: num_agents={len(actions)}")
            # show agent 0, 1, 2 action length
            for aid, acts in enumerate(actions):
                print(f"  Agent {aid}: len={len(acts)}")
            if day in (1, 2):
                break
