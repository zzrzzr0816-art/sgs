# -*- coding: utf-8 -*-
"""导出 IR 位置模型的前 50 与武将库。"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import 决策引擎.选将评分器 as S  # noqa: E402

CSV_FILE = ROOT / '输出报告' / 'IR位置预测_353.csv'
MD_FILE = ROOT / '输出报告' / '四位置前50_IR.md'
JSON_FILE = ROOT / '输出报告' / '武将库_IR.json'


def main():
    rows = list(csv.DictReader(CSV_FILE.open(encoding='utf-8-sig')))
    for row in rows:
        for seat in ('P1', 'P2', 'P3', 'P4'):
            row[seat] = float(row[seat])
        row['avg'] = float(row['avg'])
    JSON_FILE.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    lines = ['# IR 四位置前 50', '']
    for seat in ('P1', 'P2', 'P3', 'P4'):
        ranked = sorted(rows, key=lambda item: -item[seat])[:50]
        lines.append(f'## {seat}')
        lines.append('')
        for start in range(0, 50, 10):
            cells = []
            for index in range(start, start + 10):
                if index < len(ranked):
                    item = ranked[index]
                    tier = f"（{item['actual_tier']}档）" if item['actual_tier'] else ''
                    cells.append(f"{index + 1}. {item['name']} {item[seat]:.2f}{tier}")
            lines.append('| ' + ' | '.join(cells) + ' |')
        lines.append('')
    MD_FILE.write_text('\n'.join(lines), encoding='utf-8')
    print(MD_FILE)
    print(JSON_FILE)
    for seat in ('P1', 'P2', 'P3', 'P4'):
        print(seat, [row['name'] for row in sorted(rows, key=lambda item: -item[seat])[:10]])


if __name__ == '__main__':
    main()
