import sys, traceback
sys.path.insert(0, '.')
from world_model.core import GameWorld
from world_model.agent_api import legal_actions

world = GameWorld(['神话/阴/陆绩'] * 4, seed=101, strict=True, card_rules=True)
world.max_rounds = 20
world.command('start_match')
for step in range(30):
    if world.match_state['ended']:
        break
    action = None
    for player in [p for p in world.seat_order if world.players[p].alive]:
        acts = legal_actions(world, player)
        if acts:
            action = acts[0]
            break
    if action is None:
        print('STUCK', step, world.phase_state)
        print('cards per player', {p: len(world.cards_in(p, '手牌')) for p in world.players})
        print('drawn log', [ (e.payload.get('count'), e.payload.get('reason')) for e in world.events if e.event_type=='DRAW' and e.stage=='BEFORE_DRAW'])
        try:
            world.command('start_phase', player='P1', phase='PLAY')
            print('manual start ok', world.phase_state)
        except Exception as exc:
            traceback.print_exc()
        break
    print(step, action['operation'], action.get('parameters'))
    world.command('agent_action', action=action)
