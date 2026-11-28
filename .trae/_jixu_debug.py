import sys, traceback
sys.path.insert(0, '.')
from world_model.core import GameWorld
from world_model.agent_api import legal_actions

world = GameWorld(['限定/SP/SP太史慈'] * 4, seed=7, strict=True, card_rules=True)
world.max_rounds = 20
world.command('start_match')
for step in range(80):
    if world.match_state['ended']:
        print('ended', world.match_state.get('winner'))
        break
    action = None
    for player in [p for p in world.seat_order if world.players[p].alive]:
        acts = legal_actions(world, player)
        if acts:
            action = acts[0]
            break
    if action is None:
        print('STUCK', step, world.phase_state)
        break
    try:
        world.command('agent_action', action=action)
    except Exception as exc:
        print('ERR at', step, type(exc).__name__, exc)
        req = getattr(exc, 'request', None)
        print('request', req)
        print('hands', {p: world.cards_in_zones(p, ['HAND', 'EQUIPMENT', 'JUDGE']) for p in world.players})
        traceback.print_exc()
        break
