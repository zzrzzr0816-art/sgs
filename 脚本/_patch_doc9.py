# -*- coding: utf-8 -*-
import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / '输出报告'
doc = R / '2v2组合评分_说明.md'

rows = list(csv.DictReader(open(R / '计分项_武将汇总.csv', encoding='utf-8-sig')))
rows.sort(key=lambda r: -float(r['总分']))
idx = {r['武将']: i for i, r in enumerate(rows, 1)}
score = {r['武将']: float(r['总分']) for r in rows}

NOTES = {
    '谋诸葛亮': '观星/看破价值仍偏低',
    '志孙权': '发育完全已打折（先手版本）',
    '神吕布': '无双/神愤/奋武技已折',
    '极祝融': '象威二选一、炎锋奋武技已折',
    '神赵云': '濒死循环 + 龙魂转化',
    '张昌蒲': '抵诽自弃牌已修正',
    '谋徐晃': '兵粮条件误判已修正',
    '关索': '濒死授予技能打折',
    '徐荣': '优于庞德公',
    '孔融': '礼让“跳过摸牌”误判已修正',
    '界朱桓': '跳过阶段误判已修正',
    '曹婴': '临时技能打折',
    '界夏侯渊': '神速偏低（代价记满）',
    '极赵云': '无直接伤害手段',
    '庞德公': '多选一/阶段修正后回落',
    '刘备': '仁德只记回血+给牌，偏低',
    '极太史慈': '依赖杀，转化已修正',
    '谋黄月英': '锦囊依赖，已打折',
    '极刘备': '无进攻手段',
    '界钟会': '排异是觉醒授予，已打折',
    '神诸葛亮': '祭风/天罚条件已修正',
    '李傕': '血量 4 / 上限 6',
    '步骘': '弘德触发条件已修正',
    '曹纯': '缮甲自弃牌已修正',
}
order = ['神赵云', '张昌蒲', '谋徐晃', '关索', '谋诸葛亮', '徐荣', '孔融', '界朱桓',
         '曹婴', '志孙权', '神吕布', '界夏侯渊', '极赵云', '庞德公', '刘备', '极太史慈',
         '谋黄月英', '极刘备', '界钟会', '神诸葛亮', '李傕', '步骘', '曹纯', '极祝融']
table = ['| 武将 | 排名 | 分 | 备注 |', '|---|---:|---:|---|']
for name in order:
    table.append(f'| {name} | {idx[name]} | {score[name]:.2f} | {NOTES[name]} |')
new_table = '\n'.join(table)

s = doc.read_text(encoding='utf-8')
s = re.sub(r'\| 武将 \| 排名 \| 分 \| 备注 \|\n\|[-:|\s]+\|\n(?:\|.*\n)+', new_table + '\n', s, count=1)
doc.write_text(s, encoding='utf-8')
print('key table rebuilt')
