# -*- coding: utf-8 -*-
"""生成说明前的数据汇总。"""
import csv
import json
from pathlib import Path

from scipy.stats import spearmanr

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / '输出报告'

rows = list(csv.DictReader(open(R / '计分项_武将汇总.csv', encoding='utf-8-sig')))
rows.sort(key=lambda r: -float(r['总分']))
idx = {r['武将']: i for i, r in enumerate(rows, 1)}

print('TOP15')
for r in rows[:15]:
    print(f"{idx[r['武将']]}|{r['武将']}|{float(r['总分']):.2f}")

print('KEY')
for n in ['谋诸葛亮', '志孙权', '志曹操', '神吕布', '庞德公', '司马昭', '极赵云', '徐荣',
          '关索', '曹婴', '孔融', '界朱桓', '神赵云', '张昌蒲', '极太史慈', '刘备', '界夏侯渊', '谋徐晃']:
    r = rows[idx[n] - 1]
    print(f"{n}|{idx[n]}|{float(r['总分']):.2f}")

print('COMBOS')
combos = list(csv.DictReader(open(R / '2v2_组合_353x353.csv', encoding='utf-8-sig')))
combos.sort(key=lambda c: -float(c['组合分']))
for c in combos[:5]:
    print(f"{c['武将A']}+{c['武将B']}|{c['组合分']}|{c['契合']}|{c['类型']}")

print('SYNERGY')
s = []
for c in combos:
    s.append((float(c['契合']), c['武将A'], c['武将B']))
s.sort(reverse=True)
for v, a, b in s[:5]:
    print(f"{a}+{b}|{v:+.2f}")

print('SIM')
d = json.load(open(R / '2v2_选将期望.json', encoding='utf-8'))
print(d['策略期望组合分'])
print(d['刷新收益'])
for k, v in d['交叉胜率'].items():
    if 'vs' in k:
        print(k, v)

print('VERSIONS')
a = {r['武将']: float(r['单将分']) for r in csv.DictReader(open(R / '2v2_强度_353.csv', encoding='utf-8-sig'))}
b = {r['武将']: float(r['单将分']) for r in csv.DictReader(open(R / '2v2_强度_353_位置模型.csv', encoding='utf-8-sig'))}
names = list(a)
print('spearman', round(spearmanr([a[n] for n in names], [b[n] for n in names])[0], 3))
ta = sorted(names, key=lambda n: -a[n])[:20]
tb = sorted(names, key=lambda n: -b[n])[:20]
print('top20_overlap', len(set(ta) & set(tb)))
