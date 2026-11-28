import sys, copy, traceback
sys.path.insert(0, r'd:\sgs')
from pathlib import Path
from world_model import GameWorld
from world_model.agent_api import legal_actions
from world_model.standard_runtime import SkillChoiceRequired
from world_model.core import RuleError
import world_model.agent_api as A
import general_sdk.validate as V

orig = A.pending_options

def patched(world, operation, args, choices, error):
    key = error.owner + ':' + error.skill
    print('PENDING DECISION', error.request.get('type'), error.owner, error.skill,
          'candidates=', len(error.request.get('candidates') or []),
          'options=', len(error.request.get('options') or []))
    for item in A.choice_answers(error):
        answered = copy.deepcopy(choices)
        answered.setdefault(key, []).append(
            A.resolve_refs(error.decision_world, item['answer'], item['mapping']))
        trial = A.fork(world)
        try:
            A.execute(trial, operation, A.resolve_refs(world, args), answered)
        except SkillChoiceRequired:
            pass
        except RuleError as exc:
            print('CANDIDATE FAILED', item['answer'], type(exc).__name__, exc)
            print('MODIFIERS', [(m.property, m.player, m.value, m.source_skill)
                                for m in trial.modifiers])
            print('P4 HAND', [(c, trial.effective(c, 'name', 'P4'),
                               trial.effective(c, 'color', 'P4'))
                              for c in trial.cards_in('P4', '手牌')])
    return orig(world, operation, args, choices, error)

A.pending_options = patched

root = Path(r'd:\sgs\模型')
tid = '限定/谋/谋甄姬'
lineup = V._match_lineup(root, tid)
world = GameWorld(lineup, seed=0, strict=True, card_rules=True)
world.max_rounds = 30
V._start_match(world)
counts = {}
pending_counts = {}
prefer_activate = True
try:
    for step in range(2000):
        if world.match_state['ended']:
            break
        pending = getattr(world, '_agent_pending', None)
        if pending is not None:
            key = (pending['owner'], pending['skill'], pending['kind'],
                   pending['stage'], world.phase_state['phase'],
                   world.phase_state.get('number'))
            pending_counts[key] = pending_counts.get(key, 0) + 1
            if pending_counts[key] > 20 and prefer_activate:
                prefer_activate = False
        players = [pending['owner']] if pending else [
            p for p in world.seat_order if world.players[p].alive]
        action = None
        for player in players:
            candidates = legal_actions(world, player)
            if candidates:
                action = V._prefer_skill(candidates) if prefer_activate else candidates[0]
                break
        if action is None:
            print('NO ACTION', step)
            break
        signature = V._progress_signature(world, action)
        counts[signature] = counts.get(signature, 0) + 1
        world.command('agent_action', action=action)
    print('done steps', step, 'ended', world.match_state['ended'])
except RuleError:
    traceback.print_exc()
