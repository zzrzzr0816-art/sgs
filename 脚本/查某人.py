# -*- coding: utf-8 -*-
import csv, os
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
for i, r in enumerate(b, 2):
    if r[2] in ('志孙权', '神吕布', '赵襄', '钟会', '界邓艾', '杜预', '极司马懿', '孙寒华'):
        print('行%d 名次%s %s | %s/%s | %s | 成型%s | 系数%s | 评分%s | 强度%s' % (
            i, r[0], r[1], r[3], r[4], r[5], r[7], r[8], r[16], r[17]))
        print('   机制: %s' % r[6][:120])
print('--- 名次分布 ---')
import collections
tiers = collections.Counter(r[1] for r in b)
print(dict(tiers))
scores = collections.Counter(r[17] for r in b)
print('分数档位数 %d；8.0分以上 %d 人' % (len(scores), sum(1 for r in b if float(r[17]) >= 8.0)))
