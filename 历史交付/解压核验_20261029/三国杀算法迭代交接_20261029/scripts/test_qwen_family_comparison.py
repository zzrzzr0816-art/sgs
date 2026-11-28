"""Twelve-call Plus/Max comparison; preserves earlier fixed messages and Flash logs."""
from pathlib import Path
import sys, json
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_qwen_zhi_pilot import run, ROOT


def compare():
    targets = [('qwen3.7-plus', 'qwen37plus_zhi_pilot_20261006'),
               ('qwen3.8-max', 'qwen38max_zhi_pilot_20261006')]
    for model, directory in targets:
        if (ROOT / 'logs' / directory / 'report.json').exists():
            raise RuntimeError('existing_report_stop_before_spending')
    for model, directory in targets:
        run(model, directory)
        report = json.loads((ROOT / 'logs' / directory / 'report.json').read_text(encoding='utf-8'))
        if report.get('stopped_reason'):
            print('comparison_stopped_after_provider_rejection', flush=True)
            return
    result = {'new_calls': 12, 'scope': 'One sample per case/mode. Flash is an earlier endpoint baseline, not a contemporaneous rerun.', 'models': {}}
    for directory in ('qwen_zhi_pilot_20261006', *(d for _, d in targets)):
        report = json.loads((ROOT / 'logs' / directory / 'report.json').read_text(encoding='utf-8'))
        result['models'][report['requested_model']] = report['summary']
    (ROOT / 'logs/qwen_family_comparison_20261006.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=True), flush=True)


if __name__ == '__main__':
    compare()
