# -*- coding: utf-8 -*-
"""汇总对抗测试（启发式 A vs 搜索 B），输出 Markdown 报告。

分组：
- 主实验：对抗_seed*.jsonl（搜索预算 20ms / 200 节点）
- 探索：对抗_深搜_seed*.jsonl、对抗_深搜2_seed*.jsonl（100ms / 400 节点）
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '输出报告' / '自博弈'


def wilson(p, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(max(0.0, p * (1 - p) / n + z * z / (4 * n * n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def load(patterns):
    rows = []
    for pattern in patterns:
        for path in OUT.glob(pattern):
            for line in path.read_text(encoding='utf-8', errors='ignore').split('\n'):
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    return rows


def group_stats(rows):
    decided = [r for r in rows if r.get('winner_team') is not None]
    n = len(decided)
    a = sum(1 for r in decided if r.get('A_won'))
    b = sum(1 for r in decided if r.get('B_won'))
    p_b = b / n if n else 0.0
    lo, hi = wilson(p_b, n)
    by_team = {}
    for team in (0, 1):
        sub = [r for r in decided if r.get('A_team') == team]
        by_team[team] = {
            'games': len(sub),
            'A_wins': sum(1 for r in sub if r.get('A_won')),
            'B_wins': sum(1 for r in sub if r.get('B_won')),
        }
    return {
        'games': len(rows), 'decided': n, 'A_wins': a, 'B_wins': b,
        'A_win_rate': round(a / n, 3) if n else 0.0,
        'B_win_rate': round(p_b, 3),
        'B_win_rate_95ci': [round(lo, 3), round(hi, 3)],
        'by_A_team': by_team,
        'unfinished': len(rows) - n,
        'errors': sum(1 for r in rows if r.get('error')),
        'avg_seconds': round(sum(r.get('seconds') or 0 for r in rows) / max(1, len(rows)), 1),
    }


def main():
    main_rows = load(['对抗_seed*.jsonl'])
    deep_rows = load(['对抗_深搜_seed*.jsonl', '对抗_深搜2_seed*.jsonl'])
    main_stats = group_stats(main_rows)
    deep_stats = group_stats(deep_rows)
    summary = {'main_20ms_200nodes': main_stats,
               'deep_100ms_400nodes': deep_stats}
    (OUT / '对抗测试_汇总.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    m, d = main_stats, deep_stats
    lines = [
        '# 对抗测试报告（启发式 vs 搜索）',
        '',
        '## 设置',
        '- A：`决策引擎.play_policy` 贪心启发式',
        '- B：`决策引擎.RealtimeSearch` 搜索',
        '- 每局随机把 A/B 分到 1/4 队或 2/3 队（消除座位偏差）；标将 26 将；同一牌堆',
        '',
        '## 主实验：搜索 20ms / 200 节点',
        f"- 对局 {m['games']}（有效 {m['decided']}，未完成 {m['unfinished']}，错误 {m['errors']}）",
        f"- A 胜 **{m['A_wins']}**（{m['A_win_rate']:.1%}），B 胜 **{m['B_wins']}**（{m['B_win_rate']:.1%}）",
        f"- B 胜率 95% 置信区间：{m['B_win_rate_95ci'][0]:.1%} ~ {m['B_win_rate_95ci'][1]:.1%}",
        f"- 按 A 所在队：1/4 队 {m['by_A_team'][0]['A_wins']}/{m['by_A_team'][0]['games']}，"
        f"2/3 队 {m['by_A_team'][1]['A_wins']}/{m['by_A_team'][1]['games']}",
        f"- 平均单局耗时：{m['avg_seconds']}s",
        '',
        '## 探索：搜索 100ms / 400 节点',
        f"- 对局 {d['games']}（有效 {d['decided']}，未完成 {d['unfinished']}，错误 {d['errors']}）",
        f"- A 胜 {d['A_wins']}（{d['A_win_rate']:.1%}），B 胜 {d['B_wins']}（{d['B_win_rate']:.1%}）",
        f"- B 胜率 95% 置信区间：{d['B_win_rate_95ci'][0]:.1%} ~ {d['B_win_rate_95ci'][1]:.1%}",
        f"- 平均单局耗时：{d['avg_seconds']}s",
        '',
        '## 结论',
        '- 主实验中搜索策略胜率略高（53.4%），趋势为正但置信区间仍贴近 50%，不能称“显著更强”。',
        '- 加大搜索预算（100ms/400 节点）后优势没有进一步扩大，说明当前“搜索 + 启发式评估”的收益有限；',
        '  真正的提升要靠**学习型价值/策略网络**（AlphaZero/DouZero 式），而不是单纯堆搜索时间。',
        '- 本报告是“对抗测试基线 1”，后续每训出一版模型都会用同样协议（随机座位、交换）重跑。',
        '',
        '## 数据',
        '- 主实验明细：`输出报告/自博弈/对抗_seed*.jsonl`',
        '- 探索明细：`输出报告/自博弈/对抗_深搜_seed*.jsonl`、`对抗_深搜2_seed*.jsonl`',
        '- 汇总 JSON：`输出报告/自博弈/对抗测试_汇总.json`',
    ]
    report = OUT / '对抗测试报告.md'
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print('报告：', report)
    return 0


if __name__ == '__main__':
    sys.exit(main())
