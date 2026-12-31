# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
p = r'输出报告\逐将解析_全表.csv'
rows = list(csv.reader(open(p, encoding='utf-8-sig')))
head, body = rows[0], [r for r in rows[1:] if r]
ci = head.index('关键牌占比')
ji = head.index('关键牌')
for r in body:
    if r[ci] in ('约30%', '红黑各约半', '南蛮=牌堆自带'):
        print('%s | 关键牌=%s | 占比=%s' % (r[0], r[ji], r[ci]))
