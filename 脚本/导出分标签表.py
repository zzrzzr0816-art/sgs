# -*- coding: utf-8 -*-
"""按多标签分别导出排名表。"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 决策引擎.定位标签 import TAGS  # noqa: E402

TAG_FILE = ROOT / '输出报告' / '定位标签_353.json'
SCORE_FILE = ROOT / '输出报告' / 'IR位置预测_353.csv'
OUT = ROOT / '输出报告' / '分标签排名.md'


def main():
    tags = {row['name']: row for row in json.loads(TAG_FILE.read_text(encoding='utf-8'))}
    scores = {row['name']: row for row in csv.DictReader(SCORE_FILE.open(encoding='utf-8-sig'))}
    lines = ['# 分标签排名', '']
    for tag in TAGS:
        group = []
        for name, row in tags.items():
            if tag not in row['tags'] or name not in scores:
                continue
            group.append((row['scores'].get(tag, 0), name))
        group.sort(key=lambda item: -float(scores[item[1]]['avg']))
        lines.append(f'## {tag}（{len(group)}）')
        lines.append('')
        lines.append('| # | 武将 | 标签分 | P1 | P2 | P3 | P4 | 综合 | 实际档位 |')
        lines.append('|---:|---|---:|---:|---:|---:|---:|---:|---|')
        for index, (tag_score, name) in enumerate(group, 1):
            row = scores[name]
            lines.append(
                f"| {index} | {name} | {tag_score:.2f} | {float(row['P1']):.2f} | "
                f"{float(row['P2']):.2f} | {float(row['P3']):.2f} | "
                f"{float(row['P4']):.2f} | {float(row['avg']):.2f} | "
                f"{row['actual_tier'] or '-'} |"
            )
        lines.append('')
    OUT.write_text('\n'.join(lines), encoding='utf-8')
    print(OUT)
    for tag in TAGS:
        group = [name for name, row in tags.items() if tag in row['tags']]
        group.sort(key=lambda name: -float(scores[name]['avg']))
        print(tag, group[:12])


if __name__ == '__main__':
    main()
