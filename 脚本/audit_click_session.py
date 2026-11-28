"""实机点击验收：解析一次实机会话的 inputs.jsonl / session.json。

用法：
  python -X utf8 脚本/audit_click_session.py 对局记录/实机识屏_20261127_xxxxxx
输出点击总数、下一帧确认率、未确认明细、拒绝原因、错误与计划来源统计。
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

CLICK_KINDS = {'AUTO_CLICK', 'SINGLE_CLICK', 'MANUAL_CLICK'}


def _rows(path: Path):
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            yield row


def audit(run: Path) -> dict:
    inputs = run / 'inputs.jsonl'
    rows = list(_rows(inputs)) if inputs.exists() else []
    clicks, verifications, refused, errors = [], [], [], []
    for row in rows:
        kind = row.get('kind')
        if kind in CLICK_KINDS:
            clicks.append(row)
        elif kind == 'EFFECT_VERIFICATION':
            verifications.append(row)
        elif kind in ('CLICK_REFUSED', 'MANUAL_REFUSED'):
            refused.append(row)
        elif kind == 'ERROR':
            errors.append(row)

    by_action = {}
    for verification in verifications:
        by_action.setdefault(verification.get('action_id'), []).append(verification)

    steps = Counter()
    sources = Counter()
    matched = []
    for index, click in enumerate(clicks):
        plan = click.get('plan') or {}
        action_id = plan.get('action_id')
        step = plan.get('step') or plan.get('action_kind') or 'UNKNOWN'
        steps[step] += 1
        sources[plan.get('source') or plan.get('action_kind') or 'UNKNOWN'] += 1
        verified = by_action.get(action_id) or []
        final = verified[-1] if verified else {}
        matched.append({
            'index': index + 1,
            'time': click.get('time'),
            'step': step,
            'point': plan.get('point'),
            'expect': plan.get('expect'),
            'verified': final.get('verified'),
            'elapsed_ms': final.get('elapsed_ms'),
            'elapsed_s': click.get('receipt', {}).get('elapsed_s'),
            'status': ('CONFIRMED' if final.get('verified') is True
                       else 'NOT_OBSERVED' if final.get('verified') is False
                       else 'NO_VERIFICATION'),
            'frame_path': final.get('frame_path'),
        })

    session = {}
    session_path = run / 'session.json'
    if session_path.exists():
        try:
            session = json.loads(session_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            session = {}

    confirmed = sum(1 for row in matched if row['status'] == 'CONFIRMED')
    not_observed = sum(1 for row in matched if row['status'] == 'NOT_OBSERVED')
    approval_rate = (confirmed / len(matched) * 100) if matched else None
    return {
        'run': run.name,
        'inputs_rows': len(rows),
        'clicks': len(clicks),
        'clicks_confirmed_by_next_frame': confirmed,
        'clicks_not_observed': not_observed,
        'clicks_without_verification': sum(
            1 for row in matched if row['status'] == 'NO_VERIFICATION'),
        'confirmation_rate_pct': (round(approval_rate, 1)
                                  if approval_rate is not None else None),
        'by_step': dict(steps),
        'by_source': dict(sources),
        'refusals': dict(Counter(
            (row.get('reason_code') or row.get('reason') or 'UNKNOWN')
            for row in refused)),
        'refusal_count': len(refused),
        'errors': dict(Counter(
            (row.get('reason_code') or row.get('reason') or 'UNKNOWN')
            for row in errors)),
        'error_count': len(errors),
        'session': {
            key: session.get(key) for key in (
                'frame_policy', 'frames_saved', 'frames_dropped',
                'clicks', 'auto_click_enabled_at_exit', 'ui_fallback',
                'click_plan_counts', 'plan_source_counts',
                'world_status_counts', 'error_count')
            if key in session
        },
        'details': matched,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('run', help='对局记录下的会话目录')
    parser.add_argument('--out', type=Path, default=None)
    args = parser.parse_args()
    run = Path(args.run)
    if not run.is_absolute():
        direct = Path.cwd() / run
        run = direct if direct.is_dir() else (
            Path(__file__).resolve().parents[1] / '对局记录' / args.run)
    if not run.is_dir():
        raise SystemExit(f'找不到会话目录：{run}')
    report = audit(run)
    out = args.out or run / 'click_audit.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    summary = {key: value for key, value in report.items() if key != 'details'}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f'\n详细点位列已写入 {out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
