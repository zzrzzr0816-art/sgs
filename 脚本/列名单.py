# -*- coding: utf-8 -*-
import json, os
os.chdir(r'D:\sgs')
ir = json.load(open(r'规则资产\技能IR_修正.json', encoding='utf-8'))
byg = {}
for r in ir:
    byg.setdefault(r['general'], []).append(r)

DONE = set("""神吕布 杜预 极祝融 夏侯霸 神刘备 谋张飞 极孙策 钟会 界钟会 极赵云
界夏侯惇 谋华雄 星甘宁 极孙尚香 志孙权 神陆逊 谋吕蒙 极陆逊 赵襄 李昭焦伯
张飞 界关兴张苞 界赵云 徐荣 谋高顺 孔融 司马伷 谋孙权 极周瑜 神诸葛亮""".split())

# 按包分组
import collections
pk = collections.defaultdict(list)
for n, sks in byg.items():
    if n in DONE:
        continue
    pk[sks[0].get('pack', '?')].append(n)

print('待解析 %d' % sum(len(v) for v in pk.values()))
order = ['标', '界', '神话', '一将', 'SP', '限定', '谋', '极', '志', '星', '其他']
for p in sorted(pk.keys()):
    print('\n[%s] %d' % (p, len(pk[p])))
    print(' '.join(sorted(pk[p])))
