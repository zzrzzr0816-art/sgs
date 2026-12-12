# -*- coding: utf-8 -*-
"""算法包统一参数入口：所有可调权重集中在这里，便于校准与审阅。

分层约定：
    config.py    数值参数（本文件）
    triggers.py  技能触发识别（IR → 事件/收益）
    archetypes.py 武将标签与强度（IR → tags/quality）
    positions.py 座次价值
    ltk_policy.py 状态读取、评分与决策
"""
from __future__ import annotations
import os

# ---- 资源换算 ----
HP_VALUE = 2.0            # 1 点体力 = 2 分
CARD_VALUE = 1.0          # 1 张牌 = 1 分
DRAW_VALUE = 1.8          # 摸 1 张的额外价值

# ---- 减员 ----
ELIMINATION_BONUS = 30.0  # 让对手减员 ≈ 15 点体力
RESCUE_DISCOUNT = 0.6     # 对方有桃时的折扣

# ---- 阈值 ----
END_PLAY_THRESHOLD = float(os.environ.get('SGS_END_THRESHOLD', '0.2'))  # 最高期望低于此值时结束出牌
AI_OVERRIDE_MIN = 0.8     # 覆盖引擎 AI 的最低期望
AI_OVERRIDE_MARGIN = 0.4  # 覆盖引擎 AI 的最低领先幅度

# ---- 威胁权重：标签 × 质量 ----
THREAT_WEIGHTS = {
    'growth': 0.8, 'draw': 0.6, 'damage': 0.5, 'support': 0.5, 'control': 0.4,
    'multi_slash': 0.3, 'defense': 0.2, 'heal': 0.2, 'sell_hp': -0.5,
}
