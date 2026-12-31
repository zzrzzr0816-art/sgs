# -*- coding: utf-8 -*-
"""把 351 将的连招/主计划/跨回合全部推一遍，输出报告。"""
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 决策引擎.连招推演 import POOL, infer  # noqa: E402

rows = []
types = Counter()
cross_types = Counter()
plan_only = []
no_plan = []
with_cross = 0
for gid, row in POOL.items():
    result = infer(gid)
    name = row.get('name') or gid
    for chain in result['chains']:
        types[chain['name']] += 1
    for chain in result['cross_turn']:
        cross_types[chain['name']] += 1
    if result['cross_turn']:
        with_cross += 1
    if not result['chains']:
        if result['plan'] != '待定':
            plan_only.append(name)
        else:
            no_plan.append(name)
    rows.append({'name': name, 'id': gid, 'burst': result['burst'],
                 'plan': result['plan'], 'chains': [c['name'] for c in result['chains']],
                 'cross_score': result['cross_score'],
                 'cross': [c['name'] for c in result['cross_turn']],
                 'lethal': result['lethal']})
rows.sort(key=lambda item: (-item['burst'], -item['lethal']['lethal_pressure']))
cross_rows = sorted(rows, key=lambda item: -item['cross_score'])

lines = [f'# 连招推演（{len(rows)} 将）', '',
         f'- 有明确同回合连招：{len(rows) - len(plan_only) - len(no_plan)} 将',
         f'- 有跨回合连招：{with_cross} 将',
         f'- 只有主计划、无连招：{len(plan_only)} 将',
         f'- 待定：{len(no_plan)} 将', '',
         '## 同回合连招类型', '']
for key, value in types.most_common():
    lines.append(f'- {key}: {value}')
lines += ['', '## 跨回合连招类型', '']
for key, value in cross_types.most_common():
    lines.append(f'- {key}: {value}')
lines += ['', '## 同回合爆发前 30', '',
          '| # | 武将 | burst | 斩杀压力 | 计划 | 连招 |',
          '|---|---|---|---|---|---|']
for index, item in enumerate(rows[:30], 1):
    chains = '、'.join(item['chains'][:4])
    lines.append(f"| {index} | {item['name']} | {item['burst']:.1f} | "
                 f"{item['lethal']['lethal_pressure']:.2f} | {item['plan']} | {chains} |")
lines += ['', '## 跨回合前 30', '',
          '| # | 武将 | 跨回合分 | 跨回合连招 |',
          '|---|---|---|---|']
for index, item in enumerate(cross_rows[:30], 1):
    lines.append(f"| {index} | {item['name']} | {item['cross_score']:.1f} | " +
                 '、'.join(item['cross'][:4]) + ' |')
lines += ['', '## 只有主计划（无连招）示例', '', '、'.join(plan_only[:80])]
report = ROOT / '输出报告' / '连招推演_351将.md'
report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
print('report', report)
print('with_chains', len(rows) - len(plan_only) - len(no_plan),
      'with_cross', with_cross, 'plan_only', len(plan_only), 'no_plan', len(no_plan))
print('cross_types', cross_types.most_common())
for item in cross_rows[:10]:
    print(item['name'], item['cross_score'], item['cross'][:4])
