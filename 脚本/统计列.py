# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
cols = ['适配座次', '最佳搭档', '克制与怕', '对局攻略', '公式化打法']
idx = {c: h.index(c) for c in cols}
print('列位置: ' + ', '.join('%s=%d' % (c, idx[c]) for c in cols))
print('档  人数  ' + '  '.join('%-8s' % c for c in cols))
for t in ['T1', 'T2', 'T3', '全部']:
    g = b if t == '全部' else [r for r in b if r[1] == t]
    s = '%-4s %4d ' % (t, len(g))
    for c in cols:
        i = idx[c]
        s += ' %7.1f' % (sum(len(x[i]) for x in g) / len(g))
    print(s)
