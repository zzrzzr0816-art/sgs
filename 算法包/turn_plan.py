# -*- coding: utf-8 -*-
"""目标反推：先算这一回合最多能打出多少伤害、拆掉多少张牌，再按目标出牌。

不预测未来回合，只做“本回合产出上限 → 目标 → 动作优先级”：
1. 枚举手里伤害牌与主动技的伤害潜力（按对方响应概率折算）；
2. 能斩杀就定“斩杀目标”，否则定“最高产出目标”；
3. 每个动作按对目标的伤害进度、拆牌进度给分。
"""
from __future__ import annotations

from dataclasses import dataclass

from .cards import profile_for


@dataclass
class Goal:
    target: int | None = None
    needed: float = 0.0       # 还需要多少伤害
    potential: float = 0.0    # 本回合可打出的期望伤害
    strip: float = 0.0        # 可拆掉的敌方牌数
    kill: bool = False        # 本回合能否斩杀


def _hit_prob(view, profile, target):
    hand_count = int((view.players.get(target) or {}).get('hand_count') or 0)
    names = set(profile.response_names or ())
    if not names:
        return 0.85
    return max(0.15, 1 - view.has_prob(names, hand_count, scale=1.15))


def attack_potential(view, target):
    total = 0.0
    has_slash = False
    has_wine = False
    for card in view.me.get('hand') or ():
        profile = profile_for(card.get('name'))
        if not profile or not profile.damage:
            continue
        total += profile.damage * _hit_prob(view, profile, target)
        has_slash = True
        has_wine = has_wine or profile.wine
    if has_wine and has_slash:
        total += 1.0
    # 主动技里能补伤害的结构：比大小伤害、给杀
    general = (view.me or {}).get('general_name') or ''
    if general:
        from .triggers import runtime_skills
        for skill in runtime_skills(general):
            ir = skill.get('executable_ir') or {}
            escalating = ir.get('escalating_discard')
            if isinstance(escalating, dict):
                total += float(escalating.get('damage') or 1) * 0.55
            if isinstance(ir.get('hand_offer'), dict):
                total += 1.0 * 0.5
    return total


def strip_potential(view, target):
    count = 0.0
    for card in view.me.get('hand') or ():
        profile = profile_for(card.get('name'))
        if profile and profile.control:
            count += 1.0
        elif profile and profile.damage:
            count += 0.4          # 杀会逼出闪
    general = (view.me or {}).get('general_name') or ''
    if general:
        from .triggers import runtime_skills
        for skill in runtime_skills(general):
            ir = skill.get('executable_ir') or {}
            if isinstance(ir.get('escalating_discard'), dict):
                count += 1.0
    return count


def choose_goal(view) -> Goal:
    best = Goal()
    for target in view.enemies:
        potential = attack_potential(view, target)
        strip = strip_potential(view, target)
        hp = int((view.players.get(target) or {}).get('hp') or 0)
        kill = potential >= hp
        score = potential + 0.5 * strip + (100 if kill else 0) + 0.3 * view.seat_value(target)
        current = best.potential + 0.5 * best.strip + (100 if best.kill else 0)
        if best.target is None or score > current:
            best = Goal(target=target, needed=min(potential, hp) if not kill else hp,
                        potential=potential, strip=strip, kill=kill)
    return best


def action_bonus(view, name, profile, targets, goal: Goal) -> float:
    if goal.target is None or profile is None:
        return 0.0
    target = targets[0] if targets else None
    if target != goal.target:
        return 0.0
    bonus = 0.0
    if profile.damage:
        hp = int((view.players.get(target) or {}).get('hp') or 0)
        hit = _hit_prob(view, profile, target)
        dealt = profile.damage * hit
        bonus += 1.2 * min(dealt, goal.needed)
        if goal.kill and dealt >= hp:
            bonus += 1.5          # 完成斩杀目标
    if profile.control:
        equipment = (view.players.get(target) or {}).get('equipment') or ()
        bonus += 1.0 if equipment else 0.4
    if profile.wine:
        if goal.needed >= 2 and not goal.kill:
            bonus += 1.0
    return bonus
