# -*- coding: utf-8 -*-
import json, os
os.chdir(r'D:\sgs')
for p in [r'规则资产\generals.json', r'规则资产\补充武将.json']:
    d = json.load(open(p, encoding='utf-8'))
    print('===' + p, type(d).__name__, len(d))
    items = d if isinstance(d, list) else (d.get('generals') or list(d.values()))
    for x in items:
        if not isinstance(x, dict):
            continue
        n = x.get('name') or x.get('general') or ''
        if n in ('谋小乔', '极马云騄'):
            print(json.dumps(x, ensure_ascii=False)[:900])
