# -*- coding: utf-8 -*-
import json, os
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
fix = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))
hp353 = {g['name']: g.get('hp') for g in json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))}
byg = {}
for r in ir:
    byg.setdefault(r['general'], []).append(r)
B = """界于禁 界伊籍 界徐盛 界法正 界刘表 界廖化 界曹彰 界步练师 界王异 界马岱
界朱然 界李儒 界简雍 界郭淮 界孙鲁班 界朱桓 界蔡夫人 界刘禅 界姜维 界孙策
界左慈 界邓艾 界徐晃 界祝融 界关羽 界刘备 界吕布 界周瑜 界孙尚香 界孙权
界小乔 界张辽 界张飞 界曹操 界许褚 界诸葛亮 界貂蝉 界郭嘉 界陆逊 界马超
界黄忠 界黄月英 界黄盖 界典韦 界卧龙诸葛 界庞德 界荀彧 界袁绍 界颜良文丑
界夏侯渊 界张角 界甄姬 界魏延""".split()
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
