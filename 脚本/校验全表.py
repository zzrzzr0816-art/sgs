# -*- coding: utf-8 -*-
import csv, json, os
os.chdir(r'D:\sgs')
pool = json.load(open(r'规则资产\小程序武将池.json', encoding='utf-8'))
if isinstance(pool, dict):
    names = pool.get('generals') or pool.get('list') or pool.get('data') or []
else:
    names = pool
def nm(x):
    if isinstance(x, str): return x
    return x.get('name') or x.get('general') or ''
pn = [nm(x) for x in names if nm(x)]
rows = list(csv.reader(open(r'输出报告\逐将解析_全表.csv', encoding='utf-8-sig')))
body = [r for r in rows[1:] if r]
have = [r[0] for r in body]
print('池子 %d，表内 %d，唯一 %d' % (len(pn), len(body), len(set(have))))
miss = [x for x in pn if x not in set(have)]
extra = [x for x in set(have) if x not in set(pn)]
print('漏 %d：%s' % (len(miss), miss))
print('多 %d：%s' % (len(extra), extra))
print('列数 %d' % len(rows[0]))
print('空字段行：', [(r[0], i) for r in body for i, v in enumerate(r) if str(v).strip() == ''])
