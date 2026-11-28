import sys, traceback
sys.path.insert(0, '.')
from world_model.core import GameWorld
from world_model.agent_api import legal_actions

world = GameWorld(['神话/阴/陆绩'] * 4, seed=101, strict=True, card_rules=True)
world.max_rounds = 20
world.command('start_match')
for step in range(7):
    action = None
    for player in [p for p in world.seat_order if world.players[p].alive]:
        acts = legal_actions(world, player)
        if acts:
            action = acts[0]
            break
    print(step, action)
    world.command('agent_action', action=action)
print('state', world.phase_state, 'next', world.next_phase())
try:
    world.start_phase('PLAY')
    print('started', world.phase_state)
except Exception:
    traceback.print_exc()
print('pending', getattr(world, '_agent_pending', None))
