# -*- coding: utf-8 -*-
import csv, os, sys
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
a, c = int(sys.argv[1]), int(sys.argv[2])
g = b[a:c]
for r in g:
    mech = r[h.index('核心机制')]
    print('%s|%s/%s|%s|%s|成%s' % (r[2], r[3], r[4], r[5], mech[:110], r[7]))
print('---共%d---' % len(g))
