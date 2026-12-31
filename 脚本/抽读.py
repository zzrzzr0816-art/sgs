# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
head, body = rows[0], rows[1:]
print(head)
print()
for idx in [0, 3, 10, 40, 100, 200, 300, 352]:
    r = body[idx]
    print('===== %s (%s %s)' % (r[2], r[0], r[1]))
    for i, c in enumerate(head):
        print('  %s: %s' % (c, r[i]))
    print()
