# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
i = {c: h.index(c) for c in h}
W = (0.30, 0.20, 0.20, 0.15, 0.15)
for r in b:
    if r[0] == '神周瑜':
        r[i['生存']] = '3'
        r[i['五维依据']] = '弃2张全场失1血+限定3点火伤，输出满；4血有基础生存但无防御技；除琴音外没有过牌手段；限定技业炎要弃4花色+失3血，成本过高'
        s = (5*W[0] + 3*W[1] + 1*W[2] + 4*W[3] + 2*W[4]) * 2
        r[i['机制评分']] = '%.2f' % s
        print('神周瑜 修正后 %.2f（生存 2->3）' % s)
        break
with open(p, 'w', encoding='utf-8-sig', newline='') as fh:
    csv.writer(fh).writerows([h] + b)
