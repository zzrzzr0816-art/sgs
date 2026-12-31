# -*- coding: utf-8 -*-
import csv, json, os, collections
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_全表.csv', encoding='utf-8-sig')))
head, body = rows[0], rows[1:]
ir = json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))
need = [x.get('name') for x in ir]
have = [r[0] for r in body]
print('IR353 %d / 表 %d / 唯一 %d' % (len(need), len(body), len(set(have))))
print('漏:', [x for x in need if x not in set(have)])
print('多:', [x for x in set(have) if x not in set(need)])
print('空字段:', [(r[0], head[i]) for r in body for i, v in enumerate(r) if str(v).strip() == ''])
ci = head.index('关键牌占比')
c = collections.Counter(r[ci] for r in body)
print('占比列取值：')
for k, v in c.most_common():
    print('  [%s] x%d' % (k, v))
