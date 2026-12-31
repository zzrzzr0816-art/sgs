# -*- coding: utf-8 -*-
"""Observation v2：把技能、手牌构成、装备、判定区显式编码成固定维特征。

世界模型是基础规则；武将技能是环境变量。这个模块把两者一起喂给价值/策略网络，
避免“技能不同的局面被编码成同一个向量”。
"""
from __future__ import annotations

PHASES = ('PLAY', 'DISCARD_SELECTION', 'PROMPT_PANEL', 'MULLIGAN',
          'SELECT_GENERAL', 'UNKNOWN', 'OTHER')
SEATS = ('P1', 'P2', 'P3', 'P4')
KEY_CARDS = ('闪', '桃', '杀', '酒', '无懈可击', '无中生有', '过河拆桥',
             '顺手牵羊', '乐不思蜀', '兵粮寸断', '闪电', '决斗')
SUITS = ('spade', 'heart', 'club', 'diamond')


def bucket(text, size):
    total = 0
    for ch in str(text or ''):
        total = (total * 131 + ord(ch)) % size
    return total


def _phase_of(value):
    value = str(value or '')
    if value in PHASES:
        return value
    if not value:
        return 'UNKNOWN'
    return 'OTHER'


def _card_name(card):
    if isinstance(card, dict):
        return card.get('name') or (card.get('card') or {}).get('name')
    return None


def _card_suit(card):
    if isinstance(card, dict):
        value = card.get('suit') or (card.get('card') or {}).get('suit')
        if value in SUITS:
            return value
        card = card.get('card') or {}
        return card.get('suit')
    return None


def state_vector(observation, actor_team=0, action_count=0, pending=False):
    """返回固定长度向量；观察来自 world.observe(actor)。"""
    players = observation.get('players') or {}
    turn = observation.get('turn') or {}
    phase = observation.get('phase') or {}
    viewer = observation.get('viewer')
    values = [
        min(10.0, float(turn.get('number') or 0)) / 10.0,
        min(160.0, float(observation.get('draw_pile_count') or 0)) / 160.0,
        min(160.0, float(len(observation.get('discard_pile') or []))) / 160.0,
        float(actor_team),
        min(20, int(action_count or 0)) / 20.0,
        1.0 if pending else 0.0,
    ]
    phase_name = _phase_of(phase.get('phase'))
    values += [1.0 if phase_name == item else 0.0 for item in PHASES]

    skill_buckets = [0.0] * 64
    for pid in SEATS:
        player = players.get(pid) or {}
        hp = min(4.0, float(player.get('hp') or 0)) / 4.0
        hand = min(10.0, float(player.get('hand_count') or 0)) / 10.0
        equipment = player.get('equipment') or []
        judge = player.get('judge') or []
        values += [
            hp, hand,
            1.0 if player.get('alive') else 0.0,
            1.0 if player.get('chained') else 0.0,
            1.0 if player.get('face_up', True) else 0.0,
            min(4, len(equipment)) / 4.0,
            min(2, len(judge)) / 2.0,
            min(3.0, float(player.get('wine_bonus') or 0)) / 3.0,
        ]
        skills = player.get('skills') or []
        values += [min(6, len(skills)) / 6.0,
                   min(6, len(player.get('disabled_skills') or [])) / 6.0]
        for skill in skills:
            sid = str(skill.get('skill_id') or skill.get('name') or '')
            skill_buckets[bucket(sid, 64)] += 1.0
            skill_buckets[bucket(sid + ':active', 64)] += 1.0 if skill.get('activation_type') == 'ACTIVE' else 0.0
        for sid, states in (player.get('skill_states') or {}).items():
            for key, value in (states or {}).items():
                if isinstance(value, (int, float, bool)):
                    skill_buckets[bucket(f'{sid}:{key}', 64)] += min(3.0, abs(float(value))) / 3.0

    # 自己与队友的可见手牌：关键牌、花色构成
    hand_cards = []
    for pid in SEATS:
        if players.get(pid, {}).get('team') == players.get(viewer, {}).get('team'):
            hand_cards += players.get(pid, {}).get('hand') or []
    key_counts = {name: 0 for name in KEY_CARDS}
    suit_counts = {suit: 0 for suit in SUITS}
    for card in hand_cards:
        name = _card_name(card)
        if name in key_counts:
            key_counts[name] += 1
        suit = _card_suit(card)
        if suit in suit_counts:
            suit_counts[suit] += 1
    values += [min(4, key_counts[name]) / 4.0 for name in KEY_CARDS]
    values += [min(10, suit_counts[suit]) / 10.0 for suit in SUITS]
    values += [min(10, len(hand_cards)) / 10.0]
    values += [min(3.0, value) for value in skill_buckets]
    return values


FEATURE_DIM = len(state_vector({}, 0, 0))
