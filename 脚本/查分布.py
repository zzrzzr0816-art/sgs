# -*- coding: utf-8 -*-
import csv, os, collections
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))[1:]
c = collections.Counter(r[14] for r in rows)
print('发育后强度分布（前15档）：')
for k, v in sorted(c.items(), key=lambda x: -float(x[0]))[:15]:
    print('  %s -> %d 人' % (k, v))
print('并列最大：%d' % max(c.values()))
