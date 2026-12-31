# -*- coding: utf-8 -*-
import json, os
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
fix = json.load(open(r'规则资产\血量修正.json', encoding='utf-8'))
hp353 = {g['name']: g.get('hp') for g in json.load(open(r'输出报告\技能IR_353.json', encoding='utf-8'))}
byg = {}
for r in ir:
    byg.setdefault(r['general'], []).append(r)
B = """何太后 凌操 吴班 星黄忠 甘夫人 祖茂 董允 赵统赵广 马云騄
孙寒华 庞德公 曹婴 李傕 李通 毛玠 诸葛果 鲁芝
关银屏 孙鲁育 星周不疑 李典 潘濬 苏飞 董承 陈琳 陶谦
司马昭 吕凯 吕岱 周鲂 张济 星徐晃 朱灵 李遗 留赞
刘协 刘焉 孙茹 审配 张翼 戏志才 阚泽 麹义""".split()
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
