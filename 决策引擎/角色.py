# -*- coding: utf-8 -*-
"""从技能 IR + 原文判断资源流向，区分进攻/辅助/防御/均衡。

规则：
- 对敌方伤害/控制/拆牌/抢牌/转化 → 进攻；
- 令队友回复/摸牌/获得/使用/获得阶段/交给 → 辅助；
- 自己回复/防止伤害 → 防御；
- 自己摸牌/转化后自己用 → 进攻资源；
- 同一技能同时给牌又加伤/抢牌 → 按进攻结算。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 决策引擎.技能IR import load_ir, load_pool  # noqa: E402

ATTACK_EFFECTS = {
    'damage': 3.0, 'hp_loss': 2.5, 'control': 2.0, 'steal': 1.5,
    'discard': 1.0, 'multi_target': 2.0, 'damage_bonus': 3.0,
}
SUPPORT_VERBS = ('回复', '摸', '获得', '使用', '视为使用')


def _text(gid, skill, pool_skills):
    return skill.get('description') or pool_skills.get(skill.get('name'), '')


def _support_in_text(text):
    # 令其/令一名其他角色 + 回复/摸/获得/使用
    if re.search(r'令(?:其|一名其他角色|一名角色)[^。]{0,12}(?:' + '|'.join(SUPPORT_VERBS) + ')', text):
        return True
    if '交给' in text and ('其他角色' in text or '其' in text):
        return True
    if '令' in text and '获得一个' in text and '阶段' in text:
        return True
    return False


def role_scores(gid):
    row = load_ir()[gid]
    pool_skills = {skill.get('name'): skill.get('description') or ''
                   for skill in (load_pool()[gid].get('skills') or [])}
    attack = 0.0
    support = 0.0
    defense = 0.0
    for skill in row.get('skills') or []:
        text = _text(gid, skill, pool_skills)
        for effect in skill.get('effects') or []:
            kind = effect.get('type')
            amount = effect.get('amount', 1)
            if amount <= 0:
                continue
            if kind == 'conversion':
                if '桃' in text or '闪' in text:
                    defense += 1.5 * amount
                elif _support_in_text(text):
                    support += 1.5 * amount
                else:
                    attack += 1.5 * amount
            elif kind in ATTACK_EFFECTS:
                attack += ATTACK_EFFECTS[kind] * amount
            elif kind in ('heal', 'protect', 'defense'):
                if '你回复' in text or '你防止' in text:
                    defense += 1.0 * amount
                else:
                    support += 1.5 * amount
        if _support_in_text(text):
            # 同一个技能里如果还有加伤/抢牌/拆牌，按进攻优先
            if re.search(r'伤害\+1|受到[^。]{0,6}伤害\+1|获得其[^。]{0,8}牌|弃置其', text):
                attack += 1.0
            else:
                support += 2.0
        if re.search(r'防止[^。]{0,8}伤害|抵消[^。]{0,8}伤害', text):
            defense += 1.0
    return round(attack, 2), round(support, 2), round(defense, 2)


def classify(gid):
    attack, support, defense = role_scores(gid)
    if attack == 0 and support == 0 and defense == 0:
        role = '均衡'
    elif attack >= max(support, defense):
        role = '进攻'
    elif support >= max(attack, defense) * 0.8 and support >= 1.5:
        role = '辅助'
    elif defense >= max(attack, support) * 1.2:
        role = '防御'
    else:
        role = '均衡'
    return {'role': role, 'attack': attack, 'support': support, 'defense': defense}


if __name__ == '__main__':
    for name in ('志张角', '谋刘赪', '吕岱', '极典韦', '关索', '极鲁肃',
                 '华佗', '荀彧', '孙尚香', '郭嘉'):
        gid = next((g for g, row in load_ir().items() if row.get('name') == name), None)
        if gid:
            print(name, classify(gid))
