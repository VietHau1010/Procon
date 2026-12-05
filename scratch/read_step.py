import json

with open("C:/Users/LAPTOP/.gemini/antigravity/brain/6cbcc38d-2ad3-4140-b3c5-3d9adeac5e23/.system_generated/logs/transcript.jsonl", encoding="utf-8") as f:
    for line in f:
        obj = json.loads(line)
        idx = obj.get("step_index", 0)
        if 3200 <= idx <= 3220:
            print(f"=== STEP {idx} ({obj.get('type')}) ===")
            content = str(obj.get("content"))
            print(content[:600])
