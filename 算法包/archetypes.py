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


def _condition_weight(node) -> float:
    if not isinstance(node, dict):
        return 0.0
    total = 1.0
    for arg in node.get('args') or ():
        total += _condition_weight(arg)
    return total


def _max_amount(effects, op_token='DAMAGE') -> float:
    best = 1.0
    for effect in effects or ():
        if isinstance(effect, dict) and op_token in str(effect.get('op') or '').upper():
            value = effect.get('count') or effect.get('value') or effect.get('amount')
            if isinstance(value, (int, float)):
                best = max(best, float(value))
    return best


def _skill_nodes(skill):
    ir = skill.get('executable_ir') or {}
    nodes = listeners(ir)
    if nodes:
        return nodes
    return [{'stage': 'ACTIVE', 'effects': ir.get('effects') or [], 'when': None,
             'optional': False, 'queries': ir.get('queries'),
             'target': ir.get('target') or ir.get('targets')}]


def _node_haystack(node) -> str:
    effects = node.get('effects') or []
    tokens = ' '.join(str((effect or {}).get('op') or '').upper()
                      for effect in effects if isinstance(effect, dict))
    extra = ''
    for key in ('queries', 'conversion', 'persistent_rule'):
        value = node.get(key)
        if value:
            extra += ' ' + json.dumps(value, ensure_ascii=False).upper()
    return tokens + extra


def _power(family: str, node, haystack: str) -> float:
    effects = node.get('effects') or []
    stage = norm_stage(node.get('stage') or '')
    if family == 'damage':
        value = 0.35 + 0.2 * _max_amount(effects)
        if stage == 'DAMAGE_CAUSING':
            value += 0.2
        if any(key in haystack for key in ('SLASH_DISTANCE_UNLIMITED', 'IGNORE_ARMOR',
                                           'NO_RESPONSE', 'FORCED', 'MIANSHANG', '强命')):
            value += 0.1
        return min(1.0, value)
    if family == 'draw':
        base = 0.3 + 0.15 * _max_amount(effects, 'DRAW')
        return min(1.0, base + (0.1 if 'GUANXING' in haystack else 0))
    if family == 'growth':
        base = 0.3 + 0.15 * _max_amount(effects)
        return min(1.0, base + (0.1 if stage in ('TURN_END', 'TURN_START') else 0))
    if family == 'control':
        return min(1.0, 0.3 + 0.15 * _max_amount(effects, 'DISCARD'))
    if family == 'defense':
        return min(1.0, 0.35 + (0.15 if any(k in haystack for k in
                                            ('PREVENT', 'NULLIFY', 'GUARD', 'SHIELD')) else 0))
    if family == 'support':
        return min(1.0, 0.3 + 0.15 * _max_amount(effects, 'DRAW'))
    if family == 'multi_slash':
        return min(1.0, 0.35 + 0.15 * _max_amount(effects, 'SLASH'))
    if family == 'heal':
        return min(1.0, 0.3 + 0.15 * _max_amount(effects, 'RECOVER'))
    return min(1.0, 0.3 + 0.15 * _max_amount(effects))


def _family_matches(family: str, node, haystack: str) -> bool:
    stage = norm_stage(node.get('stage') or '')
    if family == 'sell_hp':
        return stage in SELL_HP_STAGES
    if any(key in haystack for key in FAMILIES[family]):
        return True
    if family == 'damage' and stage in ('DAMAGE_CAUSING', 'TARGET_CONFIRMED'):
        return True
    if family == 'draw' and stage in ('DRAW_MODIFY', 'PHASE_START_DRAW', 'DRAW_END',
                                      'JUDGMENT_RESULT'):
        return True
    return False


def _quality_map(skills, tags=None) -> dict:
    """每个已出现标签的质量分：稳定性 × 威力 × 手牌独立性。"""
    out = {}
    families = list(FAMILIES) + ['sell_hp']
    for family in families:
        if tags is not None and family not in tags:
            continue
        values = []
        for skill in skills or ():
            needs = (skill.get('card_needs') or {}).get('requirements') or []
            mandatory = sum(1 for item in needs if isinstance(item, dict) and item.get('mandatory'))
            for node in _skill_nodes(skill):
                haystack = _node_haystack(node)
                if not _family_matches(family, node, haystack):
                    continue
                consistency = 0.8
                if node.get('optional'):
                    consistency -= 0.08
                if node.get('limit'):
                    consistency -= 0.08
                consistency -= 0.05 * min(_condition_weight(node.get('when')), 4)
                independence = max(0.2, 1.0 - 0.15 * mandatory)
                values.append(0.45 * max(0.0, consistency)
                              + 0.4 * _power(family, node, haystack)
                              + 0.15 * independence)
        if values:
            out[family] = round(min(1.0, sum(values) / len(values)), 2)
    return out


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
            active_text = passive_extra + ' ' + json.dumps(
                ir.get('effects') or [], ensure_ascii=False).upper()
            for family, keys in FAMILIES.items():
                if any(key in active_text for key in keys):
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
            raw_target = node.get('target')
            if not raw_target and isinstance(ir, dict):
                raw_target = ir.get('target') or ir.get('targets')
            if isinstance(raw_target, list):
                raw_target = next((item for item in raw_target if isinstance(item, dict)), None)
            target = raw_target if isinstance(raw_target, dict) else {}
            other = bool(target.get('other'))
            for family, keys in FAMILIES.items():
                if not any(key in haystack for key in keys):
                    continue
                if family == 'control' and not other:
                    # 只弃自己的牌是成本，不是控制；保留移牌/偷牌/旋风类
                    if not any(token in haystack for token in ('MOVE_CARDS', 'STEAL',
                                                               'SNATCH', 'XUANFENG')):
                        continue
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
    quality = _quality_map(skills, tags)
    return {'tags': tags, 'quality': quality, 'primary': primary, 'skills': len(skills)}
