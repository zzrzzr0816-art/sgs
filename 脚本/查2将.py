# -*- coding: utf-8 -*-
import json, os
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
print('IR修正 条数', len(ir), 'keys', list(ir[0].keys()))
for g in ['小乔', '马云騄']:
    print('---', g)
    for x in ir:
        if g in str(x.get('general', '')):
            print('  [%s] %s :: %s' % (x.get('general'), x.get('skill'), str(x.get('raw'))[:60]))
ir3 = json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))
for x in ir3:
    if x.get('name') in ('谋小乔', '极马云騄'):
        print('===', x.get('name'), x.get('hp'))
        for s in x.get('skills', []):
            print('   %s' % s)
