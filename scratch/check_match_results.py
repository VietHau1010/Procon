import sys
sys.path.insert(0, ".")
from hexudon.client import tokens, web_runner

tok = tokens.pick_tokens(".env", ["TEST_DAU_02"], False)[0]
api = web_runner.make_api("https://hexudon.hairbui76.id.vn", tok, timeout=5.0, log=lambda *args: None)
refs = web_runner.fetch_questions(api, log=lambda *args: None)
m14 = [r for r in refs if getattr(r, "match_id", None) == 14]

print("=== CURRENT MATCH 14 LEADERBOARD & SCORES ===")
for r in sorted(m14, key=lambda x: x.question):
    res = api.result(r.game_id)
    if res.status == 200:
        p = res.payload
        ranking = p.get("ranking", [])
        detail = p.get("detail", {})
        t78 = detail.get("78", {})
        rank_t78 = ranking.index("78") + 1 if "78" in ranking else "?"
        # Get top 3 teams
        top3_info = []
        for tid in ranking[:3]:
            d = detail.get(tid, {})
            top3_info.append(f"T{tid}(L={d.get('distinct_types')}, D={d.get('cumulative_daily_types')}, Q={d.get('total_servings')})")
        print(f"{r.question:4s} | gid={r.game_id[:8]} | DAU2(T78) Rank: {str(rank_t78):2s}/{len(ranking)} -> L={t78.get('distinct_types')}, D={t78.get('cumulative_daily_types')}, Q={t78.get('total_servings')}, days={t78.get('days_submitted')}")
        print(f"     Top 3: {' | '.join(top3_info)}")
