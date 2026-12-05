import sys; sys.path.insert(0, '.')
import json
from hexudon.model import MatchConfig, AgentState
from hexudon.planner_contest.engine import make_context
from hexudon.planner_contest.decoder import decode
from hexudon.planner.solution import DaySolution, Meet

for line in open('replays/contest-087d9b9a-t78-20261112-165702.jsonl'):
    obj = json.loads(line)
    if obj.get('path') == '/api/game/config':
        cfg = MatchConfig.from_json(obj['response'])
        break

with open('C:/Users/LAPTOP/.gemini/antigravity/brain/6cbcc38d-2ad3-4140-b3c5-3d9adeac5e23/.user_uploaded/media_1794716321428_8a2b454c.json') as f:
    replay_t77 = json.load(f)

t77_d7 = next(t for t in replay_t77['days'][7]['teams'] if str(t['team_id']) == '77')
t77_end_pos = [t77_d7['frames'][-1]['agents'][i]['cell'] for i in range(4)]
t77_end_fuel = [t77_d7['frames'][-1]['agents'][i]['fuel'] for i in range(4)]
agents8 = [AgentState(0 if i!=1 else 1, t77_end_pos[i], t77_end_fuel[i]) for i in range(4)]
ctx8 = make_context(cfg, 8, agents8, {}, [s.stocks for s in cfg.spots], set())
spot_cells = ctx8.spot_cells

# P0: visits 28 core spots (skipping 57) + 808 -> 29 spots, ends at 808
p0_cells = [692, 637, 549, 518, 546, 363, 336, 245, 184, 250, 131, 76, 257, 286, 288, 290, 321, 294, 268, 326, 448, 446, 532, 471, 468, 522, 643, 703, 808]
# P1: visits 28 core spots + 57 (skipping 808) -> 29 spots
p1_cells = [184, 245, 336, 363, 546, 518, 549, 692, 637, 703, 643, 522, 286, 257, 288, 468, 471, 532, 446, 448, 326, 268, 57, 294, 321, 290, 76, 131, 250]
# P2: visits 28 core spots + 57 (skipping 808) -> 29 spots
p2_cells = [549, 518, 546, 363, 336, 245, 184, 250, 131, 76, 257, 286, 288, 290, 321, 294, 57, 268, 326, 448, 446, 532, 471, 468, 522, 643, 703, 637, 692]

p0_spots = [next(i for i, c in enumerate(spot_cells) if c == cell) for cell in p0_cells]
p1_spots = [next(i for i, c in enumerate(spot_cells) if c == cell) for cell in p1_cells]
p2_spots = [next(i for i, c in enumerate(spot_cells) if c == cell) for cell in p2_cells]

sol8 = DaySolution(tours=[p0_spots, p1_spots, p2_spots], meets=[Meet(0, 13, 0), Meet(1, 13, 0), Meet(2, 13, 0)], waits={})
dec8 = decode(ctx8, sol8)
r8 = dec8.result
print(f'DAY 8: brands = {len(r8.brands)}/20, servings = {r8.servings}/87, ok = {r8.ok}, end_pos = {r8.end_pos}')

# Day 9 with Day 8 output
agents9 = [AgentState(0 if i!=1 else 1, r8.end_pos[i], r8.end_fuel[i]) for i in range(4)]
ctx9 = make_context(cfg, 9, agents9, {}, [s.stocks for s in cfg.spots], set())

# Day 9 routes: P0 starts at 808!
d9_p0_cells = [808, 448, 446, 326, 268, 294, 321, 290, 288, 257, 286, 471, 468, 643, 703, 637, 549, 518, 546, 363, 336, 245, 184]
d9_p1_cells = [250, 245, 184, 336, 363, 546, 518, 549, 637, 703, 643, 468, 471, 446, 448, 326, 268, 294, 321, 290, 288, 286, 257, 76]
d9_p2_cells = [692, 637, 546, 518, 549, 703, 643, 468, 471, 446, 448, 326, 268, 294, 321, 290, 288, 257, 286, 131, 250, 336, 245, 184]

d9_p0_spots = [next(i for i, c in enumerate(spot_cells) if c == cell) for cell in d9_p0_cells]
d9_p1_spots = [next(i for i, c in enumerate(spot_cells) if c == cell) for cell in d9_p1_cells]
d9_p2_spots = [next(i for i, c in enumerate(spot_cells) if c == cell) for cell in d9_p2_cells]

sol9 = DaySolution(tours=[d9_p0_spots, d9_p1_spots, d9_p2_spots], meets=[], waits={})
dec9 = decode(ctx9, sol9)
r9 = dec9.result
print(f'DAY 9: brands = {len(r9.brands)}/20, servings = {r9.servings}/71, ok = {r9.ok}, end_pos = {r9.end_pos}')
