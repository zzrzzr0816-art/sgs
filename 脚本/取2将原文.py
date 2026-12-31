# -*- coding: utf-8 -*-
import json, os, io, sys
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
hp = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))
want = ['谋小乔', '极马云騄']
buf = []
for x in ir:
    if x.get('general') in want:
        buf.append('%s【%s】\n%s\n' % (x.get('general'), x.get('skill'), x.get('raw')))
for w in want:
    buf.append('血量 %s: %s' % (w, hp.get(w)))
open(r'临时文件\_补2.txt', 'w', encoding='utf-8').write('\n'.join(buf))
print('\n'.join(buf))
