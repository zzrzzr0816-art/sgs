# -*- coding: utf-8 -*-
"""多标签定位：爆发/发育/过牌/菜刀/卖血/盾将/保核/特殊机制。

一个武将可以同时有多个标签。
判定看资源流向和技能结构，不按武将名。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 决策引擎.技能IR import load_ir, load_pool  # noqa: E402

TAGS = ['爆发', '发育', '过牌', '菜刀', '卖血', '盾将', '保核', '特殊机制']


def _texts(gid):
    row = load_ir()[gid]
    pool_skills = {s.get('name'): s.get('description') or ''
                   for s in (load_pool()[gid].get('skills') or [])}
    for skill in row.get('skills') or []:
        yield skill, (skill.get('description') or pool_skills.get(skill.get('name'), ''))


def _cap(value, scale):
    return min(1.0, value / scale)


def tag_scores(gid):
    hp = load_ir()[gid].get('hp', 4)
    raw = {tag: 0.0 for tag in TAGS}
    for skill, text in _texts(gid):
        targets = set(skill.get('targets') or [])
        damaged = 'damaged' in (skill.get('trigger') or [])
        other_support = bool(re.search(
            r'令(?:一名角色|一名其他角色|其)[^。]{0,14}(?:摸|回复|使用|获得护甲|获得一个)', text))
        if re.search(r'受到[^。]{0,8}伤害\+1|弃置其|失去[^。]{0,6}体力', text):
            other_support = False
        protect_other = bool(re.search(r'(?:其|有[^。]{0,6}的角色)受到伤害时[^。]{0,10}防止', text))
        special_text = bool(re.search(
            r'手牌数摸至|手牌数弃至|交换座次|交换位置|跳过[^。]{0,10}(?:出牌|弃牌|摸牌)阶段|获得以下一个技能', text))
        for effect in skill.get('effects') or []:
            kind = effect.get('type')
            amount = effect.get('amount', 1)
            if amount <= 0:
                continue
            if kind in ('damage', 'hp_loss'):
                raw['菜刀'] += amount
                raw['爆发'] += amount * 0.8
            if kind in ('damage_bonus', 'multi_target', 'force_hit'):
                raw['爆发'] += amount * 1.5
                raw['菜刀'] += amount
            if kind == 'conversion':
                if '桃' in text or '闪' in text:
                    raw['盾将'] += amount
                else:
                    raw['菜刀'] += amount * 0.4
            if kind in ('draw', 'top_control', 'recast'):
                raw['过牌'] += amount
            if kind in ('mark', 'resource'):
                raw['发育'] += amount * 0.7
            if kind == 'skill_gain':
                raw['发育'] += amount
                raw['爆发'] += amount * 0.6
                if any(e.get('type') == 'draw' for e in skill.get('effects') or []):
                    raw['爆发'] += 1.0
            if kind in ('heal', 'protect', 'defense'):
                raw['盾将'] += amount
                if other_support or protect_other:
                    raw['保核'] += amount
            if kind == 'phase':
                raw['特殊机制'] += amount
                if other_support:
                    raw['保核'] += amount
            if kind == 'seat_swap':
                raw['特殊机制'] += amount * 2
            if kind == 'control' and damaged:
                raw['卖血'] += amount * 0.5
            if kind in ('gain_card', 'move_card') and other_support:
                raw['保核'] += amount
            if damaged:
                raw['卖血'] += amount * 0.4
        if other_support:
            raw['保核'] += 1.0
        if protect_other:
            raw['保核'] += 1.5
            raw['盾将'] += 0.5
        if special_text:
            raw['特殊机制'] += 1.5
        if re.search(r'涅槃|伏枥|回复至|防止[^。]{0,8}伤害', text):
            raw['盾将'] += 1.0
        if damaged and re.search(r'摸|获得|伤害|回复', text):
            raw['卖血'] += 0.5
    all_effects = [effect for skill, _ in _texts(gid) for effect in (skill.get('effects') or [])]
    if any(e.get('type') == 'skill_gain' for e in all_effects) and sum(
            e.get('amount', 1) for e in all_effects if e.get('type') == 'draw') >= 2:
        raw['爆发'] += 1.0
    if hp >= 4 and raw['盾将'] > 0:
        raw['盾将'] += 0.5
    result = {}
    for tag in TAGS:
        scale = {'过牌': 3, '发育': 2.0, '卖血': 2, '保核': 2.0,
                 '盾将': 2.5, '爆发': 2.5, '菜刀': 3, '特殊机制': 2}[tag]
        result[tag] = round(_cap(raw[tag], scale), 2)
    return result


def tags(gid):
    scores = tag_scores(gid)
    selected = [tag for tag in TAGS if scores[tag] >= 0.45]
    if not selected:
        selected = [max(scores, key=scores.get)]
    return {'tags': selected, 'scores': scores}


if __name__ == '__main__':
    for name in ('孙寒华', '谋孙尚香', '界姜维', '庞统', '界廖化',
                 '陆绩', '李昭焦伯', '郝昭', '司马师', '志张角'):
        gid = next((g for g, row in load_ir().items() if row.get('name') == name), None)
        if gid:
            print(name, tags(gid))
