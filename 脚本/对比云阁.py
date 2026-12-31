# -*- coding: utf-8 -*-
"""把外部强度分档与本地 353 榜交叉对照。"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / '输出报告'

tiers = json.loads((ROOT / '规则资产' / '外部强度表_云阁.json').read_text(encoding='utf-8'))
rows = list(csv.DictReader(open(R / '计分项_武将汇总.csv', encoding='utf-8-sig')))
rows.sort(key=lambda r: -float(r['总分']))
idx = {r['武将']: i for i, r in enumerate(rows, 1)}
score = {r['武将']: float(r['总分']) for r in rows}

lines = ['# 外部强度分档 vs 本模型 353 榜', '',
         f"来源：{tiers['source']}", '', '## 云阁梯度', '',
         '| 档 | 武将 | 本榜排名 | 本榜分 |', '|---|---|---:|---:|']
me = []
for t, group in enumerate(tiers['云阁']):
    for n in group:
        rank = idx.get(n)
        s = score.get(n)
        lines.append(f'| T{t} | {n} | {rank if rank else "—"} | {s:.2f} |' if rank else f'| T{t} | {n} | — | — |')
        if rank:
            me.append((t, n, rank, s))

for key in ('375', '185', '宝珠'):
    lines += ['', f'## {key}', '', '| 武将 | 本榜排名 | 本榜分 |', '|---|---:|---:|']
    for n in tiers[key]:
        rank = idx.get(n)
        lines.append(f'| {n} | {rank if rank else "—"} | {score[n]:.2f} |' if rank else f'| {n} | — | — |')

(R / '云阁对照.md').write_text('\n'.join(lines), encoding='utf-8')

print('== 云阁 T0/T1 的本榜排名 ==')
for t, n, rank, s in me:
    if t <= 1:
        print(f'T{t} {n}: #{rank} {s:.2f}')
print('\n== 本榜前 10 在云阁的档位 ==')
tmap = {}
for t, group in enumerate(tiers['云阁']):
    for n in group:
        tmap[n] = t
for r in rows[:10]:
    n = r['武将']
    print(f"#{idx[n]} {n} {float(r['总分']):.2f} 云阁T{tmap.get(n, '未列')}")
print('\n->', R / '云阁对照.md')
