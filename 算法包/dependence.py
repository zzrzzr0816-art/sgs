# -*- coding: utf-8 -*-
"""对手依赖与思路预测：从技能 IR / card_needs 推导“他靠什么运转”。

用途：
    - 拆/顺目标：优先拆掉对手赖以运转的牌（桃/酒/多目标锦囊/关键材料）；
    - 杀/乐：对手越依赖出牌阶段或受伤收益，越值得断阶段、越不该白送伤害；
    - 日志：给出“他在等什么”的可解释判断。

不按武将名写规则：依赖来自 card_needs 的 selector 与技能触发时机。
"""
from __future__ import annotations

from .triggers import effect_utility, listeners, norm_stage

DAMAGE_STAGES = {'DAMAGED', 'AFTER_DAMAGE', 'DAMAGE_RECEIVING', 'AFTER_LOSE_HP'}


def dependency_profile(skills) -> dict:
    names = set()
    categories = set()
    damage_payoff = 0.0
    phase_dependence = 0.0
    multi_target = False
    for skill in skills or ():
        needs = skill.get('card_needs') or {}
        for requirement in needs.get('requirements') or ():
            if not isinstance(requirement, dict):
                continue
            selector = requirement.get('selector') or {}
            names.update(selector.get('names') or ())
            categories.update(selector.get('categories') or ())
        ir = skill.get('executable_ir') or {}
        nodes = listeners(ir)
        if not nodes:
            phase_dependence += 1.0
        for node in nodes:
            stage = norm_stage(node.get('stage') or '')
            if stage in DAMAGE_STAGES:
                value, _ = effect_utility(node.get('effects') or ())
                damage_payoff += value
            if stage in ('PHASE_START_PLAY', 'CARD_USING', 'CARD_USE_END', 'TARGET_CONFIRMED'):
                phase_dependence += 0.5
            target = node.get('target') or (ir.get('target') if isinstance(ir, dict) else None) or {}
            if isinstance(target, dict):
                count = target.get('count') or [0, 0]
                if isinstance(count, list) and len(count) == 2 and int(count[1] or 0) > 1:
                    multi_target = True
    return {
        'names': names,
        'categories': categories,
        'damage_payoff': round(damage_payoff, 2),
        'phase_dependence': round(phase_dependence, 2),
        'multi_target': multi_target,
    }
