# -*- coding: utf-8 -*-
import json, os
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
fix = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))
hp353 = {g['name']: g.get('hp') for g in json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))}
byg = {}
for r in ir:
    byg.setdefault(r['general'], []).append(r)

B = """刘备 孙权 曹操 大乔 孙尚香 小乔 甄姬 黄月英 华佗 华雄 吕布 袁术
夏侯惇 甘宁 许褚 黄盖 关羽 赵云 马超 黄忠 司马懿 吕蒙 周瑜 郭嘉 陆逊
刘禅 孙策 张昭张纮 蔡文姬 孟获 贾诩 鲁肃 卧龙诸葛 太史慈 庞德 庞统 荀彧 袁绍 颜良文丑
神关羽 神吕蒙 神周瑜 神太史慈 神孙策 神曹操 神赵云
严颜 孙亮 王基 王平 蒯越蒯良 许攸 陆绩 周妃 张绣 诸葛瞻 郝昭 陆抗 陈到
夏侯渊 张角 曹仁 魏延""".split()

for n in B:
    sks = byg.get(n, [])
    if not sks:
        print('\n### %s  【无IR】' % n); continue
    f = fix.get(n)
    hp = f['当前'] if isinstance(f, dict) else hp353.get(n, 4)
    cap = f['上限'] if isinstance(f, dict) else hp
    print('\n### %s %d/%d' % (n, hp, cap))
    for s in sks:
        print('- %s: %s' % (s['skill'], s['raw']))
