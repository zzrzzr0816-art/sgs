# -*- coding: utf-8 -*-
"""只输出原文，不输出 effects —— 强制只读文本"""
import json, os
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
fix = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))
hp353 = {g['name']: g.get('hp') for g in json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))}

BATCH = ['神吕布', '杜预', '极祝融', '夏侯霸', '神刘备', '谋张飞', '极孙策', '钟会', '界钟会',
         '极赵云', '界夏侯惇', '谋华雄', '星甘宁', '极孙尚香', '志孙权', '神陆逊', '谋吕蒙',
         '极陆逊', '赵襄', '李昭焦伯', '张飞', '界关兴张苞', '界赵云', '徐荣', '谋高顺',
         '孔融', '司马伷', '谋孙权', '极周瑜', '神诸葛亮']

byg = {}
for r in ir:
    byg.setdefault(r['general'], []).append(r)

for n in BATCH:
    sks = byg.get(n, [])
    f = fix.get(n)
    hp = f['当前'] if isinstance(f, dict) else hp353.get(n, 4)
    cap = f['上限'] if isinstance(f, dict) else hp
    print('\n### %s  %d/%d' % (n, hp, cap))
    for s in sks:
        lim = (s.get('limit') or {}).get('type', '').replace('LIMIT.', '')
        print('- [%s](%s) %s' % (s['skill'], lim, s['raw']))
