# -*- coding: utf-8 -*-
import csv, os, sys
os.chdir(r'D:\sgs')
sys.path.insert(0, r'脚本')
from T1三列 import T1A
from T2三列a import T2A
from T2三列b import T2B
from T2三列c import T2C
from T3三列a import T3A
from T3三列b import T3B
from T3三列c import T3C

M = {}
for grp in (T1A, T2A, T2B, T2C, T3A, T3B, T3C):
    for name, seat, mate, counter in grp:
        M[name] = (seat, mate, counter)
print('三列数据 %d 条' % len(M))

p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
head, body = rows[0], [r for r in rows[1:] if r]
if '适配座次' not in head:
    head = head + ['适配座次', '最佳搭档', '克制与怕']
missing = [r[0] for r in body if r[0] not in M]
print('未覆盖 %d：%s' % (len(missing), missing))
out = []
for r in body:
    r = r[:13]
    if r[0] in M:
        r = r + list(M[r[0]])
    else:
        r = r + ['', '', '']
    out.append(r)
with open(p, 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh); w.writerow(head); w.writerows(out)
print('列数 %d，行数 %d' % (len(head), len(out)))
