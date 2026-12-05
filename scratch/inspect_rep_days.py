import json

with open('replays/contest-f06e9b26-t78-20261122-224721-replay.json', encoding='utf-8') as fp:
    rep = json.load(fp)

for i, d in enumerate(rep['days']):
    teams = d['teams']
    my_team = None
    for tm in teams:
        if tm.get('id') == 78 or tm.get('team_id') == 78:
            my_team = tm
            break
    print(f"Day {i}: my_team keys={list(my_team.keys()) if my_team else 'Not found'}")
    if my_team:
        print(f"   brands={len(my_team.get('brands', []))}, collections={len(my_team.get('collections', []))}, score={my_team.get('score')}")
        print(f"   all items in my_team:", {k: v for k, v in my_team.items() if k not in ('path', 'trace', 'actions')})
