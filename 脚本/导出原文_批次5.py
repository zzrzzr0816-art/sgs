# -*- coding: utf-8 -*-
import json, os
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
fix = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))
hp353 = {g['name']: g.get('hp') for g in json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))}
byg = {}
for r in ir:
    byg.setdefault(r['general'], []).append(r)
B = """凌统 吴国太 张春华 徐庶 徐盛 曹植 陈宫 马谡 高顺
公孙瓒 刘表 曹彰 步练师 荀攸 韩当 关平 刘封 曹冲 李儒 简雍 虞翻
孙鲁班 张松 朱桓 沮授 蔡夫人 顾雍 全琮 公孙渊 刘谌 夏侯氏 曹休 曹叡 郭图逢纪 钟繇
关索 刘琦 张星彩 李丰 王元姬 诸葛恪 邓芝 霍峻 鲍三娘
司马师 孙乾 张恭 星魏延 曹纯 杨阜 步骘
严畯 刘繇 曹昂 杨修 沙摩柯 糜竺 郭女王 阮慧""".split()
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
