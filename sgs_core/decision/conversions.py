"""转化技规则（不依赖武将建模数据也能量化的常用转化）。

from 描述支持：
  * '方块牌' / '红桃牌' / '黑桃牌' / '梅花牌' —— 单一花色
  * '红色牌' / '黑色牌' —— 颜色
  * '杀' / '闪' / '桃' / '酒' —— 同名牌
  * '一张手牌' / '手牌' —— 任意手牌
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

CONVERSION_RULES = {
    # 龙胆：杀<->闪
    '龙胆': [{'from': '杀', 'to': '闪'}, {'from': '闪', 'to': '杀'}],
    # 武圣：红色牌当杀
    '武圣': [{'from': '红色牌', 'to': '杀'}],
    # 国色：方块牌当乐不思蜀
    '国色': [{'from': '方块牌', 'to': '乐不思蜀'}],
    # 急救：红色牌当桃（濒死/回合外用）
    '急救': [{'from': '红色牌', 'to': '桃'}],
    # 倾国：黑色牌当闪
    '倾国': [{'from': '黑色牌', 'to': '闪'}],
    # 丈八蛇矛：两张手牌当杀（武器技，需两张材料）
    '丈八蛇矛': [{'from': '一张手牌', 'to': '杀', 'materials': 2}],
}

SUIT_NAMES = {'spade': '黑桃', 'heart': '红桃', 'club': '梅花', 'diamond': '方块'}

IR_COLOR_TEXT = {'red': '红色牌', 'black': '黑色牌'}
IR_SUIT_TEXT = {'spade': '黑桃牌', 'heart': '红桃牌',
                'club': '梅花牌', 'diamond': '方块牌'}


def _assets_dir() -> Path:
    return Path(__file__).resolve().parents[2] / '规则资产'


@lru_cache(maxsize=1)
def ir_conversion_rules() -> dict:
    """从 规则资产/技能IR.json 读取转化规则（技能名 -> 规则列表）。

    资产缺失时返回空字典，调用方回退到 CONVERSION_RULES 硬编码兜底。
    """
    assets = _assets_dir()
    ir_path = assets / '技能IR.json'
    trans_path = assets / 'translations.json'
    if not ir_path.exists():
        return {}
    try:
        payload = json.loads(ir_path.read_text(encoding='utf-8'))
        trans = {}
        if trans_path.exists():
            trans = (json.loads(trans_path.read_text(encoding='utf-8'))
                     .get('items') or {})
    except (OSError, ValueError):
        return {}
    rules: dict = {}
    for row in payload.get('skills') or []:
        view_as = row.get('view_as') or {}
        from_cards = view_as.get('from_cards') or {}
        as_cards = view_as.get('as_card')
        if not as_cards or not from_cards:
            continue
        if isinstance(as_cards, str):
            as_cards = [as_cards]
        descriptor = '一张手牌'
        suit = from_cards.get('suit')
        color = from_cards.get('color')
        if suit in ('red', 'black'):
            color = suit
        if suit in IR_SUIT_TEXT:
            descriptor = IR_SUIT_TEXT[suit]
        elif color in IR_COLOR_TEXT:
            descriptor = IR_COLOR_TEXT[color]
        elif from_cards.get('name'):
            descriptor = trans.get(str(from_cards['name']),
                                   str(from_cards['name']))
        materials = int(from_cards.get('count') or 1)
        name_zh = row.get('name_zh') or row['id']
        for as_card in as_cards:
            to_zh = trans.get(str(as_card), str(as_card))
            rules.setdefault(name_zh, []).append(
                {'from': descriptor, 'to': to_zh, 'materials': materials})
    return rules


def _skill_rules(skill: str) -> list:
    ir_rules = ir_conversion_rules()
    if skill in ir_rules:
        return ir_rules[skill]
    return CONVERSION_RULES.get(skill, [])
COLOR_OF_SUIT = {'spade': 'black', 'club': 'black', 'heart': 'red', 'diamond': 'red'}


def rule_candidates(frame, hand, wanted_to):
    """返回能转化为 wanted_to 的候选 [(skill, relation, material_cards)]。"""
    wanted_to = str(wanted_to or '')
    if not wanted_to:
        return []
    conversion_map = frame.get('conversion_map') if isinstance(frame, Mapping) else None
    relations = []
    if isinstance(conversion_map, Mapping):
        for skill, rows in conversion_map.items():
            for row in rows or ():
                if isinstance(row, Mapping) and str(row.get('to')) == wanted_to:
                    relations.append((str(skill), dict(row)))
    known_skills = set()
    banner = frame.get('skill_banner') or {}
    if isinstance(banner, Mapping):
        for row in banner.get('skills') or ():
            if isinstance(row, Mapping) and row.get('name'):
                known_skills.add(str(row['name']))
    known_skills.update(str(name) for name in (frame.get('known_skill_names') or ()))
    candidate_skills = list(dict.fromkeys(
        [*(ir_conversion_rules().keys()), *CONVERSION_RULES.keys()]))
    for skill in candidate_skills:
        if skill not in known_skills:
            continue
        for row in _skill_rules(skill):
            if str(row.get('to')) != wanted_to:
                continue
            if not any(rel[0] == skill for rel in relations):
                relations.append((skill, dict(row)))
    out = []
    recognized = [card for card in hand or ()
                  if isinstance(card, Mapping) and card.get('status') == 'RECOGNIZED'
                  and card.get('center')]
    for skill, row in relations:
        need = int(row.get('materials') or 1)
        materials = _match_from(recognized, str(row.get('from') or ''), need)
        if materials:
            out.append({'skill': skill, 'from': row.get('from'), 'to': wanted_to,
                        'cards': materials})
    return out


def _match_from(cards, descriptor, need):
    text = str(descriptor or '').strip()
    if text.startswith('一张'):
        text = text[2:]
    pool = [card for card in cards if card.get('playable') is not False]
    if text in ('手牌', '', '任意牌'):
        return pool[:need] if len(pool) >= need else []
    if text in ('红色牌', '黑色牌'):
        want_color = 'red' if text == '红色牌' else 'black'
        matched = [card for card in pool
                   if COLOR_OF_SUIT.get(str(card.get('suit') or '')) == want_color]
        return matched[:need] if len(matched) >= need else []
    if text in ('方块牌', '红桃牌', '黑桃牌', '梅花牌'):
        want_suit = {'方块牌': 'diamond', '红桃牌': 'heart',
                     '黑桃牌': 'spade', '梅花牌': 'club'}[text]
        matched = [card for card in pool if str(card.get('suit') or '') == want_suit]
        return matched[:need] if len(matched) >= need else []
    # 同名牌（杀/闪/桃/酒…）
    matched = [card for card in pool if str(card.get('name') or '') == text]
    return matched[:need] if len(matched) >= need else []
