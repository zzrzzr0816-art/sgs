# -*- coding: utf-8 -*-
"""导出 353 将多标签定位。"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 决策引擎.技能IR import load_ir  # noqa: E402
from 决策引擎.定位标签 import tags, TAGS  # noqa: E402

OUT = ROOT / '输出报告' / '定位标签_353.json'
MD = ROOT / '输出报告' / '定位标签总览.md'


def main():
    rows = []
    counts = Counter()
    for gid, row in load_ir().items():
        result = tags(gid)
        rows.append({'id': gid, 'name': row.get('name'),
                     'tags': result['tags'], 'scores': result['scores']})
        for tag in result['tags']:
            counts[tag] += 1
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    lines = ['# 353 将多标签定位', '']
    lines.append('| 标签 | 数量 |')
    lines.append('|---|---:|')
    for tag in TAGS:
        lines.append(f'| {tag} | {counts[tag]} |')
    lines.append('')
    lines.append('## 示例')
    lines.append('')
    examples = ('孙寒华', '谋孙尚香', '界姜维', '庞统', '界廖化',
                '陆绩', '李昭焦伯', '郝昭', '司马师', '志张角')
    for name in examples:
        item = next((row for row in rows if row['name'] == name), None)
        if item:
            lines.append(f"- {name}：{' / '.join(item['tags'])}")
    MD.write_text('\n'.join(lines), encoding='utf-8')
    print(OUT)
    print(MD)
    print(counts)


if __name__ == '__main__':
    main()
