# -*- coding: utf-8 -*-
import csv, json, os
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\逐将解析_总表.csv', encoding='utf-8-sig')))
h, b = rows[0], [r for r in rows[1:] if r]
assert len(h) == 24, len(h)
NUM = {'名次', '体力', '上限', '机制评分', '发育后强度', '发育系数', '输出', '生存', '过牌', '控制', '协同'}
data = []
for r in b:
    row = []
    for k, v in zip(h, r):
        if k in NUM:
            try:
                row.append(float(v) if k in ('机制评分', '发育后强度', '发育系数') else int(v))
            except:
                row.append(None)
        else:
            row.append(v)
    data.append(row)
payload = {'sheets': [{
    'name': '逐将解析_全表', 'start_cell': 'A1', 'mode': 'overwrite',
    'header': True, 'allow_overwrite': True,
    'columns': h, 'data': data,
    'dtypes': {k: ('float64' if k in ('机制评分', '发育后强度', '发育系数') else 'int64' if k in NUM else 'object') for k in h},
    'formats': {'机制评分': '0.00', '发育后强度': '0.00', '发育系数': '0.00'},
}]}
json.dump(payload, open(r'临时文件\payload.json', 'w', encoding='utf-8'), ensure_ascii=False)
print('rows', len(data), 'cols', len(h))
print('列名：', ','.join(h))
