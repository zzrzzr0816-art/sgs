import sys, traceback, copy
sys.path.insert(0, '.')
from world_model.core import GameWorld
from world_model.agent_api import legal_actions, probe
from world_model.standard_runtime import SkillChoiceRequired

world = GameWorld(['限定/SP/SP太史慈'] * 4, seed=7, strict=True, card_rules=True)
world.max_rounds = 20
world.command('start_match')
target_action = None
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
    snapshot = copy.deepcopy(world)
    try:
        world.command('agent_action', action=action)
    except Exception as exc:
        print('failed at', step, type(exc).__name__, exc)
        print('action', action)
        break
