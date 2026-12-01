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

# 座次 × 标签适配：先手适合压制，后手/多牌适合发育，2/3 适合连招分工
ROLE_FIT = {
    1: {'damage': 0.15, 'control': 0.10, 'growth': -0.10},
    2: {'support': 0.15, 'draw': 0.10, 'growth': 0.10},
    3: {'damage': 0.15, 'multi_slash': 0.15, 'control': 0.10},
    4: {'draw': 0.15, 'growth': 0.15, 'control': 0.10},
}

TEAM = {1: 0, 2: 1, 3: 1, 4: 0}


def seat_score(seat: int, tags=None, quality=None) -> float:
    tags = tags or {}
    quality = quality or {}
    score = SEAT_BASE.get(seat, 0.4)
    for tag, weight in ROLE_FIT.get(seat, {}).items():
        score += weight * tags.get(tag, 0.0) * quality.get(tag, 0.5)
    return round(score, 2)


def combo_partner(seat: int) -> int | None:
    """2/3 互为连招搭档；1/4 隔着一个敌方回合。"""
    return {2: 3, 3: 2}.get(seat)


def teammate(seat: int) -> int:
    return {1: 4, 4: 1, 2: 3, 3: 2}[seat]
