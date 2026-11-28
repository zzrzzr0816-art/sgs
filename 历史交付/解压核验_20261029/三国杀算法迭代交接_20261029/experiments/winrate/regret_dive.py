"""Deep dive on the four authored positions where a route disagreed with the oracle.

Findings to substantiate (see the route probe output):
  1. `revealed_judgment_guidao_counterkill` (Zhang Jiao / 雷击 chain): fast_focus and
     resource both PASS on a response window whose oracle value is [0,1,7] better
     than PASS. PASS scores as a "safe" zero while declining forfeits a kill.
  2. `rende_second_card_virtual_heal` (Liu Bei / 仁德): both search routes END the
     play phase where the oracle prefers continuing.
  3. `crossbow_unlocks_finish_before_draw`: fast_focus draws instead of killing.
  4. `replace_equipment_triggers_draw`: fast_focus activates 丈八蛇矛 with a
     negative oracle value.

For each we print the full per-candidate ordering of every route beside the
oracle values, so the disagreement can be attributed to scoring rather than to
search exhaustion.
"""
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from decision_engine.offline_play_cases import cases  # noqa: E402
from decision_engine.offline_play_oracle import SettlementOracle  # noqa: E402

TARGETS = ('revealed_judgment_guidao_counterkill', 'rende_second_card_virtual_heal',
           'crossbow_unlocks_finish_before_draw', 'replace_equipment_triggers_draw')


def name_of(world, action):
    params = action.get('parameters', {})
    if isinstance(params.get('uid'), str) and params['uid'] in world.cards:
        return world.effective(params['uid'], 'name', action['actor'])
    if isinstance(params.get('cards'), list) and params['cards']:
        return '+'.join(world.effective(u, 'name', action['actor']) for u in params['cards'])
    if isinstance(params.get('answer'), dict):
        answer = params['answer']
        if answer.get('name'):
            return 'answer:' + str(answer['name'])
        if answer.get('activate') is not None:
            return 'answer:activate=%s' % answer['activate']
    return params.get('skill') or action['type']


def oracle_values(case, max_nodes=20000, max_depth=48):
    world = deepcopy(case['world'])
    world._disposable_search_branch = True
    oracle = SettlementOracle(max_nodes=max_nodes, max_depth=max_depth)
    rows = oracle.evaluate(world, case['actor'], extra_actions=case.get('extra_actions', 0))
    return {json.dumps(r['action'], sort_keys=True): r for r in rows}, rows


def route_rank(case, route, max_nodes=1024):
    world = deepcopy(case['world'])
    world._disposable_search_branch = True
    actor = case['actor']
    if route == 'fast_focus':
        from decision_engine.fast_focus_search import FastFocusSearch
        algo = FastFocusSearch(decision_ms=1000)
        chosen, packet = algo.choose(world, actor)
    elif route == 'resource':
        from decision_engine.aggressive_resource_search import AggressiveResourceSearch
        algo = AggressiveResourceSearch(samples=1, extra_actions=case.get('extra_actions', 0),
                                       max_nodes=max_nodes, representatives=2, beam=4)
        chosen, packet = algo.choose(world, actor)
    elif route == 'maximum':
        from decision_engine.maximum_gain_search import MaximumGainSearch
        algo = MaximumGainSearch(samples=1, max_nodes=4000, extra_actions=case.get('extra_actions', 0),
                                 max_seconds=20)
        chosen, packet = algo.choose(world, actor)
    else:
        raise ValueError(route)
    rows = packet.get('rankings', [])
    return chosen, packet, [{'action': json.dumps(r['action'], sort_keys=True),
                             'name': name_of(world, r['action']),
                             'score': r.get('score', r.get('value')),
                             'hint': r.get('prior_hint'),
                             'nodes': r.get('search_nodes'),
                             'truncated': r.get('truncated')} for r in rows]


def main():
    report = {}
    for case in cases():
        if case['case_id'] not in TARGETS:
            continue
        world = case['world']
        values, oracle_rows = oracle_values(case)
        entry = {'actor': case['actor'], 'extra_actions': case.get('extra_actions', 0),
                 'phase': world.phase_state['phase'],
                 'oracle_complete': all(r['complete'] for r in oracle_rows),
                 'root_actions': sorted(world.legal_actions(case['actor']), key=lambda a: json.dumps(a, sort_keys=True)).__len__(),
                 'oracle': [{'name': name_of(world, r['action']), 'value': r['value'],
                             'tail_len': len(r['principal_variation']) - 1, 'nodes': r['nodes']}
                            for r in sorted(oracle_rows, key=lambda r: -r['value'][2])],
                 'routes': {}}
        for route in ('fast_focus', 'resource', 'maximum'):
            try:
                chosen, packet, rows = route_rank(case, route)
                entry['routes'][route] = {
                    'chosen': name_of(world, chosen),
                    'chosen_json': json.dumps(chosen, sort_keys=True),
                    'cutoff_reasons': packet.get('cutoff_reasons'),
                    'evaluated': packet.get('evaluated_candidates'),
                    'family_count': packet.get('family_count') or packet.get('candidate_count'),
                    'rankings': rows}
            except Exception as error:
                entry['routes'][route] = {'error': type(error).__name__ + ': ' + str(error)[:200]}
        report[case['case_id']] = entry

    out = HERE / 'raw' / 'regret_dive.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')

    for case_id, entry in report.items():
        print('=' * 70)
        print(case_id, 'actor', entry['actor'], 'phase', entry['phase'],
              'roots', entry['root_actions'], 'oracle_complete', entry['oracle_complete'])
        print('  ORACLE (best first):')
        for row in entry['oracle'][:6]:
            print('    %-24s value=%s tail=%d nodes=%d' % (row['name'], row['value'], row['tail_len'], row['nodes']))
        for route, data in entry['routes'].items():
            if 'error' in data:
                print('  %-12s ERROR %s' % (route, data['error']))
                continue
            print('  %-12s chose %-20s evaluated=%s/%s cutoffs=%s' %
                  (route, data['chosen'], data['evaluated'], data['family_count'], data['cutoff_reasons']))
            for row in data['rankings'][:6]:
                print('       score=%-9s hint=%-7s nodes=%-4s %s' %
                      (row['score'], row['hint'], row['nodes'], row['name']))
    print('wrote', out)


if __name__ == '__main__':
    main()
