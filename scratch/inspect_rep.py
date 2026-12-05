import json

with open('replays/contest-f06e9b26-t78-20261122-224721-replay.json', encoding='utf-8') as fp:
    rep = json.load(fp)

print("replay keys:", list(rep.keys()))
if 'config' in rep:
    cfg = rep['config']
    print("Config:", {
        'n_days': cfg.get('n_days'),
        'day_steps': cfg.get('day_steps'),
        'n_agents': len(cfg.get('agents', [])),
        'spots': len(cfg.get('spots', [])),
        'brands': len(set(s['brand'] for s in cfg.get('spots', []))),
    })
if 'days' in rep:
    print("Days count:", len(rep['days']))
    for i, d in enumerate(rep['days']):
        print(f"Day {i} keys:", list(d.keys()))
        break
