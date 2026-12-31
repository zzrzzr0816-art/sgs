# -*- coding: utf-8 -*-
"""导出完整强度榜（353 将）到 Markdown，便于通读。"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / '输出报告'

rows = list(csv.DictReader(open(REPORT / '计分项_武将汇总.csv', encoding='utf-8-sig')))
rows.sort(key=lambda r: -float(r['总分']))

extra = {r['武将']: r for r in csv.DictReader(open(REPORT / '2v2_强度_353.csv', encoding='utf-8-sig'))}
skills = {}
for g in json.loads((REPORT / '技能IR_353.json').read_text(encoding='utf-8')):
    skills[g['name']] = '/'.join(s.get('name', '') for s in g.get('skills') or [])

N = len(rows)
TIERS = [(0.02, 'S'), (0.08, 'A'), (0.20, 'B'), (0.45, 'C'), (1.01, 'D')]


def tier(rank):
    q = rank / N
    for cut, label in TIERS:
        if q <= cut:
            return label
    return 'D'


lines = ['# 武将强度榜 353（2v2 · 计分项版 + 六维修正）', '',
         f'> 共 {N} 将，按总分排序。总分 = 技能分 + 体力上限×2 + 转化/联动/输出/兑现/爆发/生存。',
         '> 分档按排名分位：S 前 2%、A 前 8%、B 前 20%、C 前 45%、其余 D。', '',
         '| 排名 | 档 | 武将 | 总分 | 技能分 | 血分 | 转化 | 联动 | 输出 | 兑现 | 爆发 | 生存 | 队友 | 持有档 | 定位 | 技能 |',
         '|---:|:--:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|']
for i, r in enumerate(rows, 1):
    name = r['武将']
    e = extra.get(name, {})
    lines.append(
        f"| {i} | {tier(i)} | {name} | {float(r['总分']):.2f} | {float(r['技能总分']):.2f} | "
        f"{float(r['血量分']):.1f} | {r.get('转化分', '0')} | {r.get('联动分', '0')} | {r.get('输出分', '0')} | {r.get('兑现分', '0')} | "
        f"{r.get('爆发分', '0')} | {r.get('生存分', '0')} | {r.get('队友分', '0')} | "
        f"{e.get('持有档', '')} | {e.get('定位', '')} | {skills.get(name, '')} |"
    )

out = REPORT / '2v2_强度榜_353.md'
out.write_text('\n'.join(lines), encoding='utf-8')
print(out)
print('rows', len(rows))
