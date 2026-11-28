import sys, traceback, copy
sys.path.insert(0, '.')
from world_model.core import GameWorld
from world_model.agent_api import legal_actions
import world_model.agent_api as api
from world_model.core import RuleError

orig = api.probe
def probe_dbg(world, operation, args, choices=None):
    trial = api.fork(world)
    try:
        api.execute(trial, operation, api.resolve_refs(world, args), choices)
        return True
    except api.SkillChoiceRequired:
        return True
    except RuleError as exc:
        print('PROBE RULE ERROR:', type(exc).__name__, exc)
        return False
api.probe = probe_dbg

world = GameWorld(['限定/SP/SP太史慈'] * 4, seed=7, strict=True, card_rules=True)
world.max_rounds = 20
world.command('start_match')
for step in range(80):
    action = None
    for player in [p for p in world.seat_order if world.players[p].alive]:
        acts = legal_actions(world, player)
        if acts:
            action = acts[0]
            break
    if action is None:
        print('stuck')
        break
    try:
        world.command('agent_action', action=action)
    except Exception as exc:
        print('failed at', step, type(exc).__name__, exc)
        print('action', action)
        break
