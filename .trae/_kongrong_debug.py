import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world_model.core import GameWorld
from world_model.agent_api import legal_actions
from general_sdk.validate import _start_match, _prefer_skill

lineup = ['限定/始/孔融'] * 4
world = GameWorld(lineup, seed=101, strict=True, card_rules=True)
world.max_rounds = 30
_start_match(world)
for step in range(300):
    if world.match_state['ended']:
        print('ended at', step)
        break
    pending = getattr(world, '_agent_pending', None)
    players = [pending['owner']] if pending else [p for p in world.seat_order if world.players[p].alive]
    action = None
    for player in players:
        candidates = legal_actions(world, player)
        if candidates:
            action = _prefer_skill(candidates)
            break
    if action is None:
        print('STALL step', step, 'pending', pending)
        print('phase', world.phase_state, 'turn', world.turn_state)
        print('marks', {p: dict(world.players[p].character.marks) for p in world.players})
        print('hands', {p: len(world.cards_in(p, '手牌')) for p in world.players})
        print('windows', [(x.window_id, x.responder, x.requested_response, x.result) for x in world.response_windows])
        print('stack', world.resolution_stack)
        print('pending_uses', list(world.pending_uses))
        print('last', [(e.event_type, e.source, e.target, e.status) for e in world.events[-15:]])
        break
    try:
        world.command('agent_action', action=copy.deepcopy(action))
    except Exception as error:
        print('FAIL step', step, type(error).__name__, error)
        print('action', action)
        break
