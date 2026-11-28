import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import world_model.agent_api as api
from world_model.core import GameWorld, RuleError
from world_model.agent_api import legal_actions

original_probe = api.probe
errors = []


def probe(world, operation, args, choices=None):
    trial = api.fork(world)
    try:
        api.execute(trial, operation, api.resolve_refs(world, args), choices)
        return True
    except api.SkillChoiceRequired:
        return True
    except RuleError as error:
        if choices and any('skill_2' in key for key in choices):
            errors.append((operation, str(args)[:160], str(error)))
        return False


api.probe = probe

original_answers = api.choice_answers


def choice_answers(error):
    items = list(original_answers(error))
    if error.request.get('type') == 'select_skill_card' and 'skill_2' in str(error.skill):
        print('CHOICE', error.skill, 'candidates', error.request.get('candidates'), 'answers', len(items))
        for item in items[:6]:
            print('  answer', item.get('answer'))
    return iter(items)


api.choice_answers = choice_answers

from general_sdk.validate import _start_match

lineup = ['限定/SP/SP赵云'] * 4
world = GameWorld(lineup, seed=101, strict=True, card_rules=True)
world.max_rounds = 30
_start_match(world)
for step in range(400):
    if world.match_state['ended']:
        break
    pending = getattr(world, '_agent_pending', None)
    players = [pending['owner']] if pending else [p for p in world.seat_order if world.players[p].alive]
    action = None
    for player in players:
        candidates = legal_actions(world, player)
        if candidates:
            action = candidates[0]
            break
    if action is None:
        print('no actions at', step, world.phase_state)
        break
    try:
        world.command('agent_action', action=copy.deepcopy(action))
    except Exception as error:
        print('FAIL step', step, type(error).__name__, error)
        print('action', action)
        break
print('errors:', len(errors))
seen = set()
for item in errors[-40:]:
    if item in seen:
        continue
    seen.add(item)
    print(' -', item)
