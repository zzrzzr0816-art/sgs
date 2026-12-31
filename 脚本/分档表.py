# -*- coding: utf-8 -*-
"""分档表 v2：基于等权计数版总分重新分档"""
import json, os, csv
os.chdir(r'D:\sgs')

d = json.load(open(r'规则资产\武将纯建模分.json', encoding='utf-8'))['generals']
items = sorted(d.items(), key=lambda kv: (-kv[1]['total'], -kv[1]['n_out'], -kv[1]['core']))
n = len(items)


def role(r):
    if r['core'] >= 2:
        return '核心'
    if r['hp'] >= 5:
        return '扛压'
    o, c, s = r['n_out'], r['n_ctrl'], r['n_sup']
    top = max(o, c, s)
    if top <= 1:
        return '功能' if r['hp'] >= 4 else '弱'
    if o >= c and o >= s: return '输出'
    if c >= s: return '控制'
    return '辅助'


def why(r):
    if r['core'] >= 2 and r['acc'] != '-':
        return '累积机制 %s' % r['acc']
    return '出%d 控%d 辅%d' % (r['n_out'], r['n_ctrl'], r['n_sup'])


rows = []
for i, (name, r) in enumerate(items, 1):
    pct = i / n
    tier = 'T1' if pct <= 0.15 else ('T2' if pct <= 0.50 else 'T3')
    rows.append([tier, i, name, r['hp'], r['cap'], role(r), r['core'], r['acc'],
                 r['n_out'], r['n_ctrl'], r['n_sup'], r['total'], why(r)])

with open(r'输出报告\选将分档表.csv', 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh)
    w.writerow(['档位', '全服排名', '武将', '体力', '上限', '定位', '核心度', '累积类型',
                '输出种', '控制种', '辅助种', '总分', '依据'])
    w.writerows(rows)

from collections import Counter
print('共 %d' % n, dict(Counter(x[0] for x in rows)))
print('\n=== T1（%d 个）===' % sum(1 for x in rows if x[0] == 'T1'))
for x in rows:
    if x[0] == 'T1':
        print('  %3d %-9s %d/%d %-3s core%d %s' % (x[1], x[2], x[3], x[4], x[5], x[6], x[12]))
