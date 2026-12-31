# -*- coding: utf-8 -*-
import csv

names = ('SP貂蝉 极郭嘉 界黄盖 司马伷 张让 极诸葛亮 曹昂 界黄月英 张松 留赞 志伏皇后 关平 王戎 骆统 杜预 '
         '界刘禅 界简雍 极司马懿 界郭嘉 张星彩 神曹操 谋貂蝉 志曹节 极曹植 极蔡文姬 谋吕蒙 王元姬 司马师 '
         '界刘表 极张春华 谋刘赪 极马超 谋周瑜 极荀彧 极陆逊 极马云騄').split()
rows = list(csv.DictReader(open(r'输出报告\计分项_武将汇总.csv', encoding='utf-8-sig')))
rows.sort(key=lambda r: -float(r['总分']))
idx = {r['武将']: i for i, r in enumerate(rows, 1)}
for n in names:
    print(f"{idx[n]:4d}  {n:8s} {float(rows[idx[n]-1]['总分']):.2f}")
print('--- top10 ---')
for r in rows[:10]:
    print(r['武将'], round(float(r['总分']), 2))
