# -*- coding: utf-8 -*-
"""选将模块验收：随机 500 框 + 边界 + 已知连招。"""
from __future__ import annotations

import json
import random
import sys
import time
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 决策核心 import all_profiles, evaluate_box, total_score  # noqa: E402

profiles = all_profiles()
by_name = {p['general']: p for p in profiles}
names = list(by_name)
rng = random.Random(20261213)

stats = {
    'boxes': 0, 'best_missing': 0, 'invalid_seat': 0, 'distinct': 0,
    'combo': 0, 'coverage': 0, 'no_damage_pair': 0, 'diff_from_pure': 0,
}
times = []
for _ in range(500):
    box = rng.sample(names, 10)
    started = time.perf_counter()
    result = evaluate_box(box)
    times.append((time.perf_counter() - started) * 1000)
    stats['boxes'] += 1
    best = result['best']
    if not best:
        stats['best_missing'] += 1
        continue
    if tuple(best['seats']) not in {(1, 4), (4, 1), (2, 3), (3, 2)}:
        stats['invalid_seat'] += 1
    if best['a'] != best['b']:
        stats['distinct'] += 1
    if best['combo_bonus'] > 0:
        stats['combo'] += 1
    if best['coverage_bonus'] >= 0.5:
        stats['coverage'] += 1
    if best['score_a'] < 0.3 and best['score_b'] < 0.3:
        stats['no_damage_pair'] += 1
    pure = max(combinations(box, 2),
               key=lambda pair: total_score(by_name[pair[0]]['components']) +
               total_score(by_name[pair[1]]['components']))
    if {best['a'], best['b']} != set(pure):
        stats['diff_from_pure'] += 1

# 边界与已知用例
cases = {}
cases['string'] = evaluate_box('极貂蝉 志徐氏 刘禅 刘焉')
cases['alias'] = evaluate_box('苏菲 极貂婵 志徐氏 刘禅')
cases['duplicates'] = evaluate_box('苏飞 苏飞 极貂蝉 极貂蝉')
cases['missing'] = evaluate_box('极貂蝉 谋小乔 邓艾')
cases['too_few'] = evaluate_box('极貂蝉')
cases['combo'] = evaluate_box(
    '极貂蝉 志徐氏 极孙尚香 志孙权 谋诸葛亮 神吕布 极刘备 华佗 界黄盖 界张角')
cases['weak'] = evaluate_box('刘禅 苏飞 凌统 刘焉 刘琦 刘表 华佗 界黄盖 界张角 界张辽')

lines = ['# 选将模块验收（2026-12-13）', '',
         '## 随机 500 组 10 框', '',
         f'- 无结果：{stats["best_missing"]}',
         f'- 非法座位：{stats["invalid_seat"]}',
         f'- 两人相同：{stats["boxes"] - stats["distinct"]}',
         f'- 有连招加成：{stats["combo"]}/{stats["boxes"]}',
         f'- 有角色覆盖：{stats["coverage"]}/{stats["boxes"]}',
         f'- 双低分（可能全弱框）：{stats["no_damage_pair"]}/{stats["boxes"]}',
         f'- 与“纯个人分相加”不同：{stats["diff_from_pure"]}/{stats["boxes"]}',
         f'- 平均耗时：{sum(times) / len(times):.1f} ms；最大 {max(times):.1f} ms',
         '', '## 已知用例', '',
         '| 用例 | 最优组合 | 强度 | 说明 |',
         '|---|---|---:|---|']
for key, result in cases.items():
    best = result.get('best')
    label = {'string': '字符串输入', 'alias': '别名/错别字', 'duplicates': '重复去重',
             'missing': '缺 IR', 'too_few': '不足 2 人', 'combo': '酒杀连招',
             'weak': '全弱将框'}.get(key, key)
    if best:
        detail = '连招 +%.1f；覆盖 %+.1f' % (best['combo_bonus'], best['coverage_bonus'])
        lines.append(f"| {label} | {best['a']} + {best['b']} | {best['strength']} | {detail} |")
    else:
        detail = result.get('error') or ('缺：' + '、'.join(result.get('missing') or []))
        lines.append(f"| {label} | — | — | {detail} |")
lines += ['', '## 边界与已知用例明细', '']
for key, result in cases.items():
    best = result.get('best')
    lines.append(f'### {key}')
    lines.append('```json')
    lines.append(json.dumps({
        'best': None if not best else [best['a'], best['b'], best['strength']],
        'missing': result.get('missing'),
        'duplicates': result.get('duplicates'),
        'error': result.get('error'),
    }, ensure_ascii=False, indent=1))
    lines.append('```')
    lines.append('')

report = ROOT / '输出报告' / '选将模块_验收_20261213.md'
report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
print('已生成', report)
print('stats', stats)
print('best combo', cases['combo']['best']['a'], cases['combo']['best']['b'],
      cases['combo']['best']['strength'])
print('best weak', cases['weak']['best']['a'], cases['weak']['best']['b'],
      cases['weak']['best']['strength'])
print('missing', cases['missing']['missing'], cases['missing']['missing_detail'])
