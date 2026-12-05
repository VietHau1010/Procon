import json

matches = [
    ('Q01', 'replays/contest-f06e9b26-t78-20261122-224721-replay.json'),
    ('Q02', 'replays/contest-ca4f5676-t78-20261122-225817-replay.json'),
    ('Q03', 'replays/contest-1addebd7-t78-20261122-221305-replay.json'),
    ('Q04', 'replays/contest-087d9b9a-t78-20261122-220251-replay.json'),
    ('Q05', 'replays/contest-2dd1ab59-t78-20261122-222511-replay.json'),
    ('Q06', 'replays/contest-de0d6219-t78-20261122-212046-replay.json'),
    ('Q11', 'replays/contest-58924333-t78-20261122-223411-replay.json'),
    ('Q18', 'replays/contest-004df232-t78-20261122-215205-replay.json'),
]

for q, path in matches:
    print(f"\n==================== {q} ====================")
    with open(path, encoding='utf-8') as fp:
        rep = json.load(fp)
    total_types = 0
    total_servings = 0
    for day_idx, day_obj in enumerate(rep['days']):
        steps = day_obj.get('steps')
        teams = day_obj.get('teams', [])
        my_team = next((t for t in teams if str(t.get('team_id')) == '78'), None)
        if my_team:
            types = my_team.get('types', 0)
            servings = my_team.get('servings', 0)
            total_types += types
            total_servings += servings
            submitted = my_team.get('submitted')
            print(f"  Day {day_idx}: steps={steps}, types={types}, servings={servings}, submitted={submitted}")
        else:
            print(f"  Day {day_idx}: steps={steps}, team 78 not found")
    print(f"Total: D={total_types}, Q={total_servings}")
