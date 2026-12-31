"""算法包 A/B 对比：同一批对局在不同 `SGS_ALGORITHM` 下的表现对照。

只读 `对局记录/<会话>`，不打开窗口、不点击、不调用任何远端模型。

用法：
    python -X utf8 脚本\\算法包AB对比.py --a 对局记录/xxx_A --b 对局记录/xxx_B
可选：
    --label-a ALGO_OFF --label-b ALGO_ON
    --out 输出报告/算法包AB_20261202.md   （默认写到 输出报告/）

指标：
* fps 中位数（latest-runner.json）
* 验收指标（`live_acceptance.evaluate_session`：绑定率/回合完整率/阶段覆盖/跳阶段/对账/影子）
* 决策来源分布（`plan_source`、`world_model.decision_source`）
* 世界状态分布（`world_session.status`、`world_model.status`）
* 等待原因 Top5（`plan.reason_zh`）
* 实际点击次数（`inputs.jsonl` 行数）
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sgs_core.state.live_acceptance import evaluate_session  # noqa: E402


def _iter_rows(session):
    path = Path(session) / 'observations.jsonl'
    if not path.exists():
        return
    with path.open(encoding='utf-8') as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue


def _fps(session):
    path = Path(session) / 'latest-runner.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        value = data.get('fps')
        return float(value) if value is not None else None
    except (OSError, ValueError):
        return None


def _click_rows(session):
    path = Path(session) / 'inputs.jsonl'
    if not path.exists():
        return 0
    count = 0
    with path.open(encoding='utf-8') as handle:
        for line in handle:
            if line.strip():
                count += 1
    return count


def summarize(session):
    session = Path(session)
    summary = {'session': session.name, 'exists': session.exists()}
    if not session.exists():
        return summary
    try:
        summary['acceptance'] = evaluate_session(session)
    except Exception as error:  # 会话不完整时不要让对比脚本整个挂掉
        summary['acceptance'] = {'error': f'{type(error).__name__}: {error}'}
    summary['fps'] = _fps(session)
    summary['clicks'] = _click_rows(session)
    plan_source = Counter()
    world_status = Counter()
    model_status = Counter()
    stages = Counter()
    decision_source = Counter()
    waits = Counter()
    analysis = []
    rows = 0
    for row in _iter_rows(session):
        rows += 1
        plan_source[str(row.get('plan_source') or 'UNKNOWN')] += 1
        world_status[str((row.get('world_session') or {}).get('status') or 'NONE')] += 1
        model = row.get('world_model') or {}
        model_status[str(model.get('status') or 'NONE')] += 1
        decision_source[str(model.get('decision_source') or 'NONE')] += 1
        stages[str(row.get('stage') or 'UNKNOWN')] += 1
        plan = row.get('plan') or {}
        if plan.get('kind') == 'WAIT':
            waits[str(plan.get('reason_zh') or '')[:40]] += 1
        value = row.get('analysis_ms')
        if isinstance(value, (int, float)) and value > 0:
            analysis.append(float(value))
    summary.update({
        'rows': rows,
        'plan_source': plan_source.most_common(),
        'world_status': world_status.most_common(),
        'model_status': model_status.most_common(),
        'decision_source': decision_source.most_common(),
        'stages': stages.most_common(6),
        'wait_top': waits.most_common(5),
        'analysis_median_ms': round(statistics.median(analysis), 1) if analysis else None,
    })
    return summary


def _fmt_rows(counter_rows, limit=6):
    if not counter_rows:
        return '—'
    total = sum(count for _, count in counter_rows) or 1
    parts = [f'{name} {count}({count / total:.0%})'
             for name, count in list(counter_rows)[:limit]]
    return '；'.join(parts)


def render(a, b, label_a, label_b):
    lines = [f'# 算法包 A/B 对比（{datetime.now():%Y-%m-%d %H:%M}）', '']
    lines.append(f'- A = `{label_a}`：`{a["session"]}`')
    lines.append(f'- B = `{label_b}`：`{b["session"]}`')
    lines.append('')

    def metric(key):
        ag = (a.get('acceptance') or {})
        bg = (b.get('acceptance') or {})
        am = (ag.get('metrics') or {}) if isinstance(ag, dict) else {}
        bm = (bg.get('metrics') or {}) if isinstance(bg, dict) else {}
        return am.get(key), bm.get(key)

    lines.append('## 验收指标')
    lines.append('')
    lines.append('| 指标 | A | B |')
    lines.append('|---|---|---|')
    rows = [('fps（latest-runner）', a.get('fps'), b.get('fps')),
            ('分析帧数', a.get('rows'), b.get('rows')),
            ('中位单帧分析 ms', a.get('analysis_median_ms'), b.get('analysis_median_ms')),
            ('实际点击数', a.get('clicks'), b.get('clicks')),
            ('绑定率 bound_ratio', *metric('bound_ratio')),
            ('回合完整率', *metric('turn_complete_ratio')),
            ('阶段覆盖率', *metric('phase_coverage')),
            ('跳阶段数', *metric('skipped_phases')),
            ('对账待处理', *metric('reconcile_pending')),
            ('影子对局', *metric('shadow_seen'))]
    for name, left, right in rows:
        lines.append(f'| {name} | {left if left is not None else "—"} | '
                     f'{right if right is not None else "—"} |')
    lines.append('')
    lines.append('## 分布对比')
    lines.append('')
    for title, key in (('决策来源 plan_source', 'plan_source'),
                       ('世界会话状态', 'world_status'),
                       ('世界模型状态', 'model_status'),
                       ('算法包决策来源', 'decision_source'),
                       ('阶段分布', 'stages'),
                       ('等待原因 Top5', 'wait_top')):
        lines.append(f'### {title}')
        lines.append('')
        lines.append(f'- A：{_fmt_rows(a.get(key) or [])}')
        lines.append(f'- B：{_fmt_rows(b.get(key) or [])}')
        lines.append('')
    for label, summary in ((label_a, a), (label_b, b)):
        error = (summary.get('acceptance') or {}).get('error')
        if error:
            lines.append(f'> {label} 验收计算失败：{error}')
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description='算法包 A/B 对比（只读会话）')
    parser.add_argument('--a', required=True, help='A 组会话目录')
    parser.add_argument('--b', required=True, help='B 组会话目录')
    parser.add_argument('--label-a', default='ALGO_OFF')
    parser.add_argument('--label-b', default='ALGO_ON')
    parser.add_argument('--out', default=None)
    args = parser.parse_args()

    a = summarize(args.a)
    b = summarize(args.b)
    for summary in (a, b):
        if not summary['exists']:
            print(f'会话不存在：{summary["session"]}')
            return 2
    report = render(a, b, args.label_a, args.label_b)
    print(report)
    out = Path(args.out) if args.out else (
        ROOT / '输出报告' / f'算法包AB_{datetime.now():%Y%m%d_%H%M}.md')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding='utf-8')
    print(f'已写入 {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
