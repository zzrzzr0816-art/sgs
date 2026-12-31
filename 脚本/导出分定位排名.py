# -*- coding: utf-8 -*-
"""按“上榜/未上榜 × 进攻/辅助/防御/均衡”分组导出排名。"""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSV_FILE = ROOT / '输出报告' / 'IR位置预测_353.csv'
OUT = ROOT / '输出报告' / '分定位排名.md'

ROLES = ['进攻', '辅助', '防御', '均衡']


def main():
    rows = list(csv.DictReader(CSV_FILE.open(encoding='utf-8-sig')))
    for row in rows:
        for seat in ('P1', 'P2', 'P3', 'P4', 'avg'):
            row[seat] = float(row[seat])
    lines = ['# 分定位排名（上榜 / 未上榜 × 进攻 / 辅助 / 防御 / 均衡）', '']
    for ranked, label in ((True, '上榜'), (False, '未上榜')):
        subset = [row for row in rows if bool(row['actual_tier']) == ranked]
        for role in ROLES:
            group = sorted([row for row in subset if row['role'] == role],
                           key=lambda item: -item['avg'])[:30]
            if not group:
                continue
            lines.append(f'## {label} · {role}（{len(group)}）')
            lines.append('')
            lines.append('| # | 武将 | P1 | P2 | P3 | P4 | 综合 | 实际档位 |')
            lines.append('|---:|---|---:|---:|---:|---:|---:|---|')
            for index, row in enumerate(group, 1):
                lines.append(
                    f"| {index} | {row['name']} | {row['P1']:.2f} | {row['P2']:.2f} | "
                    f"{row['P3']:.2f} | {row['P4']:.2f} | {row['avg']:.2f} | "
                    f"{row['actual_tier'] or '-'} |"
                )
            lines.append('')
    OUT.write_text('\n'.join(lines), encoding='utf-8')
    print(OUT)
    for ranked, label in ((True, '上榜'), (False, '未上榜')):
        for role in ROLES:
            group = sorted([row for row in rows
                            if bool(row['actual_tier']) == ranked and row['role'] == role],
                           key=lambda item: -item['avg'])[:5]
            if group:
                print(label, role, [row['name'] for row in group])


if __name__ == '__main__':
    main()
