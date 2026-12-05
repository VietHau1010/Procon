import json, glob

path = "replays/contest-004df232-t78-20261122-121218.jsonl"
print("Reading", path)
for line in open(path):
    obj = json.loads(line)
    if obj.get("path") == "/api/day":
        day = obj.get("params", {}).get("day")
        res = obj.get("response", {})
        print(f"Day {day}: brands={len(res.get('brands', []))}, servings={res.get('servings')}")
    if obj.get("path") == "/api/match":
        print("Match summary:", obj.get("response"))

