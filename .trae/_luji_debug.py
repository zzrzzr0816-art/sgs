import sys
sys.path.insert(0, '.')
from world_model.core import GameWorld
from world_model.agent_api import legal_actions

world = GameWorld(['神话/阴/陆绩'] * 4, seed=101, strict=True, card_rules=True)
world.max_rounds = 20
world.command('start_match')
for step in range(30):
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
        print('STUCK at step', step)
        print('phase', world.phase_state)
        print('turn', world.turn_state)
        print('pending draws', world.pending_draws)
        print('pending skills', list(world.pending_skills))
        print('pending uses', list(world.pending_uses))
        print('resolution stack', world.resolution_stack)
        print('windows', world.response_windows)
        print('marks', {p: world.players[p].character.marks for p in world.players})
        print('last events', [(e.event_type, e.stage, e.source, e.target, e.payload) for e in world.events[-6:]])
        print('player hands', {p: len(world.cards_in(p, '手牌')) for p in world.players})
        print('discard phase', world.phase_state.get('discard_pile'))
        print('pending picks', getattr(world, '_agent_pending', None))
        break
    world.command('agent_action', action=action)
