# -*- coding: utf-8 -*-
from pathlib import Path

p = Path(r'输出报告\2v2组合评分_说明.md')
s = p.read_text(encoding='utf-8')


def rep(old, new):
    global s
    if old not in s:
        print('MISS:', old[:44])
    s = s.replace(old, new, 1)


rep('Spearman **0.514**，前 20 名重合 7 个', 'Spearman **0.515**，前 20 名重合 8 个')
rep('| 强度 + 契合 | 35.04 | **56.5%** |\n| 单核带辅 | 35.00 | 56.2% |\n| 纯强度 | 34.49 | — |',
    '| 强度 + 契合 | 35.16 | **56.7%** |\n| 单核带辅 | 35.11 | 56.2% |\n| 纯强度 | 34.60 | — |')

row30 = ('| 30 | “视为使用【杀】”没写无次数限制也占每回合 1 杀名额 | 谋刘赪掠影被限到 1 次/回合；'
         '谋张飞、界关羽等“视为杀”不再白拿多刀 | 无“无次数/不计入/额外”时多刀封顶 0.5；'
         '“使用【杀】指定目标后”触发型 gate 0.6；谋刘赪关键牌改为 杀 + 普通锦囊（AOE 走联动） |')
row31 = ('| 31 | “给牌”规则误杀同一技能的“获得其牌”；“非装备牌”被识别成装备 | 志张角 15.57→18.27 | '
         '给牌清零只在技能没有“获得其牌”时生效；“非装备牌”不算装备依赖 |')
if row30 in s:
    s = s.replace(row30, row30 + '\n' + row31, 1)
else:
    print('MISS: row30')

p.write_text(s, encoding='utf-8')
print('done')
