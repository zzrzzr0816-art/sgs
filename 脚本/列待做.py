# -*- coding: utf-8 -*-
import csv, os, sys
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_全表.csv', encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
iN, iH, iU, iM = h.index('武将'), h.index('体力'), h.index('上限'), h.index('核心机制')
todo = [r for r in b if not r[h.index('输出')]]
a, z = int(sys.argv[1]), int(sys.argv[2])
print('待做 %d 人，本批 %d' % (len(todo), min(z, len(todo)) - a))
for r in todo[a:z]:
    print('%s|%s/%s|%s' % (r[iN], r[iH], r[iU], r[iM][:90]))
