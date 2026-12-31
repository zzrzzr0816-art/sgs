# -*- coding: utf-8 -*-
"""导出 353 将基础排名 markdown。"""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
rows = list(csv.DictReader((ROOT / '输出报告' / 'IR位置预测_353.csv').open(encoding='utf-8-sig')))
lines = ['# 基础排名 353', '',
         '| # | 武将 | 定位 | P1 | P2 | P3 | P4 | 综合 | 实际档位 |',
         '|---:|---|---|---:|---:|---:|---:|---:|---|']
for index, row in enumerate(rows, 1):
    lines.append(
        f"| {index} | {row['name']} | {row.get('role', '')} | {float(row['P1']):.2f} | "
        f"{float(row['P2']):.2f} | {float(row['P3']):.2f} | "
        f"{float(row['P4']):.2f} | {float(row['avg']):.2f} | "
        f"{row['actual_tier'] or '-'} |"
    )
out = ROOT / '输出报告' / '基础排名_353.md'
out.write_text('\n'.join(lines), encoding='utf-8')
print(out)
print('rows', len(rows))
