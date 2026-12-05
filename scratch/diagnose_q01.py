import json
from hexudon.model import MatchConfig

with open('replays/contest-f06e9b26-t78-20261122-224721.jsonl', encoding='utf-8') as fp:
    lines = [json.loads(line) for line in fp]

print("Paths in jsonl:")
for row in lines:
    if 'path' in row:
        print(" ", row['path'], row.get('status'))
        if 'config' in row['path']:
            print("Config payload keys:", list(row.get('response', {}).get('payload', {}).keys()))
