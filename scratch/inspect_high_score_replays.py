import json

replays_to_check = [
    ("Q05 (947)", "replays/contest-2dd1ab59-t78-20261121-154453-summary.json"),
    ("Q06 (861)", "replays/contest-de0d6219-t78-20261121-155625-summary.json"),
    ("Q06 (869)", "replays/contest-m14-Q06-t78-20261122-093858-summary.json"),
    ("Q18 (294)", "replays/contest-m14-Q18-t78-20261122-093228-summary.json"),
    ("Q03 (801)", "replays/contest-1addebd7-t78-20261120-214237-summary.json"),
    ("Q04 (721)", "replays/contest-087d9b9a-t78-20261118-141041-summary.json"),
    ("Q02 (718)", "replays/contest-m14-Q02-t78-20261122-112758-summary.json"),
]

for label, path in replays_to_check:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
            ctx = d.get("planner_context", {})
            roles = d.get("roles")
            print(f"=== {label} ({path}) ===")
            print("  roles:", roles)
            print("  weights:", ctx.get("weights"))
            print("  strategy_class:", ctx.get("strategy_class"))
            print("  flags:", {k: v for k, v in ctx.items() if k not in ("weights", "strategy_class")})
    except Exception as e:
        print(f"Error {path}: {e}")
