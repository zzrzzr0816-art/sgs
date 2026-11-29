"""转化技规则（不依赖武将建模数据也能量化的常用转化）。

from 描述支持：
  * '方块牌' / '红桃牌' / '黑桃牌' / '梅花牌' —— 单一花色
  * '红色牌' / '黑色牌' —— 颜色
  * '杀' / '闪' / '桃' / '酒' —— 同名牌
  * '一张手牌' / '手牌' —— 任意手牌
"""
from __future__ import annotations

from collections.abc import Mapping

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
    for skill, rows in CONVERSION_RULES.items():
        if skill not in known_skills:
            continue
        for row in rows:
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
