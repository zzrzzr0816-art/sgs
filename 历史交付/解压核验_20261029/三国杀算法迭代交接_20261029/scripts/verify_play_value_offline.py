"""Offline, executable counterfactual checks. Never import provider experiments."""
import json
import sys
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='模拟日志/出牌收益离线反事实验证_20261015.json')
    args = parser.parse_args()
    from decision_engine.offline_guard import no_network
    with no_network() as network:
        from decision_engine.offline_play_cases import cases
        from decision_engine.offline_play_oracle import verify_case
        from decision_engine.play_policy import choose_action
        records = []
        for case in cases():
            row = verify_case(case, choose_action)
            records.append(row)
            print(json.dumps({k: row[k] for k in ('case_id', 'selected_value', 'best_value', 'missed_high_value', 'complete', 'nodes')}, ensure_ascii=True), flush=True)
        summary = {'cases': len(records), 'complete': sum(r['complete'] for r in records),
                   'missed_high_value': sum(r['missed_high_value'] is True for r in records),
                   'inconclusive': sum(r['missed_high_value'] is None for r in records),
                   'replay_equal': all(r['replay_equal'] for r in records)}
    report = {'provenance': 'authored_fixture_with_runtime_counterfactuals', 'training_eligible': False,
              'oracle_scope': 'fixed complete-state fixtures, actual settlement minimax, bounded continuation; not win-rate or hidden-information optimality',
              'network': network, 'model_api_calls': 0, 'summary': summary, 'records': records}
    output = ROOT / args.output
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    main()
