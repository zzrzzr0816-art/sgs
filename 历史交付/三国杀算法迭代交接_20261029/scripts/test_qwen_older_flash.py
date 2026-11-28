"""Six nonthinking calls and two short-thinking checks on the critical skill chain."""
from pathlib import Path
import json, sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_qwen_zhi_pilot import run, ROOT


def compare():
    targets = [('qwen3.7-flash', 'qwen37flash_zhi_none_20261006'),
               ('qwen3.5-flash', 'qwen35flash_zhi_none_20261006')]
    result_path = ROOT / 'logs/qwen_older_flash_comparison_20261006.json'
    if result_path.exists() or any((ROOT / 'logs' / d / 'report.json').exists() for _, d in targets):
        raise RuntimeError('report_exists_stop_before_spending')
    comparison = {'max_calls': 8, 'new_calls': 0, 'models': {},
        'design': 'Three same-message fixed cases per model, nonthinking first; one budget256 critical-case check per model. Critical-only thinking checks are not a full thinking benchmark.'}
    def save():
        result_path.write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding='utf-8')
    save()
    for model, directory in targets:
        run(model, directory, modes=('none',))
        report = json.loads((ROOT / 'logs' / directory / 'report.json').read_text(encoding='utf-8'))
        comparison['new_calls'] += len(report['rows'])
        comparison['models'][model] = {'none': report.get('summary', {}).get('none'), 'critical_short_thinking': None}
        save()
        if report.get('stopped_reason'):
            return
    for model, directory in targets:
        report = json.loads((ROOT / 'logs' / directory / 'report.json').read_text(encoding='utf-8'))
        critical = next(r for r in report['rows'] if r['case_id'] == 'seal_then_duel')
        if critical['source'] == 'llm':
            short_directory = directory.replace('_none_', '_budget256_')
            run(model, short_directory, modes=('budget256',), case_ids=('seal_then_duel',), thinking_budget=256)
            short = json.loads((ROOT / 'logs' / short_directory / 'report.json').read_text(encoding='utf-8'))
            comparison['new_calls'] += len(short['rows'])
            comparison['models'][model]['critical_short_thinking'] = short['rows'][0]
            save()
            if short.get('stopped_reason'):
                return
    print(json.dumps(comparison, ensure_ascii=True), flush=True)


if __name__ == '__main__':
    compare()
