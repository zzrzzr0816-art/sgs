# -*- coding: utf-8 -*-
"""解析覆盖审计：统计多少技能没解析出有效效果。"""
import csv
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / '输出报告'

SKIP = {'武将', '技能', '频率', '发动权重', '技能分', '发动难度'}
rows = list(csv.DictReader(open(R / '计分项_技能明细.csv', encoding='utf-8-sig')))

empty, near, negative = [], [], []
by_general = defaultdict(lambda: {'empty': 0, 'near': 0, 'neg': 0, 'all': 0})
for r in rows:
    vals = {k: float(v) for k, v in r.items() if k not in SKIP and k not in ('武将', '技能', '频率', '发动权重', '技能分')}
    total = sum(vals.values())
    g = by_general[r['武将']]
    g['all'] += 1
    if total == 0:
        empty.append(r)
        g['empty'] += 1
    elif total <= 1.0:
        near.append(r)
        g['near'] += 1
    if float(r['技能分']) <= 0:
        negative.append(r)
        g['neg'] += 1

print('技能总数', len(rows))
print('完全空解析', len(empty))
print('近空（有效计数<=1）', len(near))
print('技能分为负/零', len(negative))
bad = {k: v for k, v in by_general.items() if v['empty'] or v['near']}
print('涉及武将', len(bad))

lines = ['# 解析覆盖审计', '',
         f'- 技能总数：{len(rows)}',
         f'- 完全空解析：{len(empty)}',
         f'- 近空（有效计数 ≤1）：{len(near)}',
         f'- 技能分 ≤0：{len(negative)}',
         f'- 涉及武将：{len(bad)}', '',
         '| 武将 | 技能 | 空/近空 | 技能分 | 说明 |', '|---|---|---|---:|---|']
for r in empty:
    lines.append(f"| {r['武将']} | {r['技能']} | 空 | {float(r['技能分']):.2f} | 无任何有效效果 |")
for r in near:
    lines.append(f"| {r['武将']} | {r['技能']} | 近空 | {float(r['技能分']):.2f} | 只有 1 项弱计数 |")
(R / '解析覆盖审计.md').write_text('\n'.join(lines), encoding='utf-8')
print('->', R / '解析覆盖审计.md')
