import json
import sys
sys.path.insert(0, ".")

with open("replays/contest-m14-Q06-t78-20261122-093858-replay.json") as f:
    d = json.load(f)

# Morning run Day 0 & Day 1:
d0 = d['days'][0]
t78_0 = next(t for t in d0['teams'] if str(t.get('team_id')) == '78')
f_last_0 = t78_0['frames'][-1]
print("Morning Day 0 end:")
for aid, ag in enumerate(f_last_0['agents']):
    print(f"  Agent {aid}: cell={ag['cell']}, fuel={ag['fuel']}")

d1 = d['days'][1]
t78_1 = next(t for t in d1['teams'] if str(t.get('team_id')) == '78')
f_last_1 = t78_1['frames'][-1]
print(f"Morning Day 1 servings: {t78_1['servings']}")
for aid, ag in enumerate(f_last_1['agents']):
    print(f"  Agent {aid}: cell={ag['cell']}, fuel={ag['fuel']}")
