# -*- coding: utf-8 -*-
"""榜单审计：列出前 N 名的逐技能计分与原文，标出可疑模式。"""
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / '输出报告'

rows = list(csv.DictReader(open(REPORT / '计分项_武将汇总.csv', encoding='utf-8-sig')))
rows.sort(key=lambda r: -float(r['总分']))

skills = {}
for r in csv.DictReader(open(REPORT / '计分项_技能明细.csv', encoding='utf-8-sig')):
    skills.setdefault(r['武将'], []).append(r)

texts = {}
for g in json.loads((REPORT / '技能IR_353.json').read_text(encoding='utf-8')):
    for s in g.get('skills') or []:
        texts[(g['name'], s['name'])] = s.get('description') or ''
for g in json.loads((ROOT / '规则资产' / '小程序武将池.json').read_text(encoding='utf-8'))['generals']:
    for s in g.get('skills') or []:
        if s.get('description'):
            texts.setdefault((g['name'], s['name']), s['description'])

FLAGS = [
    ('phase', r'跳过|翻面|只有|阶段'),
    ('两张闪', r'[两二三四]张【闪】'),
    ('AOE', r'所有(?:其他)?角色'),
    ('视为杀', r'视为使用[^。；]{0,20}【杀】'),
    ('临时技能', r'获得[^。；]{0,6}直到'),
    ('弃标记', r'弃[一二两三四五六七八九十\d]+枚[^。；]{0,6}标记'),
    ('获得弃置', r'获得[^。；]{0,14}?弃置'),
    ('失去体力', r'失去[一二两三四五\d]点体力'),
    ('距离', r'距离[1一]|攻击范围内'),
]
ITEM_KEYS = [k for k in skills[rows[0]['武将']][0] if k not in ('武将', '技能', '频率', '发动权重', '技能分')]
COEF = {}
for line in (ROOT / '脚本' / '计分项评分.py').read_text(encoding='utf-8').splitlines():
    m = re.match(r"\s*\('([^']+)', (-?[\d.]+),", line)
    if m:
        COEF[m.group(1)] = float(m.group(2))

N = 30
out = []
for rank, r in enumerate(rows[:N], 1):
    name = r['武将']
    out.append(f"{rank:2d}. {name}  {float(r['总分']):.2f}  (技能 {float(r['技能总分']):.2f} + 血 {float(r['血量分']):.1f})")
    for sk in skills.get(name, []):
        items = {k: float(sk[k]) for k in ITEM_KEYS if float(sk[k])}
        pts = sum(v * COEF.get(k, 0) for k, v in items.items())
        item_txt = ' '.join(f'{k}{v:g}' for k, v in items.items())
        text = texts.get((name, sk['技能']), '')
        hits = [tag for tag, pat in FLAGS if re.search(pat, text)]
        out.append(f"     - {sk['技能']} [{sk['频率']} w={float(sk['发动权重']):.2f}] {float(sk['技能分']):.2f} | {item_txt or '空'}"
                   + (f" | ⚠ {'/'.join(hits)}" if hits else ''))
        if text:
            out.append(f"       「{text[:70]}」")

print('\n'.join(out))
