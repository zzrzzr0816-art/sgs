# -*- coding: utf-8 -*-
import csv, os, sys
os.chdir(r'D:\sgs')
sys.path.insert(0, r'脚本')
from T1三列 import T1A
from T2真座次a import T2A
from T2真座次b import T2B
from T3真座次a import T3A2
from T3真座次b import T3B2

M = {}
for grp in (T1A, T2A, T2B, T3A2, T3B2):
    for name, seat, mate, counter in grp:
        M[name] = (seat, mate, counter)
print('数据源 %d 条（T1 52 + 新写 %d）' % (len(M), len(T2A) + len(T2B) + len(T3A2) + len(T3B2)))

p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
head, body = rows[0], [r for r in rows[1:] if r]
iA, iC, iM = head.index('适配座次'), head.index('最佳搭档'), head.index('克制与怕')
miss = [r[0] for r in body if r[0] not in M]
print('未覆盖 %d：%s' % (len(miss), miss))
for r in body:
    if r[0] in M:
        s, m, c = M[r[0]]
        r[iA], r[iC], r[iM] = s, m, c
with open(p, 'w', encoding='utf-8-sig', newline='') as fh:
    csv.writer(fh).writerows([head] + body)
lens = [len(r[iA]) for r in body]
print('适配座次 平均 %.1f 字 最短 %d 最长 %d <5字 %d 人' % (sum(lens)/len(lens), min(lens), max(lens), sum(1 for x in lens if x < 5)))
print('最佳搭档=任意 %d 人' % sum(1 for r in body if r[iC] == '任意'))
