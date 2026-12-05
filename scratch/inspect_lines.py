import json

with open('replays/contest-f06e9b26-t78-20261122-224721.jsonl', encoding='utf-8') as fp:
    for i in range(15):
        line = fp.readline()
        if not line: break
        d = json.loads(line)
        print(f"Line {i}: keys={list(d.keys())}")
        if 'event' in d:
            print(f"   event={d['event']}")
        if 'kind' in d:
            print(f"   kind={d['kind']}")
        if 'type' in d:
            print(f"   type={d['type']}")
