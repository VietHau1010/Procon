import glob
import json
import sys
import time

sys.path.insert(0, ".")

from hexudon.model import AgentState, DayState, MatchConfig
from hexudon.planner_contest.strategy import MatchStrategist
from hexudon.traffic import TrafficForecast


def load_configs():
    configs = {}
    for path in glob.glob("replays/*-t78-*.jsonl"):
        for line in open(path, encoding="utf-8"):
            row = json.loads(line)
            if row.get("path") == "/api/game/config":
                gid = row.get("params", {}).get("game_id") or path.split("contest-")[1].split("-")[0]
                configs.setdefault(gid, MatchConfig.from_json(row["response"]))
                break
    return configs


def run(cfg, roles, enabled):
    strat = MatchStrategist(cfg, search_iterations=1000, search_seconds=4.0,
                            enable_terminal_archive=enabled,
                            fast_roles=True)
    strat.kinds = list(roles)
    strat.forecast = TrafficForecast(cfg,
                                     n_patrols=max(1, sum(k == 0 for k in roles)),
                                     pop=strat.forecast.pop)
    agents = [AgentState(roles[i], cfg.agent_starts[i], cfg.fuel_limits)
              for i in range(cfg.n_agents)]
    roads = {}
    total_d = total_q = 0
    for day in range(cfg.n_days):
        state = DayState(day=day, agents=agents, road_status=roads,
                         steps=cfg.day_steps[day], ends_at=time.time() + 4.0)
        result = strat.plan_day(state)
        total_d += len(result.result.brands)
        total_q += result.result.servings
        agents = [AgentState(roles[i], result.result.end_pos[i],
                             result.result.end_fuel[i])
                  for i in range(cfg.n_agents)]
    return total_d, total_q


targets = {"2dd1ab59"}
for gid, cfg in sorted(load_configs().items()):
    if gid[:8] not in targets:
        continue
    # Role selection is intentionally held constant; this isolates Q archive.
    roles = [0] * (cfg.n_agents - 1) + [1]
    off = run(cfg, roles, False)
    on = run(cfg, roles, True)
    print(gid[:8], "off(D,Q)=", off, "on(D,Q)=", on,
          "delta=", (on[0] - off[0], on[1] - off[1]))
