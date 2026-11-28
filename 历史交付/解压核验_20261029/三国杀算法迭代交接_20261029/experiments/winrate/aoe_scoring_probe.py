"""Probe why AggressiveResourceSearch scores AOE cards negatively at the root.

AggressiveResourceSearch.hint() walks card-contract effects against the action's
`targets` parameter. AOE cards carry `targets=[]` because agent_api.target_sets
yields `[]` for them, so the DAMAGE effect's per-target loop has nothing to
iterate and the only surviving term is the material cost. The executed world
settlement still hits every OTHER_LIVING player, so the ranking and the outcome
disagree.

This script measures that mismatch directly: it compares the route's root hint
with the route's own post-settlement component delta for the same action.
"""
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from world_model import GameWorld  # noqa: E402
from decision_engine.aggressive_resource_search import AggressiveResourceSearch  # noqa: E402
from decision_engine.fast_focus_search import FastFocusSearch  # noqa: E402
from decision_engine.simulation_copy import branch  # noqa: E402

LINEUP = ['标/虎/张飞', '标/主/孙权', '标/虎/赵云', '标/主/刘备']
AOE = ('南蛮入侵', '万箭齐发')


def fresh(seed=17, ally_alive=True, cards=('南蛮入侵',)):
    world = GameWorld(LINEUP, seed=seed)
    world.command('start_match')
    world.command('start_turn', player='P1')
    world.command('start_phase', phase='PLAY')
    for pid in world.players:
        world.command('move_cards', uids=list(world.cards_in(pid, '手牌')), zone='DRAW_PILE',
                      skill_choices={p + ':' + sid: [False] * 4 for p, sid in world.standard_runtime.installed})
    if not ally_alive:
        world.command('lose_hp', target='P4', amount=world.players['P4'].hp)
        world.command('resolve_dying', player='P4', rescue_exhausted=True)
    for name in cards:
        uid = next(u for u, c in world.cards.items()
                   if c.printed_name == name and world.locate(u)[0] == 'DRAW_PILE')
        world.command('move_cards', uids=[uid], zone='HAND', owner='P1')
    return world


def resolve_choice(world, budget=200):
    """Auto-accept every CHOOSE/PASS transaction so a scenario can be settled."""
    for _ in range(budget):
        if world.match_state['ended']:
            return 'ENDED'
        for pid in world.seat_order:
            actions = world.legal_actions(pid)
            if actions:
                break
        else:
            return 'NO_ACTION'
        if len(actions) == 1 or all(a['type'] in ('ADVANCE_PHASE', 'START_TURN', 'END_TURN', 'CONTINUE') for a in actions):
            world.step(actions[0])
            continue
        return 'CHOICE_REQUIRED'
    return 'BUDGET'


def hint_vs_settled(algo, world, actor='P1'):
    """Compare root hint against the component delta the route would see after real settlement."""
    team = world.players[actor].team
    rows = []
    for action in world.legal_actions(actor):
        params = action['parameters']
        name = None
        if isinstance(params.get('uid'), str) and params['uid'] in world.cards:
            name = world.effective(params['uid'], 'name', actor)
        hint = algo.hint(world, action, team)
        before = algo.components(world, team)
        trial = branch(world, action)
        state = resolve_choice(trial)
        after = algo.components(trial, team)
        delta = {k: round(after[k] - v, 4) for k, v in before.items()}
        rows.append({'name': name, 'type': action['type'], 'targets': params.get('targets'),
                     'hint': round(hint, 4), 'settlement_state': state,
                     'settled_delta_total': round(sum(delta.values()), 4),
                     'settled_delta': delta})
    return rows


def main():
    report = {'lineup': LINEUP, 'scenarios': {}}
    for label, ally_alive in (('ally_alive', True), ('ally_dead', False)):
        world = fresh(ally_alive=ally_alive)
        resource = AggressiveResourceSearch(samples=1, extra_actions=0, max_nodes=64, representatives=1, beam=2)
        fast = FastFocusSearch(decision_ms=1000)
        report['scenarios'][label] = {
            'hp': {p: world.players[p].hp for p in world.seat_order},
            'teams': {p: world.players[p].team for p in world.seat_order},
            'resource_search': hint_vs_settled(resource, deepcopy(world)),
            'fast_focus': hint_vs_settled(fast, deepcopy(world)),
        }
    # Does extra search depth repair the ranking? Ask the full route to choose.
    for label, ally_alive in (('ally_alive', True), ('ally_dead', False)):
        world = fresh(ally_alive=ally_alive)
        resource = AggressiveResourceSearch(samples=1, extra_actions=0, max_nodes=64, representatives=1, beam=2)
        chosen, packet = resource.choose(world, 'P1')
        name = None
        if isinstance(chosen['parameters'].get('uid'), str) and chosen['parameters']['uid'] in world.cards:
            name = world.effective(chosen['parameters']['uid'], 'name', 'P1')
        report['scenarios'][label]['resource_search_full_choice'] = {
            'chosen_name': name, 'chosen_type': chosen['type'],
            'selected_score': packet['selected_score'],
            'rankings': [{'name': None, 'type': r['action']['type'], 'score': round(r['score'], 3),
                          'truncated': r['truncated'], 'nodes': r['search_nodes']}
                         for r in packet['rankings']],
        }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    out = HERE / 'raw' / 'aoe_scoring_probe.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding='utf8')
    for label, data in report['scenarios'].items():
        print('===', label, 'hp', data['hp'])
        for route in ('resource_search', 'fast_focus'):
            print(' ', route)
            for row in data[route]:
                print('   hint=%-8s settled=%-8s %s %s targets=%s' %
                      (row['hint'], row['settled_delta_total'], row['type'], row['name'], row['targets']))
        print('  full choice:', data['resource_search_full_choice']['chosen_name'],
              data['resource_search_full_choice']['chosen_type'])
        for r in data['resource_search_full_choice']['rankings']:
            print('    rank', r['type'], r['score'], 'nodes', r['nodes'], 'trunc', r['truncated'])
    print('wrote', out)


if __name__ == '__main__':
    main()
