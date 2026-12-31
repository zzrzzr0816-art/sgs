# -*- coding: utf-8 -*-
import json, os
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
fix = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))
hp353 = {g['name']: g.get('hp') for g in json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))}
byg = {}
for r in ir:
    byg.setdefault(r['general'], []).append(r)
B = """SP关羽 SP太史慈 SP姜维 SP孙尚香 SP庞德 SP徐庶 SP曹仁 SP蔡文姬 SP貂蝉 SP赵云 SP马超 SP黄月英
刘巴 卞夫人 吴景 周处 孙翊 崔琰 张昌蒲 王粲 糜夫人 羊祜 蒋钦 蔡贞姬 袁涣 陈武董袭 陈震 骆统 高览
孙登 张让 徐氏 李严 秦宓 蔡邕 薛综 郭皇后 黄皓
刘伶 向秀 山涛 嵇康 王戎 阮籍
谋刘赪 谋吕布 谋周瑜 谋夏侯惇 谋夏侯氏 谋夏侯渊 谋孙尚香 谋孟获 谋张辽 谋徐晃 谋甄姬 谋祝融 谋诸葛亮 谋貂蝉 谋赵云 谋郭嘉 谋韩当 谋马超 谋黄忠 谋黄月英 谋黄盖""".split()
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
