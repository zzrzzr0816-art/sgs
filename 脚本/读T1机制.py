# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
head, body = rows[0], rows[1:]
hi = {c: i for i, c in enumerate(head)}
for r in body:
    if r[1] != 'T1':
        continue
    print('### %s | %s血/%s上限 | %s | 成型%s' % (r[2], r[3], r[4], r[5], r[7]))
    print(r[hi['核心机制']])
    print()
