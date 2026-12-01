# -*- coding: utf-8 -*-
"""武将类型标签：从技能 IR 的效果/时机/目标推导，不按武将名。

输出标签（0~1）：
    damage      菜刀/爆发（伤害类效果）
    multi_slash 多刀（次数/重置/追加杀）
    draw        过牌（摸牌/观星/检索）
    growth      发育（标记/资源/成长/觉醒）
    heal        回复
    control     控制（拆顺/移牌/判定）
    defense     盾将（防止/护盾/免伤）
    support     辅助（给牌/授权/救援）
    sell_hp     卖血（受伤/失血后获益）
"""
from __future__ import annotations

import json
from collections import Counter

from .triggers import listeners, norm_stage

FAMILIES = {
    'damage': ('DAMAGE', 'SLASH', 'STRIKE', 'LIEGONG', 'PAOXIAO', 'JIANXIONG',
               'FENGP', 'XUANFENG', '杀'),
    'multi_slash': ('QUOTA', 'REPEAT', 'EXTRA_SLASH', 'PAOXIAO', 'LIYONG', 'LONGDAN',
                    'DUODAO', 'SLASH', '杀'),
    'draw': ('DRAW', 'GUANXING', 'RECAST', 'FIND_GAIN', 'JINGLUE', 'SEARCH',
             'GUANCHAO', 'JUDGE', 'GUANXING2'),
    'growth': ('MARK', 'GROWTH', 'COUNTER', 'RESOURCE', 'RECORD', 'MEMORY', 'STACK',
               'TALENT', 'AWAKEN', 'JINFAN', 'LONGYUAN'),
    'heal': ('RECOVER', 'HEAL', 'BUYI', 'JIU', 'SHANXI'),
    'control': ('DISCARD', 'MOVE_CARDS', 'STEAL', 'SNATCH', 'POJUN', 'DUOJING',
                'QIANXIN', 'LINGREN', 'QILUAN', 'XUANFENG'),
    'defense': ('PREVENT', 'GUARD', 'ARMOR', 'SHIELD', 'NULLIFY', 'KONGCHENG',
                'QIANXUN', 'WUYAN', 'HUAJU', 'BAJIA'),
    'support': ('GRANT', 'TRANSFER', 'GIVE', 'RENDE', 'LIRANG', 'JIEMING', 'JIEYUE',
                'SHULIANG', 'JIYU'),
}

SELL_HP_STAGES = {'DAMAGED', 'AFTER_HP_CHANGED', 'AFTER_LOSE_HP', 'DYING_ENTER', 'DYING_EXIT'}
SELL_HP_EFFECT_TOKENS = ('DRAW', 'STEAL', 'DAMAGE', 'GAIN', 'RECOVER', 'GRANT', 'MARK')


def classify(skills) -> dict:
    scores = Counter()
    skills = list(skills or ())
    for skill in skills:
        ir = skill.get('executable_ir') or {}
        nodes = listeners(ir)
        passive_extra = ''
        for key in ('queries', 'conversion', 'persistent_rule'):
            value = ir.get(key)
            if value:
                passive_extra += ' ' + json.dumps(value, ensure_ascii=False).upper()
        if not nodes:
            scores['active'] += 1
            for family, keys in FAMILIES.items():
                if any(key in passive_extra for key in keys):
                    scores[family] += 1
        for node in nodes:
            stage = norm_stage(node.get('stage') or '')
            effects = node.get('effects') or ()
            tokens = ' '.join(str((effect or {}).get('op') or '').upper()
                              for effect in effects if isinstance(effect, dict))
            # queries / conversion 也携带强度信息（如 slash_limit、视为杀）
            extra = ''
            for key in ('queries', 'conversion', 'persistent_rule'):
                value = ir.get(key)
                if value:
                    extra += ' ' + json.dumps(value, ensure_ascii=False)
            haystack = tokens + extra.upper()
            for family, keys in FAMILIES.items():
                if any(key in haystack for key in keys):
                    scores[family] += 1
            # 时机本身就是语义：受伤后触发=卖血，造成伤害=菜刀，摸牌/判定阶段=过牌
            if stage in SELL_HP_STAGES:
                scores['sell_hp'] += 1
            if stage == 'DAMAGE_CAUSING':
                scores['damage'] += 1
            if stage in ('DRAW_MODIFY', 'PHASE_START_DRAW', 'DRAW_END', 'JUDGMENT_RESULT'):
                scores['draw'] += 1
            if stage in ('PHASE_START_PREPARE',) and 'JUDGE' in haystack:
                scores['draw'] += 1
            target = node.get('target') or {}
            if isinstance(target, dict) and target.get('other'):
                if any(key in tokens for key in ('RECOVER', 'DRAW', 'GRANT', 'TRANSFER')):
                    scores['support'] += 1
    tags = {name: round(min(1.0, 0.3 * value), 2) for name, value in scores.items()
            if name in FAMILIES or name == 'sell_hp'}
    if scores.get('sell_hp'):
        tags['sell_hp'] = round(min(1.0, 0.35 * scores['sell_hp']), 2)
    primary = max(tags, key=tags.get) if tags else 'generalist'
    return {'tags': tags, 'primary': primary, 'skills': len(skills)}
