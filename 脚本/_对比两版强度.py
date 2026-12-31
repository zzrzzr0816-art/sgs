# -*- coding: utf-8 -*-
import csv
from scipy.stats import spearmanr

a = list(csv.DictReader(open(r'输出报告\2v2_强度_353.csv', encoding='utf-8-sig')))
b = list(csv.DictReader(open(r'输出报告\2v2_强度_353_位置模型.csv', encoding='utf-8-sig')))
sa = {r['武将']: float(r['单走分']) for r in a}
sb = {r['武将']: float(r['单走分']) for r in b}
names = list(sa)
print('两版强度 Spearman', round(spearmanr([sa[n] for n in names], [sb[n] for n in names])[0], 3))
ta = [r['武将'] for r in a[:20]]
tb = [r['武将'] for r in b[:20]]
print('前20重合', len(set(ta) & set(tb)))
ra = {r['武将']: r['排名'] for r in a}
rb = {r['武将']: r['排名'] for r in b}
for n in ['神吕布', '谋诸葛亮', '志孙权', '庞德公', '司马昭', '极赵云', '界夏侯渊']:
    print(f'  {n}: 计分项#{ra.get(n)}  位置模型#{rb.get(n)}')
