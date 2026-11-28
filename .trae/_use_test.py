import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world_model.core import GameWorld
from general_sdk.validate import _start_match

world = GameWorld(['限定/谋/谋夏侯渊'] * 4, seed=101, strict=True, card_rules=True)
world.max_rounds = 30
_start_match(world)
world.start_turn('P1')
sid = 'limited.谋夏侯渊.skill_1'
world._active_skill_use_permission = {'owner': 'P1', 'skill_id': sid, 'name': '杀',
                                      'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': True, 'ignore_distance': True}
virtual = world.virtual_card('杀', [])
virtual.update(source_skill=sid, rank_verification='pending')
print('card', virtual)
try:
    print(world.use_card('P1', virtual, ['P2']))
except Exception as error:
    print('FAIL', type(error).__name__, error)
