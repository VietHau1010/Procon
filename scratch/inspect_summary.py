import json

with open('replays/contest-f06e9b26-t78-20261122-224721-summary.json', encoding='utf-8') as fp:
    d = json.load(fp)

print("summary keys:", list(d.keys()))
print("replay_check:", list(d.get('replay_check', {}).keys()))
rc = d.get('replay_check', {})
for k in ['score', 'days', 'mismatches']:
    if k in rc:
        print(f"rc[{k}]:", rc[k])
