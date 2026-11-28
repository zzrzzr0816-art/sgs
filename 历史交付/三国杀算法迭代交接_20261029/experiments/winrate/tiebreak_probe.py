"""Show why the fast/resource search ties PASS against a winning CHOOSE.

`AggressiveResourceSearch.hint` (and therefore `FastFocusSearch.hint`) returns 0.0
for every `PASS` and for any `CHOOSE` whose answer is a dict carrying only
`activate`/`cards` and no target. The root ranking then falls through to the
tie-break tuple `(score, focus, hint, is_end_phase, -index)`, where the lower
candidate index wins. In `revealed_judgment_guidao_counterkill` PASS has index 0,
so it wins a tie against the only line that converts a public 闪 into a kill.

This script enumerates which effect operations the hint walker can value for a
CHOOSE answer, and measures the tie-break exposure across all authored cases:
how many roots collapse to an identical score.
"""
import json
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from decision_engine.offline_play_cases import cases  # noqa: E402
from decision_engine.fast_focus_search import FastFocusSearch  # noqa: E402
from decision_engine.aggressive_resource_search import AggressiveResourceSearch  # noqa: E402

VALUED_OPS = ('DAMAGE', 'RECOVER', 'DRAW', 'TRANSFER_SELECTED', 'EQUIP',
              'WINE_NEXT_SLASH_BONUS', 'CARD_MOVE', 'OPTIONAL_DISCARD',
              'DISCARD_SELECTED', 'JUDGE_BRANCH', 'RECAST_DRAW', 'SKIP_PHASE')


def main():
    report = {'hint_valued_ops': list(VALUED_OPS), 'cases': {}}
    algo = AggressiveResourceSearch(samples=1, extra_actions=0, max_nodes=1024, representatives=2, beam=4)
    for case in cases():
        world = case['world']
        actor = case['actor']
        team = world.players[actor].team
        actions = world.legal_actions(actor)
        rows = []
        for index, action in enumerate(actions):
            rows.append({'index': index, 'type': action['type'],
                         'name': (world.effective(action['parameters']['uid'], 'name', actor)
                                  if isinstance(action['parameters'].get('uid'), str)
                                  and action['parameters']['uid'] in world.cards else None),
                         'effects_ops': [e['op'] for e in algo.effects(world, action)],
                         'hint': round(algo.hint(world, action, team), 4),
                         'params': json.dumps(action['parameters'], ensure_ascii=False)})
        scores = Counter(r['hint'] for r in rows)
        report['cases'][case['case_id']] = {
            'actor': actor, 'root_count': len(rows), 'rows': rows,
            'distinct_hints': len(scores), 'largest_tie_group': max(scores.values()),
        }
    # Tie-break exposure: how often does the highest/first candidate win purely on index?
    exposure = []
    for case in cases():
        world = deepcopy(case['world'])
        world._disposable_search_branch = True
        fast = FastFocusSearch(decision_ms=1000)
        try:
            chosen, packet = fast.choose(world, case['actor'])
        except Exception as error:
            exposure.append({'case': case['case_id'], 'error': type(error).__name__ + ': ' + str(error)[:120]})
            continue
        rankings = packet.get('rankings', [])
        top = rankings[0] if rankings else None
        tied = [r for r in rankings if top and r['score'] == top['score']]
        exposure.append({'case': case['case_id'], 'roots': len(rankings),
                         'top_score': top['score'] if top else None,
                         'tied_at_top': len(tied),
                         'zero_scored_roots': sum(1 for r in rankings if r['score'] == 0),
                         'zero_scored_chosen': bool(top and top['score'] == 0)})
    report['fast_focus_tie_exposure'] = exposure
    out = HERE / 'raw' / 'tiebreak_probe.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    for case_id, data in report['cases'].items():
        print('%-46s roots=%-3d distinct_hints=%-3d largest_tie=%d' %
              (case_id, data['root_count'], data['distinct_hints'], data['largest_tie_group']))
        if data['distinct_hints'] <= 2:
            for row in data['rows']:
                print('     idx=%-2d hint=%-8s %-14s ops=%s' %
                      (row['index'], row['hint'], row['type'], row['effects_ops']))
    print()
    zero = sum(1 for r in exposure if r.get('zero_scored_chosen'))
    print('fast_focus chose a zero-scoring root in %d/%d cases' % (zero, len(exposure)))
    for row in exposure:
        print('  ', json.dumps(row, ensure_ascii=False))
    print('wrote', out)


if __name__ == '__main__':
    main()
