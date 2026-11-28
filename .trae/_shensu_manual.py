import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world_model.core import GameWorld
from general_sdk.validate import _start_match

world = GameWorld(['限定/谋/谋夏侯渊'] * 4, seed=101, strict=True, card_rules=True)
world.max_rounds = 30
_start_match(world)
sid = 'limited.谋夏侯渊.skill_1'
world._skill_choices = {'P1:' + sid: [{'activate': True}, {'pick': 1}, {'pick': 2}, {'pick': 3}, {'pick': None}, 'P2']}
try:
    world.start_turn('P1')
    print('OK phases', world.turn_state['skip_phases'], 'face', world.players['P1'].face_up)
except Exception as error:
    print('FAIL', type(error).__name__, error)
print('hp', {p: world.players[p].hp for p in world.players})
print('stack', [(e.event_type, e.stage, e.status) for e in world.event_stack])
print('events tail', [(e.event_type, e.stage, e.source, e.target) for e in world.events[-6:]])
