# -*- coding: utf-8 -*-
import json, os
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
fix = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))
hp353 = {g['name']: g.get('hp') for g in json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))}
byg = {}
for r in ir:
    byg.setdefault(r['general'], []).append(r)
B = """极大乔 极孔融 极小乔 极张春华 极曹植 极甄姬 极蔡文姬 极貂蝉 极辛宪英 极黄月英
极姜维 极王异 极荀彧 极荀攸 极诸葛亮 极郭嘉 极鲁肃
极何太后 极刘备 极司马懿 极孙权 极曹丕 极曹操 极董卓 极袁绍
极关羽 极典韦 极吕布 极太史慈 极张飞 极许褚 极马超
志曹操 志曹节 志伏皇后 志张角 志徐氏 志朱士行""".split()
for n in B:
    sks = byg.get(n, [])
    if not sks:
        print('\n### %s 【无IR】' % n); continue
    f = fix.get(n)
    hp = f['当前'] if isinstance(f, dict) else hp353.get(n, 4)
    cap = f['上限'] if isinstance(f, dict) else hp
    print('\n### %s %d/%d' % (n, hp, cap))
    for s in sks:
        print('- %s: %s' % (s['skill'], s['raw']))
