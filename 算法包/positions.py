# -*- coding: utf-8 -*-
"""座次价值：2v2 的 1/4 与 2/3 不是对称的。

已知事实（手册 / 用户确认）：
    - 行动顺序 1→2→3→4；队伍 1/4 与 2/3；
    - 2、3 号位连续行动，天然适合“先铺垫后补刀”；
    - 4 号位起手 5 张，1 号位首回合只摸 1 张；
    - 1 号位先手，但行动完要连续承受 2、3 的回合才轮到队友 4。

这里给出的是可调先验，不是胜率结论；权重集中在本文件，方便用实机数据校准。
"""
from __future__ import annotations

SEAT_BASE = {1: 0.35, 2: 0.45, 3: 0.45, 4: 0.55}

# 座次 × 标签适配（对局经验，可校准）：
#   1 号：压制位，爆发/一刀流最值钱；发育吃不到先手红利
#   2 号：反制/卖血限制位，盾、卖血、控制更稳
#   3 号：补刀位，接 2 号的铺垫
#   4 号：后手多一张起手，过牌/发育/控制
ROLE_FIT = {
    1: {'damage': 0.25, 'multi_slash': 0.15, 'control': 0.10,
        'growth': -0.15, 'draw': -0.05},
    2: {'defense': 0.20, 'sell_hp': 0.20, 'control': 0.15, 'support': 0.10,
        'damage': -0.05},
    3: {'damage': 0.15, 'multi_slash': 0.15, 'control': 0.10, 'growth': 0.10},
    4: {'draw': 0.15, 'growth': 0.20, 'control': 0.10, 'support': 0.10,
        'defense': 0.15, 'sell_hp': 0.10},
}

TEAM = {1: 0, 2: 1, 3: 1, 4: 0}


def seat_score(seat: int, tags=None, quality=None) -> float:
    tags = tags or {}
    quality = quality or {}
    score = SEAT_BASE.get(seat, 0.4)
    for tag, weight in ROLE_FIT.get(seat, {}).items():
        score += weight * tags.get(tag, 0.0) * quality.get(tag, 0.5)
    damage_q = quality.get('damage', 0.0)
    if seat == 1 and tags.get('damage') and damage_q >= 0.7:
        score += 0.15                     # 一号位一刀流：先手直接减员
    elif seat == 3 and tags.get('multi_slash') and damage_q >= 0.7:
        score += 0.05                     # 三号位补刀
    if seat == 2:
        if tags.get('defense') and quality.get('defense', 0) >= 0.65:
            score += 0.10                 # 二号位反制盾
        if tags.get('sell_hp') and quality.get('sell_hp', 0) >= 0.6:
            score += 0.05                 # 二号位卖血限制
    if seat == 4 and tags.get('growth') and quality.get('growth', 0) >= 0.65:
        score += 0.05
    return round(score, 2)


def combo_partner(seat: int) -> int | None:
    """2/3 互为连招搭档；1/4 隔着一个敌方回合。"""
    return {2: 3, 3: 2}.get(seat)


def teammate(seat: int) -> int:
    return {1: 4, 4: 1, 2: 3, 3: 2}[seat]
