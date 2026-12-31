# -*- coding: utf-8 -*-
from pathlib import Path

p = Path(r'输出报告\2v2组合评分_说明.md')
s = p.read_text(encoding='utf-8')


def rep(old, new):
    global s
    if old not in s:
        print('MISS:', old[:44])
    s = s.replace(old, new, 1)


rep('| 强度 + 契合 | 35.31 | **56.4%** |\n| 单核带辅 | 35.24 | 56.0% |\n| 纯强度 | 34.75 | — |',
    '| 强度 + 契合 | 35.45 | **56.1%** |\n| 单核带辅 | 35.38 | 55.7% |\n| 纯强度 | 34.90 | — |')

row32 = ('| 32 | 志张角是定向抢牌：按记录牌名抢闪/抢锦囊 + 加伤 + 强攻 | 志张角 18.27→21.43（#4）、'
         '孔融 17.45→15.70 | “获得+记录+牌名” → 顺牌 ×1.5；“记录一个基本牌名”的强攻 → 强命 +1；'
         '“获得其弃置的牌”改摸牌（孔融） |')
row33 = ('| 33 | 极孔融的直伤与三选一被低估 | 极孔融 13.35→19.60（#7），高于孔融 15.70（#42） | '
         '讥谏直伤 1→2（标记牌被弃即打 1）；诤仁去掉误记的“弃牌费用”，补顺牌（花色交换） |')
if row32 in s:
    s = s.replace(row32, row32 + '\n' + row33, 1)
else:
    print('MISS: row32')

p.write_text(s, encoding='utf-8')
print('done')
