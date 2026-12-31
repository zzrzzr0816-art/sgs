# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
head, body = rows[0], rows[1:]
hi = {c: i for i, c in enumerate(head)}
t1 = [r for r in body if r[1] == 'T1']
print('T1 %d 人' % len(t1))
for r in t1:
    print('%s|%s|%s|%s|%s' % (r[0], r[2], r[3], r[5], r[6][:70]))
