# -*- coding: utf-8 -*-
"""汇总对抗测试：启发式 A vs 搜索 B（座位随机、交换座位已内置到每局随机分配）。"""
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


def main():
    rows = []
    for path in sorted(OUT.glob('对抗_seed*.jsonl')):
        for line in path.read_text(encoding='utf-8', errors='ignore').split('\n'):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    decided = [r for r in rows if r.get('winner_team') is not None]
    a_wins = sum(1 for r in decided if r.get('A_won'))
    b_wins = sum(1 for r in decided if r.get('B_won'))
    n = len(decided)
    p = a_wins / n if n else 0.0
    lo, hi = wilson(p, n)
    by_team = {}
    for team in (0, 1):
        sub = [r for r in decided if r.get('A_team') == team]
        by_team[team] = {
            'games': len(sub),
            'A_wins': sum(1 for r in sub if r.get('A_won')),
            'A_rate': round(sum(1 for r in sub if r.get('A_won')) / max(1, len(sub)), 3),
        }
    errors = sum(1 for r in rows if r.get('error'))
    unfinished = sum(1 for r in rows if r.get('winner_team') is None)
    avg_seconds = round(sum(r.get('seconds') or 0 for r in rows) / max(1, len(rows)), 1)
    summary = {
        'games': len(rows), 'decided': n,
        'A_heuristic_wins': a_wins, 'B_search_wins': b_wins,
        'A_win_rate': round(p, 3), 'A_win_rate_95ci': [round(lo, 3), round(hi, 3)],
        'by_A_team': by_team,
        'unfinished': unfinished, 'errors': errors,
        'avg_seconds': avg_seconds,
        'search_budget': {'decision_ms': 20, 'max_nodes': 200},
    }
    (OUT / '对抗测试_汇总.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = [
        '# 对抗测试报告（启发式 vs 搜索）',
        '',
        '## 设置',
        '- A：`决策引擎.play_policy` 贪心启发式（快）',
        '- B：`决策引擎.RealtimeSearch` 搜索（20ms / 200 节点）',
        '- 每局随机分配 A/B 到 1/4 队或 2/3 队，消除座位偏差；同一局面池（标将 26）',
        '',
        '## 结果',
        f"- 对局数：{len(rows)}（有效 {n}，未完成 {unfinished}，错误 {errors}）",
        f"- A（启发式）胜：**{a_wins}**，B（搜索）胜：**{b_wins}**",
        f"- A 胜率：**{p:.1%}**（95% 置信区间 {lo:.1%} ~ {hi:.1%}）",
        f"- 按 A 所在队拆分：1/4 队 {by_team[0]['A_wins']}/{by_team[0]['games']}（{by_team[0]['A_rate']:.1%}），"
        f"2/3 队 {by_team[1]['A_wins']}/{by_team[1]['games']}（{by_team[1]['A_rate']:.1%}）",
        f"- 平均单局耗时：{avg_seconds}s",
        '',
        '## 结论（初步）',
        ('- 搜索策略胜率高于启发式，说明搜索/评估能带来提升。'
         if b_wins > a_wins else
         '- 本次预算下搜索策略未超过启发式，需要更大搜索预算或学习型评估。'),
        '',
        '## 数据',
        f'- 明细：`输出报告/自博弈/对抗_seed*.jsonl`',
        f'- 汇总：`输出报告/自博弈/对抗测试_汇总.json`',
    ]
    report = OUT / '对抗测试报告.md'
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print('报告：', report)
    return 0


if __name__ == '__main__':
    sys.exit(main())
