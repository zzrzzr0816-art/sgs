# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
i = {c: h.index(c) for c in h}
for r in b:
    try:
        sc = float(r[i['机制评分']])
    except:
        sc = 0.0
    try:
        k = float(r[i['发育系数']])
    except:
        k = 1.0
    r[i['机制评分']] = '%.2f' % sc
    r[i['发育后强度']] = '%.2f' % (sc * k)
b.sort(key=lambda r: -float(r[i['发育后强度']]))
N = len(b)
L1, L2 = int(N * 0.15), int(N * 0.55)
out = [['名次', '分档'] + h]
for n, r in enumerate(b, 1):
    t = 'T1' if n <= L1 else ('T2' if n <= L2 else 'T3')
    out.append([str(n), t] + r)
with open(r'输出报告\逐将解析_总表.csv', 'w', encoding='utf-8-sig', newline='') as fh:
    csv.writer(fh).writerows(out)
print('总表 %d 行 × %d 列  T1=%d T2=%d T3=%d' % (N, len(out[0]), L1, L2 - L1, N - L2))
print('前5：', [(r[1], r[2], r[3]) for r in out[1:6]])
print('后5：', [(r[0], r[2], r[3]) for r in out[-5:]])
print('分数档位数：%d，最高 %s，最低 %s' % (
    len(set(r[i['发育后强度'] + 2] for r in b)),
    b[0][i['发育后强度']], b[-1][i['发育后强度']]))
