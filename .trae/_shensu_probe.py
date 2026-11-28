import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from world_model.core import GameWorld
from world_model.agent_api import probe
from general_sdk.validate import _start_match

world = GameWorld(['限定/谋/谋夏侯渊'] * 4, seed=101, strict=True, card_rules=True)
world.max_rounds = 30
_start_match(world)
sid = 'limited.谋夏侯渊.skill_1'
base = [{'activate': True}, {'pick': 1}, {'pick': 2}, {'pick': 3}, {'pick': None}]
for target in ['P2', 'P3', 'P4']:
    choices = {'P1:' + sid: base + [target]}
    try:
        ok = probe(world, 'start_turn', {'player': 'P1'}, choices)
        print(target, 'probe', ok)
    except Exception as error:
        print(target, 'probe raised', type(error).__name__, error)
