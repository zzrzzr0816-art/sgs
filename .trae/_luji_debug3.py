import sys, traceback
sys.path.insert(0, '.')
from world_model.core import GameWorld
from world_model.agent_api import legal_actions, controller

world = GameWorld(['神话/阴/陆绩'] * 4, seed=101, strict=True, card_rules=True)
world.max_rounds = 20
world.command('start_match')
for step in range(30):
    if world.match_state['ended']:
        break
    action = None
    for player in [p for p in world.seat_order if world.players[p].alive]:
        try:
            acts = legal_actions(world, player)
        except Exception:
            print('ERR at', step, player)
            traceback.print_exc()
            acts = []
        if acts:
            action = acts[0]
            break
    if action is None:
        print('STUCK', step, 'controller', controller(world))
        print('phase', world.phase_state, 'next_phase', world.next_phase())
        print('chains', world.pending_chains)
        print('draws', world.pending_draws)
        print('skills', world.pending_skills)
        print('uses', world.pending_uses)
        print('windows', world.response_windows)
        print('stack', world.resolution_stack)
        break
    world.command('agent_action', action=action)
