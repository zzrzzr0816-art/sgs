"""W15 动作先验（规范 10.4、10.5）。

先验只影响 PUCT 的搜索顺序，**不删除任何合法动作**：根节点登记全部动作，
非根节点由渐进扩展逐步放开。先验来自 HTN 的动作特征（攻击、控制、摸牌、
救援、装备），不存在“合理权重”之类的自由参数——下面每个常量都对应
`htn.scoring` 已定义的牌类集合。

先验不读取敌方手牌：牌名只从本方已知牌（自己手牌、队友手牌、装备区、判定区、
弃牌堆、公开已知牌）取得，未知牌的动作只保留动作类型的基础分。
"""
from __future__ import annotations

from typing import Iterable

from ..adapter.action_adapter import ActionSemantic
from ..adapter.observation_adapter import team_name as _team_name
from ..htn.scoring import (
    ATTACK_CARDS,
    CONTROL_CARDS,
    DRAW_CARDS,
    EQUIPMENT_CATEGORIES,
    SELF_SAVE_CARDS,
    UNIVERSAL_SAVE_CARDS,
    card_category,
    card_name,
)

KIND_SCORES = {
    'USE_CARD': 1.0,
    'USE_WEAPON_CARD': 1.0,
    'USE_SKILL_CARD': 1.2,
    'ACTIVATE_SKILL': 1.5,
    'RESPOND': 1.0,
    'RESCUE': 1.4,
    'CHOOSE': 0.6,
    'SELECT_CARD': 0.6,
    'REVEAL_CARD': 0.5,
    'PAY_COST': 0.4,
    'CONTINUE': 0.5,
    'DISCARD': 0.4,
    'PASS': 0.25,
    'END_PLAY_PHASE': 0.2,
}
UNKNOWN_KIND_SCORE = 0.5
CARD_KINDS = frozenset({'USE_CARD', 'USE_WEAPON_CARD', 'USE_SKILL_CARD',
                        'RESPOND', 'RESCUE'})
# 救援敌方是合法但永远无益的动作：先验压到 PASS 以下，仍保留在动作集中。
ENEMY_RESCUE_SCORE = 0.05
# 牌类加成；集合来源见 htn.scoring。
ATTACK_BONUS = 2.0
CONTROL_BONUS = 1.6
DRAW_BONUS = 1.4
SAVE_BONUS = 1.5
EQUIPMENT_BONUS = 1.1


def known_cards(observation: dict) -> dict:
    """本方已知牌：uid -> 牌面。绝不包含未公开的敌方手牌。"""
    cards: dict[str, dict] = {}
    private = observation.get('ownPrivateState') or {}
    for card in private.get('hand') or []:
        if isinstance(card, dict) and card.get('uid'):
            cards[card['uid']] = card
    for hand in (private.get('teammateHands') or {}).values():
        for card in hand or []:
            if isinstance(card, dict) and card.get('uid'):
                cards.setdefault(card['uid'], card)
    public = (observation.get('publicState') or {}).get('players') or {}
    for player in public.values():
        for zone in ('equipment', 'judge'):
            for card in player.get(zone) or []:
                if isinstance(card, dict) and card.get('uid'):
                    cards.setdefault(card['uid'], card)
    for card in (observation.get('deckConstraints') or {}).get('discardPile') or []:
        if isinstance(card, dict) and card.get('uid'):
            cards.setdefault(card['uid'], card)
    for entry in observation.get('knownCards') or []:
        card = (entry or {}).get('card') or {}
        if isinstance(card, dict) and card.get('uid'):
            cards.setdefault(card['uid'], card)
    return cards


def _card_bonus(card: dict | None) -> float:
    if not card:
        return 0.0
    name = card_name(card)
    if name in ATTACK_CARDS:
        return ATTACK_BONUS
    if name in CONTROL_CARDS:
        return CONTROL_BONUS
    if name in DRAW_CARDS:
        return DRAW_BONUS
    if name in UNIVERSAL_SAVE_CARDS or name in SELF_SAVE_CARDS:
        return SAVE_BONUS
    if card_category(card) in EQUIPMENT_CATEGORIES:
        return EQUIPMENT_BONUS
    return 0.0


def action_score(cards: dict, semantic: ActionSemantic,
                 own_team: str | None = None,
                 team_of: dict | None = None) -> float:
    score = KIND_SCORES.get(semantic.kind, UNKNOWN_KIND_SCORE)
    if semantic.kind == 'RESCUE' and own_team is not None and team_of is not None:
        targets = [target for target in semantic.targetIds if target in team_of]
        if targets and not any(team_of[target] == own_team for target in targets):
            return ENEMY_RESCUE_SCORE
    if semantic.kind in CARD_KINDS and semantic.cardIds:
        score += _card_bonus(cards.get(semantic.cardIds[0]))
    return score


def prior_scores(observation: dict,
                 semantics: Iterable[ActionSemantic]) -> dict[str, float]:
    """一次遍历构造全部动作的先验分数。"""
    cards = known_cards(observation)
    own_team = observation.get('teamId')
    players = (observation.get('publicState') or {}).get('players') or {}
    team_of = {pid: _team_name(player.get('team'))
               for pid, player in players.items()}
    return {semantic.semanticId: action_score(cards, semantic, own_team, team_of)
            for semantic in semantics}


def prior_weights(scores: dict[str, float]) -> dict[str, float]:
    """把正分数按比例归一化成先验权重；总和为 0 时退化为均匀分布。"""
    if not scores:
        return {}
    positive = {key: max(float(value), 0.0) for key, value in scores.items()}
    total = sum(positive.values())
    if total <= 0:
        uniform = 1.0 / len(positive)
        return {key: uniform for key in positive}
    return {key: value / total for key, value in positive.items()}
