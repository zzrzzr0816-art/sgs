import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world_model.core import GameWorld
from world_model.agent_api import legal_actions
from general_sdk.validate import _start_match, _prefer_skill

lineup = ['限定/杰/张让'] * 4
world = GameWorld(lineup, seed=101, strict=True, card_rules=True)
world.max_rounds = 30
_start_match(world)
for step in range(1500):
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
        print('stall at', step, world.phase_state, world.turn_state)
        break
    try:
        world.command('agent_action', action=copy.deepcopy(action))
    except Exception as error:
        print('FAIL', step, type(error).__name__, error)
        break
    if step % 50 == 0:
        used = {p: len(world.players[p].character.skill_state.get('#taoluan_used', ())) for p in world.players}
        print(step, world.phase_state.get('phase'), world.turn_state.get('actor'),
              {p: len(world.cards_in(p, '手牌')) for p in world.players}, used,
              {p: world.players[p].hp for p in world.players})
else:
    print('cap reached', world.phase_state, world.turn_state, 'hp', {p: world.players[p].hp for p in world.players})
