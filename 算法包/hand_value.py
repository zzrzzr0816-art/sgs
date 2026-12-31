# -*- coding: utf-8 -*-
"""手牌价值：全部从卡牌模型与技能 IR 推导，不按牌名/武将名硬编码。

价值来源：
- 牌本身的属性（回复、伤害、过牌、控制、延时、响应、装备、酒）——来自 CardProfile；
- 当前体力 / 队友体力带来的防守、救援权重；
- 转化技：IR 的 conversion.suit_map，把花色当虚拟牌，再按虚拟牌的属性估值；
- 濒死引擎：IR 里在 DYING 阶段带摸牌的技能，低血时提高回复牌价值。
"""
from __future__ import annotations

from .cards import profile_for
from .triggers import runtime_skills

_SUIT_CONVERSION = {}
_DYING_ENGINE = {}


def conversion_map(general_name: str) -> dict:
    if general_name in _SUIT_CONVERSION:
        return _SUIT_CONVERSION[general_name]
    mapping = {}
    for skill in runtime_skills(general_name):
        conversion = (skill.get('executable_ir') or {}).get('conversion')
        if isinstance(conversion, dict):
            for suit, name in (conversion.get('suit_map') or {}).items():
                mapping.setdefault(str(suit), name)
    _SUIT_CONVERSION[general_name] = mapping
    return mapping


def dying_draw_engine(general_name: str) -> bool:
    """IR 里濒死阶段带摸牌效果 → 低血时回复牌能换牌，价值更高。"""
    if general_name in _DYING_ENGINE:
        return _DYING_ENGINE[general_name]
    found = False
    for skill in runtime_skills(general_name):
        ir = skill.get('executable_ir') or {}
        nodes = list(ir.get('listeners') or ())
        if ir.get('stage'):
            nodes.append(ir)
        for node in nodes:
            if not isinstance(node, dict):
                continue
            stage = str(node.get('stage') or '').upper()
            if 'DYING' not in stage:
                continue
            text = str(node.get('effects') or '').upper()
            if 'DRAW' in text:
                found = True
                break
        if found:
            break
    _DYING_ENGINE[general_name] = found
    return found


def _suit_name(card) -> str:
    suit = card.get('suit')
    return {1: 'spade', 2: 'heart', 3: 'club', 4: 'diamond'}.get(suit, str(suit))


def _profile_value(profile, hp: int, dying_engine: bool, ally_low: bool) -> float:
    if profile is None:
        return 1.5
    value = 1.0
    if profile.recover:
        value += 4.0
        if hp <= 2:
            value += 2.0
        if dying_engine and hp <= 1:
            value += 3.0
        if ally_low:
            value += 1.5
    if profile.damage:
        value += 2.0
    if profile.draw:
        value += 2.0
    if profile.control:
        value += 1.5
    if profile.delayed_phase:
        value += 1.5
    if profile.aoe:
        value += 1.0
    if profile.equip_slot:
        value += 1.0
    if profile.wine:
        value += 0.5
    return value


def card_value(view, card, context: str = 'discard') -> float:
    profile = profile_for(card.get('name'))
    me = view.players.get(view.seat) or {}
    hp = int(me.get('hp') or 0)
    general = me.get('general_name') or ''
    ally_low = any(int((view.players.get(s) or {}).get('hp') or 9) <= 1
                   for s in view.allies if s != view.seat)
    engine = dying_draw_engine(general)
    value = _profile_value(profile, hp, engine, ally_low)

    virtual = conversion_map(general).get(_suit_name(card))
    if virtual:
        virtual_profile = profile_for(virtual)
        # 转化牌按虚拟牌价值的 70% 计入，避免重复计价
        value += 0.7 * _profile_value(virtual_profile, hp, engine, ally_low)
    return round(value, 2)


def order(view, hand, context: str = 'discard'):
    cards = [c for c in (hand or ()) if isinstance(c, dict)]
    return sorted(cards, key=lambda c: (card_value(view, c, context), c.get('number') or 0))


def pick(view, hand, count: int = 1, context: str = 'discard'):
    return order(view, hand, context)[:max(0, int(count))]

def is_defense(card) -> bool:
    profile = profile_for(card.get('name'))
    if profile is None:
        return False
    return bool(profile.response_for or profile.dying_response or profile.recover)


def reserve_count(view) -> int:
    """回合外至少留几张防御牌：低血多留一张。"""
    hp = int((view.players.get(view.seat) or {}).get('hp') or 0)
    return 1 + (1 if hp <= 2 else 0)


def discard_plan(view, hand, count, context='discard'):
    """弃牌计划：先弃非防御牌，防御牌至少保留 reserve_count 张。"""
    cards = [c for c in (hand or ()) if isinstance(c, dict)]
    defense = [c for c in cards if is_defense(c)]
    defense.sort(key=lambda c: card_value(view, c, context), reverse=True)
    protect = {id(c) for c in defense[:reserve_count(view)]}
    candidates = [c for c in cards if id(c) not in protect]
    candidates.sort(key=lambda c: card_value(view, c, context))
    picked = candidates[:count]
    if len(picked) < count:
        rest = [c for c in cards if c not in picked]
        rest.sort(key=lambda c: card_value(view, c, context))
        picked += rest[:count - len(picked)]
    return picked

