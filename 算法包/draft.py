# -*- coding: utf-8 -*-
"""选将/座次角色：让算法在选将前就知道“我这个位置该拿什么”。

座次角色（2v2 对局经验，可校准）：
    1 号  压制位：先手打输出/爆发，一刀流优先
    2 号  反制/抗压位：盾、卖血、控制，能扛住第一轮集火
    3 号  补刀位：接 2 号的铺垫，伤害/多刀/控制
    4 号  抗压/发育位：后手多一张起手，防御、过牌、发育、辅助

依赖 archetypes 的 tags/quality；只做排序建议，不改变合法性。
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from .archetypes import classify
from .triggers import runtime_skills

SEAT_ROLE = {1: 'pressure', 2: 'counter', 3: 'followup', 4: 'anchor'}

SEAT_WEIGHTS = {
    1: {'damage': 1.0, 'multi_slash': 0.8, 'control': 0.6, 'growth': -0.3, 'defense': 0.1},
    2: {'defense': 1.0, 'sell_hp': 0.8, 'control': 0.8, 'support': 0.5, 'damage': 0.2},
    3: {'damage': 0.9, 'multi_slash': 0.8, 'control': 0.7, 'growth': 0.4, 'support': 0.3},
    4: {'defense': 0.8, 'sell_hp': 0.6, 'draw': 0.7, 'growth': 0.8, 'support': 0.6},
}


def general_score(seat: int, tags=None, quality=None) -> float:
    tags = tags or {}
    quality = quality or {}
    weights = SEAT_WEIGHTS.get(seat, {})
    role = sum(weight * tags.get(tag, 0.0) * quality.get(tag, 0.5)
               for tag, weight in weights.items())
    power = 0.3 * sum(tags.get(tag, 0.0) * quality.get(tag, 0.5) for tag in tags)
    return round(role + power, 2)


def evaluate(seat: int, general_name: str) -> dict:
    profile = classify(runtime_skills(general_name))
    return {'general': general_name, 'seat': seat, 'role': SEAT_ROLE.get(seat),
            'tags': profile['tags'], 'quality': profile['quality'],
            'score': general_score(seat, profile['tags'], profile['quality'])}


def rank(seat: int, candidates) -> list:
    rows = [evaluate(seat, name) for name in candidates]
    return sorted(rows, key=lambda row: row['score'], reverse=True)


def pick(seat: int, candidates):
    rows = rank(seat, candidates)
    return rows[0] if rows else None


@dataclass
class Frame:
    id: str
    name: str
    rerolled: bool = False


def _complement(partner_tags, tags) -> float:
    if partner_tags.get('damage') and (tags.get('support') or tags.get('defense')):
        return 0.30
    if partner_tags.get('defense') and tags.get('damage'):
        return 0.30
    if partner_tags.get('draw') and tags.get('damage'):
        return 0.20
    return 0.0


def _frame_score(seat, frame, partner_tags=None):
    profile = classify(runtime_skills(frame.name))
    score = general_score(seat, profile['tags'], profile['quality'])
    if partner_tags:
        score += _complement(partner_tags, profile['tags'])
    return score, profile


def draft_team(frames, seats, pool, rng: random.Random, threshold: float = 0.55,
               used=None):
    """给一队选将：每个框一次换将机会，换掉的将不能再选。

    frames: 10 个 Frame（候选框）
    seats: 该队两个座位，例如 [1, 4]
    pool: [(id, name)] 可换将池
    used: 已被选走/换掉的 id 集合（跨队共享，避免重复）
    """
    used = used if used is not None else set()
    picks = {}
    remaining = list(frames)
    partner_tags = None
    for seat in seats:
        best = max(remaining, key=lambda frame: _frame_score(seat, frame, partner_tags)[0])
        score, profile = _frame_score(seat, best, partner_tags)
        if score < threshold and not best.rerolled:
            candidates = [item for item in pool if item[0] not in used
                          and all(item[0] != frame.id for frame in remaining)]
            if candidates:
                new_id, new_name = rng.choice(candidates)
                used.add(best.id)
                best.id, best.name, best.rerolled = new_id, new_name, True
                score, profile = _frame_score(seat, best, partner_tags)
        picks[seat] = (best.id, best.name)
        used.add(best.id)
        partner_tags = profile['tags']
        remaining.remove(best)
    return picks
