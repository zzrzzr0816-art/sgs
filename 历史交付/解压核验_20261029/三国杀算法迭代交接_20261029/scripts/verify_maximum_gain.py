"""Independent offline verification of full-width algorithmic root maxima."""
import json
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description='离线逐候选最大收益独立验证')
    parser.add_argument('--output', type=Path, default=ROOT / '模拟日志/纯算法最大收益独立验证_20261015.json')
    args = parser.parse_args()
    from decision_engine.offline_guard import no_network
    with no_network() as network:
        from decision_engine.maximum_gain_search import MaximumGainSearch, SearchIncomplete
        from decision_engine.offline_play_cases import cases
        from decision_engine.offline_play_oracle import SettlementOracle
        from copy import deepcopy
        records = []
        for case in cases():
            world, actor = case['world'], case['actor']
            solver = MaximumGainSearch(extra_actions=case['extra_actions'], max_nodes=20000,
                                       information_mode='FIXTURE_COMPLETE_STATE', finish_discard=False)
            try:
                action, report = solver.choose(world, actor)
            except SearchIncomplete as exc:
                records.append({'case_id': case['case_id'], 'search_complete': False, 'search': exc.report})
                continue
            oracle = SettlementOracle().evaluate(world, actor, case['extra_actions'])
            expected = {row['action']['action_id']: row for row in oracle}
            root_values_equal = all(row['value'] == expected[row['action']['action_id']]['value'] for row in report['rankings'])
            oracle_complete = all(row['complete'] for row in oracle)
            trial = deepcopy(world)
            for step in report['selected_plans'][0]['sequence']:
                trial.step(step)
            row = {'case_id': case['case_id'], 'search_complete': report['search_complete'],
                   'oracle_complete': oracle_complete, 'all_root_values_equal_oracle': root_values_equal,
                   'selected_is_maximum': report['selected_value'] == max(r['value'] for r in oracle),
                   'principal_value_equal': solver.objective(trial, world.players[actor].team) == report['selected_value'],
                   'replay_equal': trial.digest() == trial.replay().digest(), 'search': report}
            records.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != 'search'}), flush=True)
        flags = ('search_complete', 'oracle_complete', 'all_root_values_equal_oracle', 'selected_is_maximum',
                 'principal_value_equal', 'replay_equal')
        summary = {'cases': len(records), 'passed': sum(all(r.get(k) is True for k in flags) for r in records),
                   'root_candidates': sum(r['search']['candidate_count'] for r in records),
                   'search_nodes': sum(r['search']['search_nodes'] for r in records)}
    report = {'provenance': 'AUTHORED_FIXTURE_RUNTIME_ENUMERATION', 'training_eligible': False,
              'model_api_calls': 0, 'network': network,
              'scope': 'Privileged complete-state fixed scenarios and specified horizon. Not a hidden-information or unbounded optimum.',
              'summary': summary, 'records': records}
    output = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(summary), flush=True)
    return 0 if summary['passed'] == summary['cases'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
