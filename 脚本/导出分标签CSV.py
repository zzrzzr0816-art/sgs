# -*- coding: utf-8 -*-
"""导出分标签完整 CSV。"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 决策引擎.定位标签 import TAGS  # noqa: E402

tags = {row['name']: row for row in json.loads(
    (ROOT / '输出报告' / '定位标签_353.json').read_text(encoding='utf-8'))}
scores = {row['name']: row for row in csv.DictReader(
    (ROOT / '输出报告' / 'IR位置预测_353.csv').open(encoding='utf-8-sig'))}
out = ROOT / '输出报告' / '分标签排名.csv'
with out.open('w', newline='', encoding='utf-8-sig') as handle:
    writer = csv.writer(handle)
    writer.writerow(['tag', 'rank', 'name', 'tag_score', 'P1', 'P2', 'P3', 'P4', 'avg', 'actual_tier'])
    for tag in TAGS:
        group = [(row['scores'].get(tag, 0), name) for name, row in tags.items()
                 if tag in row['tags'] and name in scores]
        group.sort(key=lambda item: -float(scores[item[1]]['avg']))
        for index, (tag_score, name) in enumerate(group, 1):
            row = scores[name]
            writer.writerow([tag, index, name, tag_score, row['P1'], row['P2'],
                             row['P3'], row['P4'], row['avg'], row['actual_tier']])
print(out)
