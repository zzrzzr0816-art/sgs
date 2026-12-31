# -*- coding: utf-8 -*-
from pathlib import Path

p = Path(r'输出报告\2v2组合评分_说明.md')
s = p.read_text(encoding='utf-8')


def rep(old, new):
    global s
    if old not in s:
        print('MISS:', old[:44])
    s = s.replace(old, new, 1)


rep('Spearman **0.515**，前 20 名重合 7 个', 'Spearman **0.514**，前 20 名重合 7 个')
rep('| 1 | 神孙策 + 极貂蝉 | 49.26 | +1.14 |', '| 1 | 神孙策 + 极貂蝉 | 49.27 | +1.14 |')
rep('| 强度 + 契合 | 35.09 | **56.4%** |\n| 单核带辅 | 35.05 | 55.9% |\n| 纯强度 | 34.54 | — |',
    '| 强度 + 契合 | 35.04 | **56.5%** |\n| 单核带辅 | 35.00 | 56.2% |\n| 纯强度 | 34.49 | — |')

row29 = ('| 29 | 关键牌不能靠人点，要从文本推 | 谋刘赪 把 AOE 识别为关键牌后按到手率折到 14.82（#58）；'
         '星黄忠识别为 杀/装备/酒 | 新增 `need_card()` 推断：AOE/锦囊/杀/闪/桃/酒/装备/判定，'
         '技能明细增加“关键牌”列；AOE 按 0.55 折，其余只展示 |')
row30 = ('| 30 | “视为使用【杀】”没写无次数限制也占每回合 1 杀名额 | 谋刘赪掠影被限到 1 次/回合；'
         '谋张飞、界关羽等“视为杀”不再白拿多刀 | 无“无次数/不计入/额外”时多刀封顶 0.5；'
         '“使用【杀】指定目标后”触发型 gate 0.6；谋刘赪关键牌改为 杀 + 普通锦囊（AOE 走联动） |')
if row29 in s:
    s = s.replace(row29, row29 + '\n' + row30, 1)
else:
    print('MISS: row29')

p.write_text(s, encoding='utf-8')
print('done')
