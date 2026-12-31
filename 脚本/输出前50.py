# -*- coding: utf-8 -*-
import json
from pathlib import Path

rows = json.loads((Path(__file__).resolve().parents[1] / '输出报告' / '武将库.json').read_text(encoding='utf-8'))
for seat in ('P1', 'P2', 'P3', 'P4'):
    ranked = sorted(rows, key=lambda item: -item['scores'][seat])[:50]
    print('### ' + seat)
    for start in range(0, 50, 10):
        cells = []
        for index in range(start, start + 10):
            if index < len(ranked):
                item = ranked[index]
                cells.append(f"{index + 1}. {item['name']} {item['scores'][seat]}")
        print('| ' + ' | '.join(cells) + ' |')
    print()
