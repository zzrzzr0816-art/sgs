# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
print('列数 %d' % len(h))
for i, c in enumerate(h):
    print('  %2d %s' % (i, c))
print('\n首行原始:'); print(b[0])
print('\n--- 按档 × 列 平均字数 ---')
cols = ['适配座次', '最佳搭档', '克制与怕', '对局攻略', '公式化打法']
print('档  人数  ' + '  '.join('%s' % c for c in cols))
for t in ['T1', 'T2', 'T3']:
    g = [r for r in b if r[1] == t]
    s = '%s %4d  ' % (t, len(g))
    for c in cols:
        i = h.index(c)
        s += ' %5.1f' % (sum(len(x[i]) for x in g) / len(g))
    print(s)
print('\n--- 适配座次 取值分布（前12）---')
import collections
cnt = collections.Counter(r[h.index('适配座次')] for r in b)
for k, v in cnt.most_common(12):
    print('  %-8s %d 人' % (k[:8] if k else '(空)', v))
print('\n--- 最佳搭档=任意 的人数 ---')
print(sum(1 for r in b if r[h.index('最佳搭档')] == '任意'))
