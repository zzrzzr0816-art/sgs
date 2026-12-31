# -*- coding: utf-8 -*-
import csv, os, sys, importlib
os.chdir(r'D:\sgs')
sys.path.insert(0, r'脚本')
mod, var = sys.argv[1], sys.argv[2]
D = getattr(importlib.import_module(mod), var)
W = [0.30, 0.20, 0.20, 0.15, 0.15]
p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
i = {c: h.index(c) for c in h}
M = {x[0]: x for x in D}
n = 0
for r in b:
    while len(r) < len(h):
        r.append('')
    if r[0] in M:
        nm, a, bb, c, d, e, why = M[r[0]]
        r[i['输出']], r[i['生存']], r[i['过牌']], r[i['控制']], r[i['协同']] = str(a), str(bb), str(c), str(d), str(e)
        r[i['五维依据']] = why
        r[i['机制评分']] = '%.2f' % ((a*W[0] + bb*W[1] + c*W[2] + d*W[3] + e*W[4]) * 2)
        n += 1
with open(p, 'w', encoding='utf-8-sig', newline='') as fh:
    csv.writer(fh).writerows([h] + b)
print('本批写入 %d 人，剩余待做 %d 人' % (n, sum(1 for r in b if not r[i['输出']])))
