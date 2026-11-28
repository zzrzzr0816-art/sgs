"""Measure node-limit truncation on the authored tactical positions.

`offline_play_cases` builds every case with the real world and an authored actor.
Each route is asked to choose, and this script records whether the route's search
was truncated (NODE_LIMIT / DEPTH_LIMIT / RESOLUTION_ACTION_LIMIT / TIME_LIMIT)
and how many nodes it consumed. `offline_play_oracle.SettlementOracle` supplies
an independent bounded minimax value for the same root, so a route's choice can
be compared against a stronger reference on the same position.
"""
import json
import sys
import time
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from decision_engine.offline_play_cases import cases  # noqa: E402


def action_name(world, action):
    params = action.get('parameters', {})
    if isinstance(params.get('uid'), str) and params['uid'] in world.cards:
        return world.effective(params['uid'], 'name', action['actor'])
    if isinstance(params.get('cards'), list) and params['cards']:
        return '+'.join(world.effective(u, 'name', action['actor']) for u in params['cards'])
    return params.get('skill') or action['type']


def run_route(name, world, actor, case):
    """Return one decision row for a route, or an error row."""
    started = time.perf_counter()
    try:
        if name == 'fast_focus':
            from decision_engine.fast_focus_search import FastFocusSearch
            algo = FastFocusSearch(decision_ms=1000)
            chosen, packet = algo.choose(world, actor)
        elif name == 'resource':
            from decision_engine.aggressive_resource_search import AggressiveResourceSearch
            algo = AggressiveResourceSearch(samples=1, extra_actions=case.get('extra_actions', 0),
                                            max_nodes=1024, representatives=2, beam=4)
            chosen, packet = algo.choose(world, actor)
        elif name == 'play_policy':
            from decision_engine.play_policy import choose_action
            chosen, packet = choose_action(world.observe(actor), world.legal_actions(actor))
        elif name == 'maximum':
            from decision_engine.maximum_gain_search import MaximumGainSearch
            algo = MaximumGainSearch(samples=1, max_nodes=4000, extra_actions=case.get('extra_actions', 0),
                                     max_seconds=20)
            chosen, packet = algo.choose(world, actor)
        else:
            raise ValueError(name)
    except Exception as error:
        return {'route': name, 'case': case['case_id'], 'status': 'ERROR',
                'error': type(error).__name__ + ': ' + str(error)[:160],
                'elapsed_ms': round((time.perf_counter() - started) * 1000, 1)}
    return {'route': name, 'case': case['case_id'], 'status': 'OK',
            'chosen_type': chosen['type'], 'chosen_name': action_name(world, chosen),
            'chosen': chosen,
            'cutoff_reasons': packet.get('cutoff_reasons'),
            'truncated_candidates': packet.get('truncated_candidates'),
            'time_limit_reached': packet.get('time_limit_reached'),
            'search_complete': packet.get('search_complete'),
            'cutoff_reason': packet.get('cutoff_reason'),
            'evaluated_candidates': packet.get('evaluated_candidates'),
            'candidate_count': packet.get('candidate_count') or packet.get('family_count'),
            'elapsed_ms': round((time.perf_counter() - started) * 1000, 1),
            'packet_keys': sorted(packet)}


def oracle_reference(case, chosen, max_nodes=1500, max_depth=32):
    from decision_engine.offline_play_oracle import SettlementOracle
    world = deepcopy(case['world'])
    world._disposable_search_branch = True
    oracle = SettlementOracle(max_nodes=max_nodes, max_depth=max_depth)
    try:
        rows = oracle.evaluate(world, case['actor'], extra_actions=case.get('extra_actions', 0))
    except Exception as error:
        return {'status': 'ERROR', 'error': type(error).__name__ + ': ' + str(error)[:160]}
    if not rows:
        return {'status': 'NO_ROWS'}
    complete = all(r['complete'] for r in rows)
    best = max(r['value'] for r in rows)
    match = next((r for r in rows if r['action'] == chosen), None)
    return {'status': 'OK', 'complete': complete, 'best_value': list(best) if best else best,
            'selected_value': list(match['value']) if match else None,
            'regret': None if (match is None or not complete) else
                      [best[i] - match['value'][i] for i in range(len(best))],
            'candidate_count': len(rows),
            'nodes': sum(r['nodes'] for r in rows)}


def main():
    out_dir = HERE / 'raw'
    out_dir.mkdir(parents=True, exist_ok=True)
    routes = ('play_policy', 'fast_focus', 'resource', 'maximum')
    rows = []
    for case in cases():
        for route in routes:
            world = deepcopy(case['world'])
            world._disposable_search_branch = True
            row = run_route(route, world, case['actor'], case)
            if row['status'] == 'OK':
                row['oracle'] = oracle_reference(case, row['chosen'])
                del row['chosen']
            rows.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != 'oracle'} |
                             ({'oracle': row['oracle'].get('regret')} if 'oracle' in row else {}),
                             ensure_ascii=True), flush=True)
    (out_dir / 'tactical_cases.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf8')
    # Compact summary.
    summary = {}
    for row in rows:
        key = row['route']
        entry = summary.setdefault(key, {'cases': 0, 'errors': 0, 'truncated': 0, 'time_limit': 0,
                                         'median_ms': [], 'regret_nonzero': 0, 'regret_checked': 0})
        if row['status'] != 'OK':
            entry['errors'] += 1
            continue
        entry['cases'] += 1
        entry['median_ms'].append(row['elapsed_ms'])
        if row.get('cutoff_reasons'):
            entry['truncated'] += 1
        if row.get('time_limit_reached'):
            entry['time_limit'] += 1
        oracle = row.get('oracle', {})
        if oracle.get('status') == 'OK' and oracle.get('regret') is not None:
            entry['regret_checked'] += 1
            if any(v != 0 for v in oracle['regret']):
                entry['regret_nonzero'] += 1
    for key, entry in summary.items():
        times = sorted(entry.pop('median_ms'))
        entry['median_ms'] = times[len(times) // 2] if times else None
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    (out_dir / 'tactical_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
