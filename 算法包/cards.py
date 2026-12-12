# -*- coding: utf-8 -*-
"""卡牌属性视图：把卡牌建模的 rule 转成决策需要的字段，避免按牌名写分支。

数据源：世界模型.card_models.rule_for(name)（黄金牌库规则）。
缺失规则返回 None，由调用方走通用兜底。
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class CardProfile:
    name: str
    category: str = ''
    damage: int = 0
    damage_gated: bool = False          # 以“对方响应失败”为条件
    draw: int = 0
    recover: int = 0
    control: bool = False               # 拆/顺类：选牌+移牌
    delayed_phase: str | None = None    # 延时锦囊跳过的阶段
    delayed_escape_suit: str | None = None
    aoe: bool = False                   # 群体目标
    self_only: bool = False
    other: bool = False
    response_names: tuple = ()
    response_for: str | None = None     # 本牌作为响应牌时的用途（闪/无懈/桃）
    dying_response: bool = False        # 濒死时可用的响应牌
    alternating: bool = False           # 决斗类：双方轮流响应
    equip_slot: str | None = None
    attack_range: int | None = None
    wine: bool = False
    recast_draw: int = 0
    reveal_hand: bool = False
    toggle_chain: bool = False
    select_all: bool = False            # 五谷：所有存活角色选牌
    skip_self: bool = False


def _count(value, default=1) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    return default


def _from_rule(rule: dict) -> CardProfile:
    effects = rule.get('effects') or []
    target = rule.get('target') or {}
    delayed = rule.get('delayed') or {}
    response = rule.get('response') or {}
    activation = rule.get('activation') or []
    response_for = None
    dying_response = False
    for act in activation:
        if not isinstance(act, dict):
            continue
        event = str(act.get('event') or '')
        if event == 'RESPONSE_WINDOW_OPEN':
            requested = str(act.get('requested') or '')
            if requested:
                response_for = requested
        elif event == 'DYING_RESPONSE':
            dying_response = True
    damage = 0
    gated = False
    draw = 0
    recover = 0
    control = False
    wine = False
    recast = 0
    reveal = False
    toggle = False
    select_all = False
    equip_slot = None
    for effect in effects:
        if not isinstance(effect, dict):
            continue
        op = str(effect.get('op') or '')
        if op == 'DAMAGE':
            damage += _count(effect.get('amount'))
            if effect.get('if') == 'RESPONSE_FAILED':
                gated = True
        elif op == 'DRAW':
            draw += _count(effect.get('count'))
        elif op == 'RECAST_DRAW':
            recast += _count(effect.get('count'))
        elif op == 'RECOVER':
            recover += _count(effect.get('amount'))
        elif op in ('SELECT_CARD',) or (op == 'CARD_MOVE' and effect.get('to') not in
                                        (None, 'TARGET_JUDGE')):
            if effect.get('to') != 'TARGET_JUDGE':
                control = True
        elif op == 'EQUIP':
            equip_slot = effect.get('slot')
        elif op == 'WINE_NEXT_SLASH_BONUS':
            wine = True
        elif op == 'REVEAL_HAND_CARD':
            reveal = True
        elif op == 'TOGGLE_CHAIN':
            toggle = True
        elif op == 'SELECT_AND_OBTAIN':
            select_all = True
    phase = None
    suit = None
    success = delayed.get('success') or {}
    if success.get('op') == 'SKIP_PHASE':
        phase = success.get('phase')
    condition = delayed.get('condition') or {}
    if condition.get('suit_not'):
        suit = condition.get('suit_not')
    population = str(target.get('population') or '')
    return CardProfile(
        name=str(rule.get('name') or ''),
        category=str(rule.get('category') or ''),
        damage=damage,
        damage_gated=gated,
        draw=draw,
        recover=recover,
        control=control,
        delayed_phase=phase,
        delayed_escape_suit=suit,
        aoe=population in ('ALL_LIVING', 'OTHER_LIVING'),
        self_only=bool(target.get('self_only')),
        other=bool(target.get('other')),
        response_names=tuple(response.get('card_names') or ()),
        response_for=response_for,
        dying_response=dying_response,
        alternating=bool(response.get('alternating')),
        equip_slot=equip_slot,
        attack_range=rule.get('attack_range'),
        wine=wine,
        recast_draw=recast,
        reveal_hand=reveal,
        toggle_chain=toggle,
        select_all=select_all,
    )


@lru_cache(maxsize=256)
def profile_for(name: str) -> CardProfile | None:
    if not name:
        return None
    try:
        from 世界模型.card_models import rule_for
        return _from_rule(rule_for(name))
    except Exception:
        return None
