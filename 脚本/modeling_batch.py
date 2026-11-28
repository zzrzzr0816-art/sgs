"""按批次执行 A–E 验收并回写报告与进度台账。

用法：
  python 脚本/modeling_batch.py --status PARTIAL --series 标 --levels ABCDE
  python 脚本/modeling_batch.py --tid 神话/神/神曹操 --levels ABCDE

任何武将的验收异常都会记录为 BLOCKED 与具体原因，不会中断整批。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
MODEL = ROOT / '武将建模'
REPORT = MODEL / '世界' / '武将模型SDK校验报告.json'
BATCH_LOG = MODEL / '世界' / '武将建模批次记录.json'
CHILD = (
    'import json,sys;'
    'from pathlib import Path;'
    'from 武将SDK.validate import validate_general, op_registries;'
    'tid,levels,root=sys.argv[1],sys.argv[2],sys.argv[3];'
    'print("RESULT"+json.dumps(validate_general(Path(root),tid,op_registries(),levels),ensure_ascii=False))'
)


def _load(path, default):
    return json.loads(path.read_text(encoding='utf8')) if path.exists() else default


def _targets(args, ledger):
    rows = ledger['characters']
    if args.tid:
        wanted = set(args.tid)
        return [row['template_id'] for row in rows if row['template_id'] in wanted]
    selected = [row for row in rows if row['model_status'] == args.status]
    if args.series:
        selected = [row for row in selected if row['series'] == args.series]
    return [row['template_id'] for row in selected]


def main():
    from 武将SDK.validate import op_registries, validate_general
    from modeling_status import build as build_ledger, OUT as LEDGER_PATH
    from install_character import _InstallLock, _write_json

    parser = argparse.ArgumentParser()
    parser.add_argument('--tid', nargs='*')
    parser.add_argument('--status', default='PARTIAL')
    parser.add_argument('--series', default=None)
    parser.add_argument('--levels', default='ABCDE')
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--timeout', type=float, default=150.0,
                        help='单将子进程超时秒数；超时记为 TIMEOUT，不拖垮整批')
    args = parser.parse_args()

    ledger = build_ledger()
    targets = _targets(args, ledger)
    if args.limit:
        targets = targets[:args.limit]
    report = _load(REPORT, {'schema_version': 'general-sdk-validation/1.0',
                            'characters': [], 'uncompiled': []})
    rows = {row['template_id']: row for row in report['characters']}
    registries = op_registries()
    log = _load(BATCH_LOG, {'schema_version': 'modeling-batch-log/1.0', 'batches': []})
    entry = {'time': datetime.now().astimezone().isoformat(timespec='seconds'),
             'levels': args.levels, 'count': len(targets), 'timeout': args.timeout,
             'finished': False, 'results': {}, 'seconds': {}}
    log['batches'].append(entry)

    def flush_log():
        with _InstallLock():
            latest = _load(BATCH_LOG, {'schema_version': 'modeling-batch-log/1.0', 'batches': []})
            batches = latest.setdefault('batches', [])
            for index, item in enumerate(batches):
                if item.get('time') == entry['time'] and item.get('levels') == entry['levels']:
                    batches[index] = entry
                    break
            else:
                batches.append(entry)
            _write_json(BATCH_LOG, latest)

    for tid in targets:
        started = time.time()
        try:
            proc = subprocess.run([sys.executable, '-c', CHILD, tid, args.levels, str(MODEL)],
                                  capture_output=True, text=True, encoding='utf-8',
                                  timeout=args.timeout, check=False)
            payload = next((line[len('RESULT'):] for line in proc.stdout.splitlines()
                            if line.startswith('RESULT')), None)
            if payload is None:
                detail = (proc.stderr or proc.stdout or 'no output').strip().splitlines()
                raise RuntimeError(detail[-1] if detail else 'no output')
            result = json.loads(payload)
            rows[tid] = {'template_id': tid, **result}
            entry['results'][tid] = result['status']
        except subprocess.TimeoutExpired:
            existing = rows.get(tid, {'template_id': tid, 'skills': []})
            levels = dict(existing.get('levels') or {})
            levels['E'] = {'level': 'E', 'status': 'TIMEOUT',
                           'problems': ['validation exceeded %ss' % args.timeout]}
            rows[tid] = {**existing, 'template_id': tid, 'status': 'PARTIAL', 'levels': levels}
            entry['results'][tid] = 'TIMEOUT'
        except Exception as error:  # 单将异常不能中断批次
            rows[tid] = {'template_id': tid, 'status': 'BLOCKED', 'skills': [],
                         'levels': {'A': {'level': 'A', 'status': 'BLOCKED',
                                          'problems': [type(error).__name__ + ': ' + str(error)],
                                          'trace': traceback.format_exc().splitlines()[-6:]}}}
            entry['results'][tid] = 'BLOCKED'
        entry['seconds'][tid] = round(time.time() - started, 1)
        flush_log()
        print(tid, entry['results'][tid], entry['seconds'][tid], flush=True)

    with _InstallLock():
        latest = _load(REPORT, {'schema_version': 'general-sdk-validation/1.0',
                                'characters': [], 'uncompiled': []})
        merged = {row['template_id']: row for row in latest.get('characters', [])}
        for tid in targets:
            if tid in rows:
                merged[tid] = rows[tid]
        ordered = [merged[key] for key in sorted(merged)]
        report = latest
        report['characters'] = ordered
        summary = {}
        for row in ordered:
            summary[row['status']] = summary.get(row['status'], 0) + 1
        report['summary'] = summary
        report['executable_characters'] = len(ordered)
        report['executable_skills'] = sum(len(row['skills']) for row in ordered)
        report['levels'] = args.levels
        report['op_registry'] = {key: len(value) for key, value in registries.items()
                                 if isinstance(value, list)}
        _write_json(REPORT, report)

        fresh = build_ledger()
        _write_json(LEDGER_PATH, fresh)

    entry['finished'] = True
    flush_log()
    print(json.dumps({'batch_size': len(targets), 'results': entry['results']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
