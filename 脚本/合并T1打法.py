# -*- coding: utf-8 -*-
import csv, os, sys
os.chdir(r'D:\sgs')
sys.path.insert(0, r'脚本')
from T1打法 import T1P
M = {n: p for n, p in T1P}
p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
head, body = rows[0], [r for r in rows[1:] if r]
iP = head.index('公式化打法')
miss = [r[0] for r in body if r[0] in set(M) and False]
n = 0
for r in body:
    if r[0] in M:
        r[iP] = M[r[0]]
        n += 1
with open(p, 'w', encoding='utf-8-sig', newline='') as fh:
    csv.writer(fh).writerows([head] + body)
lens = [len(r[iP]) for r in body]
print('写入 %d 条' % n)
print('公式化打法 平均 %.1f 字 最短 %d 最长 %d <25字 %d 人' % (sum(lens)/len(lens), min(lens), max(lens), sum(1 for x in lens if x < 25)))
