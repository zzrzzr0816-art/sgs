import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world_model.core import GameWorld
from world_model.agent_api import legal_actions
from general_sdk.validate import _start_match, _prefer_skill

lineup = ['限定/谋/谋周瑜'] * 4
world = GameWorld(lineup, seed=101, strict=True, card_rules=True)
world.max_rounds = 30
_start_match(world)
for step in range(60):
    if world.match_state['ended']:
        print('ended at', step, 'winner', world.match_state.get('winner'))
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
        print('stall at', step, 'phase', world.phase_state, 'turn', world.turn_state)
        try:
            print('manual start DRAW', world.start_phase('DRAW'))
        except Exception as error:
            print('manual fail', type(error).__name__, error)
        try:
            print('legal P1', legal_actions(world, 'P1'))
        except Exception as error:
            print('legal fail', type(error).__name__, error)
        break
    try:
        world.command('agent_action', action=copy.deepcopy(action))
    except Exception as error:
        print('FAIL', step, type(error).__name__, error)
        break
    print(step, world.phase_state.get('phase'), world.turn_state.get('actor'), action if len(str(action)) < 160 else str(action)[:160])
else:
    print('cap reached', world.phase_state, world.turn_state)
