# -*- coding: utf-8 -*-
import csv, json, os
os.chdir(r'D:\sgs')
rows = list(csv.reader(open(r'输出报告\选将分档表.csv', encoding='utf-8-sig')))
hdr, body = rows[0], rows[1:]
INT = {'全服排名', '体力', '上限', '核心度', '输出种', '控制种', '辅助种'}
FLT = {'总分'}

def conv(v, h):
    if h in INT: return int(float(v))
    if h in FLT: return round(float(v), 3)
    return v

data = [[conv(v, h) for v, h in zip(r, hdr)] for r in body]
dtypes = {h: ('int64' if h in INT else 'float64' if h in FLT else 'object') for h in hdr}
formats = {h: '0.00' for h in hdr if h in FLT}
payload = {'sheets': [{'name': '选将分档', 'start_cell': 'A1', 'mode': 'overwrite', 'header': True,
                       'columns': hdr, 'data': data, 'dtypes': dtypes, 'formats': formats}]}
json.dump(payload, open(r'临时文件\payload_分档.json', 'w', encoding='utf-8'), ensure_ascii=False)
print('rows', len(data), 'cols', len(hdr))
