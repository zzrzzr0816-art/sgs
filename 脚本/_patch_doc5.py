# -*- coding: utf-8 -*-
import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / '输出报告'

rows = list(csv.DictReader(open(R / '计分项_武将汇总.csv', encoding='utf-8-sig')))
rows.sort(key=lambda r: -float(r['总分']))

table = ['| # | 武将 | 总分 | 技能 | 血 |', '|---:|---|---:|---:|---:|']
for i, r in enumerate(rows[:15], 1):
    table.append(f"| {i} | {r['武将']} | {float(r['总分']):.2f} | {float(r['技能总分']):.2f} | {float(r['血量分']):.0f} |")
new = '\n'.join(table)

doc = R / '2v2组合评分_说明.md'
s = doc.read_text(encoding='utf-8')
s2 = re.sub(r'\| # \| 武将 \| 总分 \| 技能 \| 血 \|\n\|[-:|\s]+\|\n(?:\|.*\n){15}', new + '\n', s)
if s2 == s:
    print('NO MATCH')
else:
    doc.write_text(s2, encoding='utf-8')
    print('patched')
