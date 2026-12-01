# -*- coding: utf-8 -*-
"""可替换算法包。

用法一（模拟器/插件）：
    from 算法包 import build
    policy = build()                 # 或 build(budget_ms=8000, record=False)
    action, report = policy.choose(world, player, actions)

用法二（只持有观察快照的实机适配层）：
    action, report = policy.decide(observation, actions)

约束：返回动作一定来自传入的 actions；不改 world；不联网。
"""
from .agent import NAME, Agent, build

__all__ = ['NAME', 'Agent', 'build']
