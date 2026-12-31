# -*- coding: utf-8 -*-
import csv, json, os, collections
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_全表.csv', encoding='utf-8-sig')))
head, body = rows[0], rows[1:]
print('表头:', head)
i = head.index('关键牌占比')
c = collections.Counter(r[i] for r in body)
print('关键牌占比取值：')
for k, v in c.most_common():
    print('  [%s] x%d' % (k, v))

pool = json.load(open(r'规则资产\小程序武将池.json', encoding='utf-8'))['generals']
def nm(x): return x if isinstance(x, str) else (x.get('name') or '')
pn = [nm(x) for x in pool]
ir = json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))
irn = [x.get('name') for x in ir]
print()
print('池子 %d, IR353 %d' % (len(pn), len(irn)))
print('IR 有池子无:', [x for x in irn if x not in set(pn)])
print('池子有 IR 无:', [x for x in pn if x not in set(irn)])
