# -*- coding: utf-8 -*-
import csv, json, os, collections
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_全表.csv', encoding='utf-8-sig')))
c = collections.Counter(r[9] for r in rows[1:])
print('关键牌占比 取值分布：')
for k, v in c.most_common():
    print('  [%s] x%d' % (k, v))
print()
pool = json.load(open(r'规则资产\小程序武将池.json', encoding='utf-8'))
lst = pool if isinstance(pool, list) else (pool.get('generals') or pool.get('list') or pool.get('names'))
def nm(x): return x if isinstance(x, str) else (x.get('name') or '')
names = [nm(x) for x in lst]
print('池子 keys:', list(pool.keys()) if isinstance(pool, dict) else 'list', 'len', len(names))
for t in ['谋小乔', '极马云騄', '马云騄', '小乔']:
    print(t, '在池子:', t in names)
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
irl = [x.get('general') for x in ir]
for t in ['谋小乔', '极马云騄', '马云騄']:
    print(t, '在IR:', t in irl)
