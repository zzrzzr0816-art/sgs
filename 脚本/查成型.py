# -*- coding: utf-8 -*-
import csv, os, collections
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
iT, iC, iS = h.index('成型回合'), h.index('发育系数'), h.index('机制评分')
c = collections.Counter(r[iT] for r in b)
print('成型回合分布:')
for k, v in c.most_common():
    print('  %-6s %3d 人  系数 %s' % (k, v, next((r[iC] for r in b if r[iT] == k), '-')))
print('\n标了 3-5 的人（%d）:' % c.get('3-5', 0))
for r in b:
    if r[iT] == '3-5':
        print('  %s %s 评分%s 强度%s' % (r[2], r[1], r[iS], r[17]))
