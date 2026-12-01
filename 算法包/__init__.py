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

try:
    from .ltk_policy import Policy as LtkPolicy
except Exception:  # 依赖缺失时不影响主包导入
    LtkPolicy = None

__all__ = ['NAME', 'Agent', 'build', 'LtkPolicy', 'suggest']

_default_ltk = None


def suggest(client, seat):
    """ltk（新月杀）接口：与 client.call('suggest_action', seat) 同 schema。"""
    global _default_ltk
    if LtkPolicy is None:
        return {'ok': False, 'error': 'ltk_policy_unavailable'}
    if _default_ltk is None:
        _default_ltk = LtkPolicy()
    return _default_ltk.suggest(client, seat)
