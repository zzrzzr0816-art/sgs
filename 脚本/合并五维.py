# -*- coding: utf-8 -*-
import csv, os, sys
os.chdir(r'D:\sgs')
sys.path.insert(0, r'脚本')
from T1五维 import T1F, W
T1F = [x for x in T1F if x[0] != '神周瑜']
p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
for c in ['输出', '生存', '过牌', '控制', '协同', '五维依据']:
    if c not in h:
        h.append(c)
i = {c: h.index(c) for c in h}
M = {n: (a, bb, c, d, e, why) for n, a, bb, c, d, e, why in T1F}
n = 0
for r in b:
    while len(r) < len(h):
        r.append('')
    nm = r[0]
    if nm in M:
        a, bb, c, d, e, why = M[nm]
        r[i['输出']], r[i['生存']], r[i['过牌']], r[i['控制']], r[i['协同']] = str(a), str(bb), str(c), str(d), str(e)
        r[i['五维依据']] = why
        r[i['机制评分']] = '%.2f' % ((a*W[0] + bb*W[1] + c*W[2] + d*W[3] + e*W[4]) * 2)
        n += 1
with open(p, 'w', encoding='utf-8-sig', newline='') as fh:
    csv.writer(fh).writerows([h] + b)
print('写入五维 %d 人（含已单独修过的神周瑜）' % n)
print('剩余待做 %d 人' % sum(1 for r in b if not r[i['输出']]))
