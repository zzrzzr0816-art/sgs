# -*- coding: utf-8 -*-
"""按座次选将评分 + 选将流程 v1（351 将池；40 将不重复；5 框/人；每框刷 1 次；同队将池互通；选将时看不见对手）。

只做选将，不涉及出牌/动作价值。

选将规则（按用户给定）：
- 351 将全部可能出现在将框；
- 每局 40 个武将是唯一、不重复的；
- 每人 5 个将框；
- 每个将框可以刷新一次；
- 同队两人将池互通（能看到并使用队友的将框）；
- 对手的将框和已选武将不可见，选将结束后才公开。

用法：
    python -X utf8 决策引擎/选将评分器.py --seed 17 --seat P1
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
import random
import re
import statistics
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

POOL_FILE = ROOT / '规则资产' / '小程序武将池.json'
SEATS = ('P1', 'P2', 'P3', 'P4')
TEAM_OF = {'P1': 0, 'P4': 0, 'P2': 1, 'P3': 1}
SEAT_ROLE = {1: '先手压制', 2: '承压反打', 3: '支点配合', 4: '收尾资源'}

WEIGHTS = {
    'hp': 1.4,
    'skill': 1.2,
    'seat': {
        1: {'attack': 1.25, 'defense': 0.65, 'support': 0.55, 'control': 0.9, 'burst': 1.2},
        2: {'attack': 0.9, 'defense': 1.25, 'support': 0.75, 'control': 0.8, 'burst': 0.9},
        3: {'attack': 0.85, 'defense': 0.8, 'support': 1.25, 'control': 1.0, 'burst': 0.85},
        4: {'attack': 1.0, 'defense': 0.9, 'support': 0.8, 'control': 0.9, 'burst': 1.1},
    },
    'synergy': 1.0,
    'fragile_penalty': 1.0,
    'left_for_teammate': 0.8,
}


KEYWORDS = {
    'attack': ('杀', '造成伤害', '伤害+1', '伤害值', '决斗', '火攻', '南蛮入侵', '万箭齐发', '强命', '加伤', '无视防具'),
    'defense': ('闪', '桃', '防止', '回复', '濒死', '护甲', '不受', '抵消', '免疫', '受到伤害'),
    'support': ('摸牌', '交给', '获得', '仁德', '遗计', '明鉴', '分配', '观看', '牌堆', '手牌'),
    'control': ('弃置', '判定', '乐不思蜀', '兵粮寸断', '拼点', '点数', '逐鹿', '翻面', '横置'),
    'burst': ('额外出牌', '不计入次数', '无次数限制', '多刀', '连弩', '酒', '出牌阶段限一次'),
}


def load_pool():
    data = json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))
    return {row['id']: row for row in data['generals']}


POOL = load_pool()
SUPP_FILE = ROOT / '规则资产' / '补充武将.json'


def _load_supplement():
    if not SUPP_FILE.exists():
        return
    try:
        data = json.loads(SUPP_FILE.read_text(encoding='utf-8-sig'))
    except Exception:
        return
    for row in data.get('generals') or []:
        if row.get('id') and row.get('name'):
            POOL[row['id']] = row


_load_supplement()

DECK_FILE = ROOT / '卡牌数据' / 'golden_2v2.json'
TRICK_NAMES = {'无懈可击', '铁索连环', '过河拆桥', '顺手牵羊', '无中生有', '火攻',
               '南蛮入侵', '决斗', '借刀杀人', '五谷丰登', '桃园结义', '万箭齐发'}


def _load_deck_counts():
    data = json.loads(DECK_FILE.read_text(encoding='utf-8'))
    return Counter(copy['printed_name'] for copy in data['copies'])


DECK_COUNTS = _load_deck_counts()
DECK_TOTAL = sum(DECK_COUNTS.values()) or 160
TRICK_TOTAL = sum(count for name, count in DECK_COUNTS.items() if name in TRICK_NAMES)
AOE_TRICK_NAMES = {'南蛮入侵', '万箭齐发', '桃园结义', '五谷丰登'}
AOE_TRICK_TOTAL = sum(count for name, count in DECK_COUNTS.items() if name in AOE_TRICK_NAMES)
SINGLE_TRICK_TOTAL = TRICK_TOTAL - AOE_TRICK_TOTAL
SLASH_TOTAL = sum(count for name, count in DECK_COUNTS.items()
                  if name in ('杀', '火杀', '雷杀'))
SUIT_COUNTS = {'红桃': 40, '方块': 40, '梅花': 40, '黑桃': 40}


def dependency_cards(gid):
    text = skill_text(gid)
    items = []
    weighted = 0.0
    has_trick = '普通锦囊' in text
    has_basic = '基本牌' in text
    for name in sorted(set(re.findall(r'【([^】]+)】', text))):
        if has_trick and name in TRICK_NAMES:
            continue
        if has_basic and name in ('杀', '闪', '桃', '酒'):
            continue
        count = SLASH_TOTAL if name in ('杀', '火杀', '雷杀') else DECK_COUNTS.get(name, 0)
        if count:
            items.append({'type': 'card', 'name': name, 'count': count})
            weighted += count
    if '普通锦囊' in text:
        count = TRICK_TOTAL + AOE_TRICK_TOTAL
        items.append({'type': 'group', 'name': '普通锦囊（含范围加权）', 'count': count})
        weighted += count
    if '基本牌' in text:
        count = SLASH_TOTAL + DECK_COUNTS.get('闪', 0) + DECK_COUNTS.get('桃', 0) + DECK_COUNTS.get('酒', 0)
        items.append({'type': 'group', 'name': '基本牌', 'count': count})
        weighted += count
    for suit, count in SUIT_COUNTS.items():
        if suit in text:
            items.append({'type': 'suit', 'name': suit, 'count': count * 0.5})
            weighted += count * 0.5
    return {'items': items, 'key_cards': round(weighted, 1),
            'deck_ratio': round(min(1.0, weighted / DECK_TOTAL), 3)}


def _unique_skills(gid):
    seen = set()
    rows = []
    for skill in (POOL.get(gid) or {}).get('skills') or []:
        name = skill.get('name')
        if name in seen:
            continue
        seen.add(name)
        rows.append(skill)
    return rows


def skill_text(gid):
    return ' '.join(str(skill.get('description') or '') for skill in _unique_skills(gid))


@lru_cache(maxsize=None)
def general_hp(gid):
    row = POOL.get(gid) or {}
    if row.get('hp'):
        return int(row['hp'])
    try:
        from 世界模型.runtime_compiler import load_character
        template = load_character(ROOT / '武将建模', gid)
        return int((template.get('base_state') or {}).get('max_hp') or 4)
    except Exception:
        return 4


@lru_cache(maxsize=None)
def runtime_meta(gid):
    """技能 IR 的触发类型/次数，用于可靠性与一次性技能折价。"""
    try:
        from 世界模型.runtime_compiler import load_character
        template = load_character(ROOT / '武将建模', gid)
        kinds = [str(skill.get('activation_type') or '') for skill in template.get('skills') or []]
    except Exception:
        kinds = []
    return {'locked': kinds.count('LOCKED') + kinds.count('PASSIVE_MODIFIER'),
            'limited': kinds.count('LIMITED'), 'awakening': kinds.count('AWAKENING'),
            'active': kinds.count('ACTIVE'), 'triggered': kinds.count('TRIGGERED_OPTIONAL')}


CN_NUM = {'一': 1, '两': 2, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8}


def _amounts(text, verb, unit):
    total = 0
    for token in re.findall(verb + r'\s*([一二两三四五六七八\d]+)\s*' + unit, text):
        total += int(token) if token.isdigit() else CN_NUM.get(token, 0)
    return total


POSITIVE_EFFECTS = ('造成', '摸', '回复', '获得', '弃置其', '令其', '伤害+1', '强命',
                    '无次数', '额外', '观看', '交给')
SELF_COST = ('你弃', '你失去', '或失去1点体力', '你翻面')


def _skill_details(gid):
    """逐个技能判断正面/负面，以及标记的生成/消耗/连招。"""
    details = []
    mark_counts = {}
    generated_marks = set()
    consumed_marks = set()
    for skill in _unique_skills(gid):
        text = str(skill.get('description') or '')
        is_cost = any(word in text for word in SELF_COST)
        positive = any(word in text for word in POSITIVE_EFFECTS)
        marks = re.findall(r'[“"]([^”"]+)[”"]标记', text)
        consume_mark = bool(marks) and ('弃' in text or '失去' in text)
        generate_mark = bool(marks) and ('获得' in text) and not consume_mark
        if generate_mark:
            generated_marks.update(marks)
        if consume_mark:
            consumed_marks.update(marks)
            for mark in marks:
                mark_counts[mark] = mark_counts.get(mark, 0) + 1
        details.append({'name': skill.get('name'), 'text': text,
                        'negative': is_cost and not positive,
                        'flip': ('翻面' in text and '大于3' not in text),
                        'cost_in_positive': is_cost and positive,
                        'consume_mark': consume_mark,
                        'generate_mark': generate_mark})
    combo = len(generated_marks & consumed_marks)
    # 只有“被消耗但没有生成”的标记才算冲突；生成+消耗是连招
    conflict = sum(1 for mark, count in mark_counts.items()
                   if count > 1 and mark not in generated_marks)
    drawback = (sum(1 for row in details if row['negative']) +
                sum(0.5 for row in details if row['flip']) +
                sum(0.3 for row in details if row['cost_in_positive']) +
                conflict)
    return {'details': details, 'drawback': drawback, 'conflict': conflict, 'combo': combo}


@lru_cache(maxsize=None)
def profile(gid):
    text = skill_text(gid)
    roles = {role: sum(1 for word in words if word in text)
             for role, words in KEYWORDS.items()}
    roles['defense'] = max(0, roles['defense'] - text.count('被【闪】') - text.count('被闪'))
    meta = runtime_meta(gid)
    slash_damage = 0
    direct_damage = 0
    for skill in _unique_skills(gid):
        desc = str(skill.get('description') or '')
        amount = sum(int(token) if token.isdigit() else CN_NUM.get(token, 0)
                    for token in re.findall(r'造成\s*([一二两三四五六七八\d]+)\s*点(?:火焰|雷电|雷|火)?伤害', desc))
        if amount:
            if '【杀】' in desc:
                slash_damage += amount
            else:
                direct_damage += amount
    metrics = {
        'damage': slash_damage,
        'direct_damage': direct_damage,
        'hp_loss': sum(int(token) if token.isdigit() else CN_NUM.get(token, 0)
                       for token in re.findall(r'(?:令(?:其|目标角色|该角色|一名角色)|其)[^。]{0,12}失去\s*([一二两三四五六七八\d]+)\s*点体力', text)),
        'draw': _amounts(text, '摸', '张'),
        'heal': _amounts(text, '回复', '点体力'),
        'targets': max([int(token) if token.isdigit() else CN_NUM.get(token, 0)
                        for token in re.findall(r'至多\s*([一二两三四五六七八\d]+)\s*名', text)] or [0]),
        'cost': sum(text.count(word) for word in ('弃置一张', '弃置两张', '失去1点体力', '弃置所有手牌')),
        'filter': text.count('观看') + text.count('重铸') + text.count('制衡') +
                  len(re.findall(r'摸[^。]{0,20}弃置', text)),
        'steal': (len(re.findall(r'获得(?:其|一名角色|目标角色|至多[^。]{0,8}角色)[^。]{0,12}牌', text)) +
                  len(re.findall(r'获得每名[^。]{0,12}牌', text)) +
                  len(re.findall(r'区域里的一张牌', text))),
        'dismantle': len(re.findall(r'弃置(?:其|一名角色|目标角色)[^。]{0,12}牌', text)),
        'pindian': text.count('拼点'),
        'multi': text.count('无次数限制') + text.count('不计入次数') + text.count('额外出牌'),
        'damage_bonus': len(re.findall(r'伤害(?:值|基数)?\+1', text)) + text.count('加伤'),
        'force_hit': sum(text.count(word) for word in ('强命', '强中', '不可闪避', '不能使用闪')),
        'armor_pierce': text.count('无视防具'),
        'damage_reduction': sum(text.count(word) for word in ('防止', '抵消', '免疫', '伤害-1')),
        'range': sum(text.count(word) for word in ('无距离限制', '攻击距离', '距离+')),
        'extra_phase': sum(text.count(word) for word in ('额外出牌阶段', '额外回合')),
        'team_extra_phase': len(re.findall(r'(?:令其|其)[^。]{0,12}额外出牌阶段', text)),
        'limited_text': text.count('限定技'),
        'disable': sum(text.count(word) for word in ('不能使用', '失效', '翻面', '横置')),
        'judge': sum(text.count(word) for word in ('判定', '改判', '观看牌堆顶')),
        'tutor': sum(text.count(word) for word in ('从牌堆', '随机获得', '获得一张')),
        'protect': sum(text.count(word) for word in ('防止其', '替其', '代替其')),
        'team_draw': len(re.findall(r'令其摸|其摸|各摸|与其各摸', text)),
        'reveal_choose': text.count('亮出牌堆顶') + text.count('亮出'),
        'damage_redirect': text.count('视为对其造成过') + text.count('令其受到防止伤害'),
        'scaling': sum(text.count(word) for word in ('标记', '累计', '成长', '觉醒')),
        'random': text.count('随机'),
        'once': text.count('限一次'),
        'negative': sum(text.count(word) for word in ('不能使用牌', '失去技能')),
        'skill_lock': sum(text.count(word) for word in ('非锁定技失效', '不能发动技能', '技能无效')),
        'transfer': (text.count('交给') +
                     len(re.findall(r'令[^。]{0,8}获得[^。]{0,8}牌', text)) +
                     sum(text.count(word) for word in ('遗计', '仁德', '明鉴', '授牌'))),
        'suit_cond': sum(text.count(word) for word in ('红桃', '方块', '梅花', '黑桃', '红色', '黑色')),
        'rank_cond': text.count('点数'),
        'state_cond': sum(text.count(word) for word in ('手牌数', '体力值', '已损失体力')),
        'choice': text.count('选择一项'),
        'if_count': text.count('若'),
        'freq_turn': text.count('每回合限一次'),
        'freq_phase': text.count('出牌阶段限一次'),
        'self_damage': len(re.findall(r'受到[^。]{0,12}伤害后', text)),
        'other_damage': len(re.findall(r'(?:当有|有|当一名|一名)角色受到', text)),
        'damage_taken': len(re.findall(r'受到[^。]{0,12}伤害后', text)),
        'judge_trigger': text.count('判定牌生效') + text.count('判定后'),
        'equip_discard': sum(text.count(word) for word in ('装备牌进入弃牌堆', '装备进入弃牌堆')),
        'card_discard': sum(text.count(word) for word in ('牌进入弃牌堆', '因弃置而进入弃牌堆')),
        'equip_lost': sum(text.count(word) for word in ('失去装备', '装备区里的牌')),
        'phase_trigger': sum(text.count(word) for word in ('回合开始时', '阶段开始时', '准备阶段', '结束阶段')),
        'damage_dealt': sum(text.count(word) for word in ('造成伤害后', '造成1点伤害后')),
        'target_trigger': sum(text.count(word) for word in ('指定目标后', '成为目标')),
        'area_steal': 3 if ('每名其他角色' in text and '区域里的一张牌' in text) else 0,
        'distance_def': sum(text.count(word) for word in ('距离+1', '计算与你的距离+1')),
        'contest': text.count('逐鹿'),
        'aoe': sum(text.count(word) for word in ('所有其他角色', '所有角色', '全场')),
        'equip_interact': sum(text.count(word) for word in ('装备区', '装备牌')),
        'hand_limit': text.count('手牌上限'),
        'max_hp': text.count('体力上限'),
        'death_trigger': sum(text.count(word) for word in ('死亡时', '濒死')),
        'type_lock': sum(text.count(word) for word in ('不能使用锦囊', '不能使用基本牌', '不能使用装备')),
        'ally_buff': len(re.findall(r'令其摸|令[^。]{0,6}回复|其手牌上限', text)),
        'chain': sum(text.count(word) for word in ('横置', '铁索')),
        'range_reach': 2 if ('无距离' in text or '攻击距离+' in text or
                            '距离-1' in text or '马术' in text) else 1,
        'dilemma': text.count('选择一项') + text.count('谋弈'),
        'invalidate': text.count('令之无效') + text.count('此牌无效'),
        'seat_swap': text.count('交换座次') + text.count('交换位置'),
        'reflect': text.count('伤害来源') + text.count('反伤'),
        'heal_amp': text.count('回复值+1') + text.count('回复体力时，此回复值+1'),
        'damage_aura': text.count('造成伤害时，此伤害值+1') + text.count('受到的伤害+1'),
        'peach_convert': text.count('视为使用一张【桃】'),
        'point_gain': len(re.findall(r'点数为[0-9~～\\-]+的牌', text)),
        'name_record': text.count('记录') + text.count('牌名'),
        'revive': text.count('回复至1点') + text.count('回复至3点') + text.count('涅槃'),
        'hand_limit_bonus': text.count('手牌上限+'),
        'extra_turn': text.count('额外回合'),
        'card_conversion': text.count('当做') + text.count('当作') + text.count('任意一张牌当'),
        'team_turn_dependency': text.count('其回合') + text.count('队友'),
        'weapon_dependency': text.count('装备了武器') + text.count('装备区有武器'),
        'variable_draw': len(re.findall(r'摸(?:等量|X|至多X)张', text)),
        'variable_heal': len(re.findall(r'回复X点体力', text)),
        'duel_skill': text.count('决斗'),
        'skip_draw': (len(re.findall(r'(?:令其|使其|其|拥有[^。]{0,12}的角色)[^。]{0,14}跳过[^。]{0,10}摸牌阶段', text)) +
                      len(re.findall(r'跳过其[^。]{0,8}摸牌阶段', text))),
        'force_discard_phase': len(re.findall(r'(?:额外执行|执行一个|跳过)[^。]{0,12}弃牌阶段', text)),
        'phase_transfer': len(re.findall(r'阶段[^。]{0,20}(?:获得|执行)[^。]{0,6}阶段', text)),
        'hand_pressure': text.count('手牌数大于') + text.count('手牌数小于'),
        'top_control': (text.count('观看牌堆顶') + text.count('置于牌堆顶') +
                        text.count('牌堆顶或牌堆底') + text.count('放回牌堆顶')),
        'large_draw': 3 if '亮出牌堆顶的五张' in text else 0,
        'extra_target': text.count('额外指定') + text.count('额外目标'),
        'variable_draw': text.count('摸X张') + text.count('摸X张牌'),
        'prevent_damage': text.count('防止此伤害') + text.count('防止伤害'),
        'hand_adjust': text.count('摸至') + text.count('弃至') + text.count('手牌数相同'),
        'trick_trigger': text.count('普通锦囊') + text.count('锦囊牌'),
        'slash_trigger': (text.count('当你使用【杀】') + text.count('使用【杀】指定') +
                          text.count('杀结算') + text.count('视为使用一张【杀】')),
        'dep_dodge': '【闪】' in text,
        'dep_peach': '【桃】' in text,
        'dep_wine': '【酒】' in text,
        'dep_nullify': '无懈可击' in text,
        'strategy_gain': sum(int(x) for x in re.findall(r'获得\s*(\d+)\s*点.{0,3}谋略值', text)),
        'strategy_cost': sum(int(x) for x in re.findall(r'消耗\s*(\d+)\s*点.{0,3}谋略值', text)),
        'strategy_start': 1 if ('游戏开始时' in text and '谋略值' in text) else 0,
        'give_cards': (text.count('交给') +
                       len(re.findall(r'令[^。]{0,6}获得[^。]{0,6}牌', text)) +
                       len(re.findall(r'各摸', text))),
        'give_wine': (text.count('令其视为使用一张【酒】') +
                      text.count('各视为使用一张【酒】')),
        'multi_resolution': text.count('额外结算') + text.count('结算X次'),
        'give_slash': text.count('令其视为使用一张【杀】'),
        'team_extra': (text.count('令其不计入次数') + text.count('令其无次数限制')),
    }
    try:
        from 决策引擎.连招推演 import infer as _combo_infer
        lethal_pressure = _combo_infer(gid)['lethal']['lethal_pressure']
    except Exception:
        lethal_pressure = 0.0
    assist_burst = (metrics['give_cards'] * 0.4 + metrics['give_wine'] * 1.5 +
                    metrics['give_slash'] * 1.0 + metrics['team_extra'] * 1.0)
    skill_strengths = []
    for skill in _unique_skills(gid):
        skill_text_value = str(skill.get('description') or '')
        amount = (_amounts(skill_text_value, '造成', '点伤害') * 2.0 +
                  _amounts(skill_text_value, '摸', '张') * 1.2 +
                  _amounts(skill_text_value, '回复', '点体力') * 1.2)
        x_count = (skill_text_value.count('X张') + skill_text_value.count('X个目标') +
                   skill_text_value.count('X点伤害') + skill_text_value.count('X名'))
        if x_count:
            if '至多4' in skill_text_value or '至多四' in skill_text_value:
                x_value = 2.5
            elif '体力值' in skill_text_value or '手牌数' in skill_text_value:
                x_value = 2.0
            else:
                x_value = 1.5
            amount += x_count * x_value
        condition = max(0.55, 1.0 - skill_text_value.count('若') * 0.06)
        if '若你赢' in skill_text_value or '若此牌为' in skill_text_value:
            condition = max(0.5, condition - 0.08)
        if '下回合' in skill_text_value:
            duration = 0.8
        elif '直到回合结束' in skill_text_value or '本回合' in skill_text_value:
            duration = 0.9
        elif '永久' in skill_text_value or '直到游戏结束' in skill_text_value:
            duration = 1.2
        else:
            duration = 1.0
        if '锁定技' in skill_text_value or '被动' in skill_text_value:
            frequency = 1.2
        elif '每回合限一次' in skill_text_value:
            frequency = 1.0
        elif '出牌阶段限一次' in skill_text_value:
            frequency = 0.8
        elif '限一次' in skill_text_value:
            frequency = 0.6
        elif '限定技' in skill_text_value:
            frequency = 0.3
        else:
            frequency = 1.0
        if '使命技' in skill_text_value or '觉醒技' in skill_text_value:
            condition *= 0.4
        if '限定技' in skill_text_value:
            condition *= 0.55
        skill_strengths.append((amount + 0.5) * frequency * condition * duration)
    skill_strengths.sort(reverse=True)
    strength = sum(skill_strengths[:2]) + 0.4 * sum(skill_strengths[2:])
    mark_names = []
    for skill in _unique_skills(gid):
        mark_names += re.findall(r'[“"]([^”"]+)[”"]标记', str(skill.get('description') or ''))
    shared_marks = len(mark_names) != len(set(mark_names))
    if shared_marks:
        strength *= 0.7
    coverage = []
    if metrics['trick_trigger']:
        coverage.append((AOE_TRICK_TOTAL * 2 + SINGLE_TRICK_TOTAL) / DECK_TOTAL)
    if metrics['slash_trigger']:
        coverage.append(SLASH_TOTAL / DECK_TOTAL)
    for key, name in (('dep_dodge', '闪'), ('dep_peach', '桃'),
                      ('dep_wine', '酒'), ('dep_nullify', '无懈可击')):
        if metrics[key]:
            coverage.append(DECK_COUNTS.get(name, 0) / DECK_TOTAL)
    dependencies = dependency_cards(gid)
    deck_support = dependencies['deck_ratio']
    blood_value = min(5.0, metrics['self_damage'] * (
        1.0 + metrics['draw'] * 0.4 + metrics['area_steal'] * 0.4 +
        metrics['steal'] * 0.4 + metrics['transfer'] * 0.4))
    strategy = (metrics['strategy_start'] * 0.5 + metrics['strategy_gain'] * 0.4 -
                metrics['strategy_cost'] * 0.2)
    mission = sum(1 for skill in _unique_skills(gid)
                  if '使命技' in str(skill.get('description') or ''))
    polarity = _skill_details(gid)
    peach_dependency = min(1.0, metrics['damage_taken'] * (1.0 if metrics['heal'] == 0 else 0.5))
    trigger_events = [label for label, count in (
        ('受伤', metrics['damage_taken']), ('其他角色受伤', metrics['other_damage']),
        ('判定', metrics['judge_trigger']),
        ('装备进弃牌堆', metrics['equip_discard']), ('牌进弃牌堆', metrics['card_discard']),
        ('失去装备', metrics['equip_lost']), ('阶段开始/结束', metrics['phase_trigger']),
        ('造成伤害', metrics['damage_dealt']), ('指定目标', metrics['target_trigger'])) if count]
    return {'gid': gid, 'hp': general_hp(gid),
            'skills': len((POOL.get(gid) or {}).get('skills') or []),
            'roles': roles, 'metrics': metrics, 'meta': meta, 'text': text,
            'drawback': polarity['drawback'], 'conflict': polarity['conflict'],
            'combo': polarity['combo'],
            'skill_details': polarity['details'], 'peach_dependency': peach_dependency,
            'lethal_pressure': lethal_pressure, 'assist_burst': round(assist_burst, 2),
            'strength': round(strength, 2), 'mission': mission, 'shared_marks': shared_marks,
            'deck_support': round(deck_support, 3), 'blood_value': round(blood_value, 2),
            'dependencies': dependencies['items'],
            'key_cards': dependencies['key_cards'], 'strategy': round(strategy, 2),
            'trigger_events': trigger_events}


FIT_FILE = ROOT / '规则资产' / '选将权重_拟合.json'

FACTOR_WEIGHTS = {
    'survival': 1.0, 'offense': 1.0, 'card': 0.85, 'control': 0.65,
    'tempo': 0.75, 'support': 0.7, 'pindian': 0.4, 'scaling': 0.4,
    'reliability': 0.5, 'cost': 0.7, 'consistency': 0.5, 'drawback': 1.2, 'combo': 0.6, 'strength': 0.5, 'deck': 0.5, 'strategy': 0.5, 'blood': 0.6, 'seat_swap': 1.2, 'kill': 1.0, 'disruption': 1.0, 'direct': 0.8, 'hp_loss': 0.9, 'phase_control': 1.0, 'hand_pressure': 0.8, 'units': 1.0,
}


def trigger_ease(data):
    """技能触发难度：条件越多、越依赖花色/点数/选择/随机/次数，越难稳定兑现。"""
    m = data['metrics']
    meta = data['meta']
    ease = 0.85
    ease += meta['locked'] * 0.15
    ease -= (m['suit_cond'] * 0.04 + m['rank_cond'] * 0.05 +
             m['state_cond'] * 0.05 + m['choice'] * 0.02 +
             m['random'] * 0.15 + m['if_count'] * 0.02)
    ease -= m['freq_turn'] * 0.12 + m['freq_phase'] * 0.08
    ease -= m['damage_taken'] * 0.12 + m['judge_trigger'] * 0.08
    ease += min(0.1, m['other_damage'] * 0.03)
    ease -= m['contest'] * 0.08
    ease -= (m['equip_discard'] * 0.06 + m['card_discard'] * 0.04 +
             m['equip_lost'] * 0.03 + m['phase_trigger'] * 0.02 +
             m['damage_dealt'] * 0.03 + m['target_trigger'] * 0.03)
    ease -= meta['limited'] * 0.25 + meta['awakening'] * 0.15
    return max(0.25, min(1.0, ease))


def _load_fitted():
    if not FIT_FILE.exists():
        return
    try:
        data = json.loads(FIT_FILE.read_text(encoding='utf-8-sig'))
    except Exception:
        return
    for key, value in (data.get('factor_weights') or {}).items():
        if key in FACTOR_WEIGHTS:
            FACTOR_WEIGHTS[key] = float(value)


_load_fitted()


COUNTER_RULES = {
    'control': {'burst', 'support', 'draw'},
    'force': {'defense'},
    'burst': {'fragile', 'support'},
    'aoe': {'fragile', 'support'},
    'dismantle': {'equip', 'mark'},
    'heal': {'burst'},
}


@lru_cache(maxsize=None)
def archetypes(gid):
    data = profile(gid)
    f = score_factors(data)
    m = data['metrics']
    tags = set()
    if f['offense'] >= 2 or m['damage_bonus'] or m['force_hit'] or m['multi']:
        tags.add('burst')
    if f['survival'] >= 2.5 or data['roles']['defense']:
        tags.add('defense')
    if f['support'] >= 1.0 or m['transfer']:
        tags.add('support')
    if f['card'] >= 1.0 or m['draw'] >= 2:
        tags.add('draw')
    if f['control'] >= 1.0 or m['disable'] or m['skill_lock']:
        tags.add('control')
    if m['equip_interact']:
        tags.add('equip')
    if data['metrics']['scaling'] or data['strategy'] or data['shared_marks']:
        tags.add('mark')
    if data['hp'] <= 3 and not data['roles']['defense']:
        tags.add('fragile')
    if m['force_hit']:
        tags.add('force')
    if m['aoe']:
        tags.add('aoe')
    if m['dismantle'] or m['steal']:
        tags.add('dismantle')
    if not tags:
        mapping = [('burst', f['offense']), ('defense', f['survival']),
                   ('support', f['support']), ('draw', f['card']), ('control', f['control'])]
        tags.add(max(mapping, key=lambda item: item[1])[0])
    return tuple(sorted(tags))


@lru_cache(maxsize=None)
def _tag_counts():
    from collections import Counter
    counter = Counter()
    for gid in POOL:
        for tag in archetypes(gid):
            counter[tag] += 1
    return counter


def targeted_counter(gid):
    """对手可主动针对的难度：拼点留K最容易，杀靠闪、锦囊靠无懈更难。"""
    m = profile(gid)['metrics']
    risk = 0.0
    if m['pindian']:
        risk = max(risk, 0.15)
    if m['force_hit'] or m['damage_bonus']:
        risk = max(risk, 0.18)
    if m['trick_trigger']:
        risk = max(risk, 0.12)
    if m['equip_interact']:
        risk = max(risk, 0.20)
    if m['self_damage']:
        risk = max(risk, 0.24)
    if m['state_cond']:
        risk = max(risk, 0.18)
    if m['judge'] or m['judge_trigger']:
        risk = max(risk, 0.16)
    if m['scaling']:
        risk = max(risk, 0.12)
    if profile(gid)['hp'] <= 3 and not profile(gid)['roles']['defense']:
        risk = max(risk, 0.15)
    return risk


def counter_pressure(gid):
    tags = set(archetypes(gid))
    counts = _tag_counts()
    pressure = 0
    for attacker, victims in COUNTER_RULES.items():
        if tags & victims:
            pressure += counts.get(attacker, 0)
    return min(1.0, pressure / max(1, len(POOL)))


def score_factors(data):
    """把技能拆成可解释的因子；每个因子只做自己那一类，不重复计分。"""
    m = data['metrics']
    roles = data['roles']
    meta = data['meta']
    ease = trigger_ease(data)
    mult = 0.55 + 0.45 * ease
    factors = {
        'survival': (min(data['hp'], 4) * 0.65 + max(0, data['hp'] - 4) * 0.1 +
                     roles['defense'] * 0.5 +
                     m['heal'] * 0.4 + m['damage_reduction'] * 0.6 +
                     m['distance_def'] * 0.4 + m['hand_limit'] * 0.2 +
                     m['max_hp'] * 0.3 + m['death_trigger'] * 0.2 +
                     m['damage_redirect'] * 0.4 + m['prevent_damage'] * 0.5) * mult,
        'offense': (m['damage'] * 0.5 + m['damage_bonus'] * 1.2 +
                    m['force_hit'] * 0.9 + m['multi'] * 0.7 +
                    m['targets'] * 0.3 + roles['attack'] * 0.3 +
                    m['armor_pierce'] * 0.4 + m['aoe'] * 0.4 +
                    m['extra_target'] * 0.5) * mult *
                    (0.85 if m['range_reach'] == 1 else 1.0),
        'card': (m['draw'] * 0.5 + m['filter'] * 0.5 + m['steal'] * 0.6 +
                 m['dismantle'] * 0.5 + m['tutor'] * 0.4 +
                 m['area_steal'] * 0.6 + m['reveal_choose'] * 0.8 +
                 m['other_damage'] * 0.5 + m['variable_draw'] * 0.8 +
                 m['hand_adjust'] * 0.8 + m['invalidate'] * 0.4) * mult,
        'control': (roles['control'] * 0.45 + m['disable'] * 0.5 + m['judge'] * 0.3 +
                    m['skill_lock'] * 0.8 + m['chain'] * 0.2 +
                    m['type_lock'] * 0.3 + m['dilemma'] * 0.5 +
                    m['invalidate'] * 0.8) * mult,
        'tempo': (roles['burst'] * 0.5 + max(0, m['extra_phase'] - m['team_extra_phase']) * 0.8 +
                  m['multi_resolution'] * 0.8 +
                  m['multi'] * 0.3 + m['pindian'] * 0.3 + m['range'] * 0.2 +
                  m['contest'] * 0.3) * mult,
        'support': (roles['support'] * 0.45 + m['team_draw'] * 0.5 +
                    m['protect'] * 0.5 + m['tutor'] * 0.2 + m['transfer'] * 0.6 +
                    m['ally_buff'] * 0.4 + data['assist_burst'] * 0.8 +
                    m['team_extra_phase'] * 1.2) * mult,
        'pindian': m['pindian'] * 0.85 * mult,
        'scaling': ((m['scaling'] * 0.4 + m['death_trigger'] * 0.2) * mult *
                    (0.5 if data['mission'] else 1.0) *
                    (0.7 if data.get('shared_marks') else 1.0)),
        'reliability': (meta['locked'] * 0.5 + meta['triggered'] * 0.4 +
                        meta['active'] * 0.3 - meta['limited'] * 0.3 -
                        meta['awakening'] * 0.3 - m['random'] * 0.20 - m['once'] * 0.1 -
                        m['suit_cond'] * 0.15 - data['mission'] * 0.4),
        'cost': m['cost'] * 0.5 + m['negative'] * 0.5,
        'consistency': ease * 1.5,
        'drawback': (data['drawback'] + data['peach_dependency'] * 0.5 +
                     m['type_lock'] * 0.5),
        'combo': data['combo'] * 0.8,
        'strength': data['strength'] * 0.35,
        'deck': data['deck_support'] * 2.0,
        'strategy': data['strategy'] * 1.5,
        'blood': data['blood_value'] * 1.2,
        'direct': m['direct_damage'] * 2.0,
        'hp_loss': m['hp_loss'] * 3.0,
        'phase_control': (m['skip_draw'] * 2.0 + m['force_discard_phase'] * 1.5 +
                          m['phase_transfer'] * 1.2),
        'hand_pressure': m['hand_pressure'] * 0.8,
        'seat_swap': m['seat_swap'] * 8.0,
    }
    pressure = factors['offense'] + factors['control'] + m['dismantle'] * 0.5 + m['steal'] * 0.5
    factors['support'] *= 0.5 + 0.5 * min(1.0, pressure / 2.0)
    lethal = data.get('lethal_pressure', 0.0)
    cost_pressure = data['drawback'] + m['cost'] * 0.3 + (1.0 - ease) * 2.0
    lethal = lethal / (1.0 + 0.25 * cost_pressure)
    kill_raw = (6.0 + (lethal - 0.8) * 8.0) if lethal >= 0.8 else lethal * 2.0
    kill_reliability = (0.55 + 0.45 * ease) * (1.0 - 0.5 * targeted_counter(data['gid']))
    if m['pindian']:
        kill_reliability *= 0.85
    factors['kill'] = kill_raw * kill_reliability
    factors['disruption'] = factors['control'] * 1.2 + m['seat_swap'] * 1.5 + m['dilemma'] * 0.3
    units = (m['damage'] * 1.2 + m['direct_damage'] * 2 + m['hp_loss'] * 2 +
             m['draw'] + m['heal'] * 2 + m['steal'] + m['dismantle'] +
             m['force_hit'] + m['multi'] + m['aoe'] * 2 +
             m['transfer'] + m['team_draw'] + m['team_extra_phase'] * 2 +
             m['skip_draw'] * 2 + m['phase_transfer'] * 2 + m['seat_swap'] * 2 +
             m['hand_pressure'] + m['dilemma'] + m['reflect'] +
             m['heal_amp'] * 1.5 + m['damage_aura'] * 2 + m['peach_convert'] * 2 +
             m['point_gain'] + m['name_record'] * 0.5 + m['revive'] * 3 +
             m['hand_limit_bonus'] + m['extra_turn'] * 3 +
             m['damage_redirect'] * 3 + m['prevent_damage'] * 2 +
             m['damage_reduction'] + m['card_conversion'] * 2 +
             m['variable_draw'] * 1.5 + m['variable_heal'] * 2 + m['duel_skill'] +
             data['blood_value'] + data['strategy'] + m['top_control'] * 2 +
             m['large_draw'] * 2 + data['lethal_pressure'] * 8 -
             m['cost'] - data['drawback'])
    if m['team_turn_dependency']:
        units *= 0.60
        factors['kill'] *= 0.40
    if m['weapon_dependency']:
        units *= 0.8
        factors['kill'] *= 0.7
    factors['units'] = units * ease
    factors['drawback'] += m['pindian'] * 0.6
    return factors


@lru_cache(maxsize=None)
def seat_score(gid, seat, teammate_general=None):
    # 统一牌值：1血≈2牌；旧因子只保留小权重作为修正
    for _key in list(FACTOR_WEIGHTS):
        FACTOR_WEIGHTS[_key] = 0.15
    FACTOR_WEIGHTS['units'] = 3.0
    """选将阶段评分：技能因子 + 座位适配 + 队友联动；不使用对手信息。"""
    data = profile(gid)
    factors = score_factors(data)
    role = int(str(seat)[1:])
    pressure = (factors['offense'] + factors['control'] +
                data['metrics']['dismantle'] * 0.5 + data['metrics']['steal'] * 0.5)
    score = sum(factors[key] * weight for key, weight in FACTOR_WEIGHTS.items()
                if key not in ('cost', 'drawback'))
    score -= factors['cost'] * FACTOR_WEIGHTS['cost']
    score -= factors['drawback'] * FACTOR_WEIGHTS['drawback']

    # 座位适配：这个座位最需要什么、最怕什么
    if role == 1:
        score += factors['offense'] * 0.6 + factors['tempo'] * 0.4 + factors['kill'] * 0.2
        score -= factors['support'] * 0.4
        if data['metrics']['range_reach'] == 1:
            score -= 1.5
        if factors['support'] > factors['offense']:
            score -= 2.0
    elif role == 2:
        score += factors['survival'] * 0.6 + factors['support'] * 0.1 + factors['disruption'] * 0.15
        score += data['blood_value'] * 0.8 + data['metrics']['reflect'] * 1.5
        if data['blood_value'] == 0 and data['metrics']['reflect'] == 0 and not data['roles']['defense']:
            score *= 0.75
        score -= factors['offense'] * 0.2
        p2_defense = (factors['survival'] + data['blood_value'] +
                      data['metrics']['reflect'] * 1.5)
        if p2_defense < 4.0:
            score *= 0.70
        elif p2_defense < 5.0:
            score *= 0.85
        if data['hp'] <= 3:
            score -= 3.0 if factors['survival'] < 3.0 else 1.0
            if not data['roles']['defense']:
                score -= 1.0
    elif role == 3:
        score += factors['support'] * 0.55 + factors['card'] * 0.35 + factors['control'] * 0.3 + factors['disruption'] * 0.15
        score -= factors['offense'] * 0.25
    elif role == 4:
        score += factors['offense'] * 0.4 + factors['scaling'] * 0.35 + factors['survival'] * 0.2 + factors['kill'] * 0.2
        score -= factors['support'] * 0.3

    if teammate_general:
        mate_factors = score_factors(profile(teammate_general))
        if factors['support'] and mate_factors['offense']:
            score += WEIGHTS['synergy']
        if factors['offense'] and mate_factors['support']:
            score += WEIGHTS['synergy']
        if factors['offense'] > 3 and mate_factors['offense'] > 3:
            score -= 0.5
        if factors['support'] > 3 and mate_factors['support'] > 3:
            score -= 0.5
        score += data['assist_burst'] * profile(teammate_general)['lethal_pressure'] * 0.6
    if role in (1, 4) and pressure < 1.0:
        score -= 1.5
    if str(seat) == 'P2' and data['hp'] <= 3 and data['roles']['defense'] == 0:
        score -= WEIGHTS['fragile_penalty']
    direct_pressure = (data['metrics']['damage'] * 2 + data['metrics']['damage_bonus'] +
                       data['metrics']['force_hit'] + data['metrics']['multi'] * 0.5 +
                       data['metrics']['aoe'] + data['metrics']['dismantle'] +
                       data['metrics']['steal'] + data['metrics']['skill_lock'] +
                       data['assist_burst'] * 1.2 + data['strategy'] * 0.8 +
                       data['metrics']['skip_draw'] * 1.0 +
                       data['metrics']['phase_transfer'] * 1.0 +
                       data['metrics']['hand_pressure'] * 0.4)
    if direct_pressure < 1.0:
        score *= 0.65
    elif direct_pressure < 2.0:
        score *= 0.85
    score *= (1.0 - 0.35 * counter_pressure(gid))
    score *= (1.0 - 0.40 * targeted_counter(gid))
    return round(score * 2.0, 2)


def rank_boxes(box_ids, seat, teammate_general=None):
    rows = []
    for gid in box_ids:
        row = POOL.get(gid) or {}
        rows.append({'id': gid, 'name': row.get('name') or gid,
                     'pack': row.get('pack'), 'score': seat_score(gid, seat, teammate_general),
                     'roles': profile(gid)['roles']})
    rows.sort(key=lambda item: -item['score'])
    return rows


class DraftSession:
    """40 将不重复、每人 5 框、每框刷 1 次、同队将池互通、对手不可见。"""

    def __init__(self, seed=17, pool_size=40, boxes_per_seat=5):
        self.rng = random.Random(seed)
        self.pool_size = min(pool_size, len(POOL))
        self.pool = self.rng.sample(list(POOL), self.pool_size)
        self.unused = list(self.pool)
        self.boxes = {seat: [] for seat in SEATS}
        self.refreshed = {seat: [False] * boxes_per_seat for seat in SEATS}
        self.picks = {}
        for seat in SEATS:
            picked = self.rng.sample(self.unused, boxes_per_seat)
            for gid in picked:
                self.unused.remove(gid)
            self.boxes[seat] = picked

    def teammate(self, seat):
        team = TEAM_OF.get(seat)
        return next((other for other in SEATS
                     if other != seat and TEAM_OF.get(other) == team), None)

    def team_seats(self, seat):
        team = TEAM_OF.get(seat)
        return [other for other in SEATS if TEAM_OF.get(other) == team]

    def visible_boxes(self, seat):
        """自己与队友的将框；对手的绝不返回。"""
        return {owner: list(self.boxes[owner]) for owner in self.team_seats(seat)}

    def refresh(self, seat, index):
        if index < 0 or index >= len(self.boxes[seat]):
            return False
        if self.refreshed[seat][index] or not self.unused:
            return False
        old = self.boxes[seat][index]
        new = self.rng.choice(self.unused)
        self.unused.remove(new)
        self.boxes[seat][index] = new
        self.unused.append(old)
        self.refreshed[seat][index] = True
        return True

    def options(self, seat):
        """当前可选：自己+队友将框；跳过已被选走的将。"""
        mate = self.teammate(seat)
        mate_general = self.picks.get(mate) if mate else None
        rows = []
        for owner in self.team_seats(seat):
            for index, gid in enumerate(self.boxes[owner]):
                if gid in self.picks.values():
                    continue
                score = seat_score(gid, seat, mate_general)
                mate_score = 0.0
                if mate:
                    mate_score = seat_score(gid, mate, self.picks.get(seat))
                # 如果这张将明显更适合还没选的队友，不要抢
                penalty = max(0.0, mate_score - score) * WEIGHTS['left_for_teammate']
                rows.append({'id': gid, 'name': (POOL.get(gid) or {}).get('name') or gid,
                             'owner': owner, 'index': index,
                             'score': round(score - penalty, 2),
                             'raw_score': score, 'mate_score': mate_score})
        rows.sort(key=lambda item: -item['score'])
        return rows

    def auto_refresh(self, seat, threshold=9.5):
        """最高分太低时，刷自己一个最差的框（每框一次）。"""
        options = self.options(seat)
        if options and options[0]['raw_score'] >= threshold:
            return None
        own = [index for index in range(len(self.boxes[seat]))
               if not self.refreshed[seat][index]]
        if not own:
            return None
        worst = min(own, key=lambda index: seat_score(self.boxes[seat][index], seat))
        before = self.boxes[seat][worst]
        if self.refresh(seat, worst):
            return {'seat': seat, 'index': worst, 'old': before,
                    'new': self.boxes[seat][worst]}
        return None

    def lock(self, seat, gid):
        """谁先点是谁的：锁定后从所有人的将框移除；已被锁定的不能再选。"""
        if gid in self.picks.values():
            return False
        if not any(gid in self.boxes[owner] for owner in self.team_seats(seat)):
            return False
        for owner in SEATS:
            if gid in self.boxes[owner]:
                self.boxes[owner].remove(gid)
        self.picks[seat] = gid
        return True

    def auto_lock(self, seat, threshold=9.5):
        """刷新（如需要）后锁评分最高的；被抢先就换下一个。"""
        refreshed = self.auto_refresh(seat, threshold)
        for chosen in self.options(seat):
            if self.lock(seat, chosen['id']):
                return {'seat': seat, 'refresh': refreshed, 'locked': chosen['id'],
                        'score': chosen['raw_score']}
        return {'seat': seat, 'refresh': refreshed, 'locked': None}

    def simulate(self, threshold=9.5):
        """没有选将顺序：随机“点击先后”，谁先点谁锁定。"""
        reaction = {seat: self.rng.random() for seat in SEATS}
        results = []
        for seat in sorted(SEATS, key=lambda item: reaction[item]):
            results.append(self.auto_lock(seat, threshold))
        return results


FACTOR_NAMES = {
    'survival': '生存', 'offense': '输出', 'card': '牌差', 'control': '控制',
    'tempo': '节奏', 'support': '辅助', 'pindian': '拼点', 'scaling': '成长',
    'reliability': '可靠性', 'cost': '费用', 'consistency': '触发稳定', 'drawback': '负面', 'combo': '连招', 'strength': '强度', 'deck': '牌堆', 'strategy': '谋略', 'blood': '卖血', 'seat_swap': '换位', 'kill': '斩杀', 'disruption': '干扰', 'direct': '直伤', 'hp_loss': '流失', 'phase_control': '阶段', 'hand_pressure': '手牌压制', 'units': '牌值',
}


def general_report(gid, seat='P1'):
    """输出一个武将的优势、痛点和触发难度。"""
    data = profile(gid)
    factors = score_factors(data)
    ease = trigger_ease(data)
    strengths = sorted(((FACTOR_NAMES[key], value) for key, value in factors.items()
                        if key not in ('cost', 'drawback') and value >= 0.8),
                       key=lambda item: -item[1])[:4]
    weaknesses = []
    if ease < 0.6:
        weaknesses.append('触发条件苛刻')
    if data['hp'] <= 3 and data['roles']['defense'] == 0:
        weaknesses.append('脆皮')
    if data['metrics']['cost'] >= 2:
        weaknesses.append('费用高')
    if data['meta']['limited']:
        weaknesses.append('限定技，一次性')
    if data['metrics']['scaling'] and not data['roles']['defense']:
        weaknesses.append('慢热')
    if data['roles']['support'] and not data['roles']['attack']:
        weaknesses.append('缺输出')
    if data['roles']['attack'] and not data['roles']['defense'] and data['hp'] <= 3:
        weaknesses.append('攻强守弱')
    if data['drawback'] >= 1:
        weaknesses.append('有负面技能/资源冲突')
    if data['conflict']:
        weaknesses.append('标记资源被多个技能争抢')
    if data['metrics']['range_reach'] == 1:
        weaknesses.append('一号位无距离，只能打相邻二号位')
    if data['metrics']['pindian']:
        weaknesses.append('拼点怕对手留K/高点')
    if data['metrics']['damage_taken']:
        weaknesses.append('需要受伤才能触发')
    if data['metrics']['judge_trigger']:
        weaknesses.append('依赖判定结果')
    if data['peach_dependency']:
        weaknesses.append('依赖桃/回复维持触发')
    return {'general': (POOL.get(gid) or {}).get('name') or gid,
            'seat': seat, 'score': seat_score(gid, seat),
            'trigger_ease': round(ease, 2),
            'trigger_events': data['trigger_events'],
            'strengths': [{'name': name, 'value': round(value, 2)} for name, value in strengths],
            'weaknesses': weaknesses,
            'factors': {FACTOR_NAMES[key]: round(value, 2) for key, value in factors.items()}}


@lru_cache(maxsize=None)
def seat_winrate_anchors(seat):
    """用当前将池分布定标：中位分≈50%，前五均分≈70%。"""
    values = sorted((seat_score(gid, seat) for gid in POOL), reverse=True)
    median = statistics.median(values)
    top5 = statistics.mean(values[:5])
    return median, top5


def estimated_winrate(score, seat):
    median, top5 = seat_winrate_anchors(seat)
    slope = 20.0 / max(1.0, top5 - median)
    return round(max(30.0, min(75.0, 50.0 + (score - median) * slope)), 1)


def all_seat_scores(gid):
    """同一个武将在四个位置的分数与因子。"""
    return {seat: {'score': seat_score(gid, seat),
                   'winrate': estimated_winrate(seat_score(gid, seat), seat),
                   'trigger_ease': round(trigger_ease(profile(gid)), 2),
                   'factors': {FACTOR_NAMES[key]: round(value, 2)
                               for key, value in score_factors(profile(gid)).items()}}
            for seat in SEATS}


def export_scores(out_dir=None, top=15):
    """导出 351 将 × 4 位置评分表（CSV + Markdown），新武将加入后重跑即可。"""
    import csv
    import time
    out_dir = Path(out_dir) if out_dir else ROOT / '输出报告'
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d_%H%M%S')
    csv_path = out_dir / f'武将位置评分_{stamp}.csv'
    md_path = out_dir / f'武将位置评分_{stamp}.md'
    factor_keys = list(FACTOR_NAMES.values())
    with csv_path.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['武将', 'id', '位置', '分数', '估算胜率%', '触发难度'] + factor_keys)
        for gid, row in POOL.items():
            for seat in SEATS:
                data = profile(gid)
                factors = score_factors(data)
                score = seat_score(gid, seat)
                writer.writerow([row.get('name') or gid, gid, seat,
                                 score, estimated_winrate(score, seat),
                                 round(trigger_ease(data), 2)] +
                                [round(factors.get(key, 0.0), 2)
                                 for key in FACTOR_NAMES if key in factors])
    lines = [f'# 武将位置评分（{len(POOL)} 将）', '',
             '| 位置 | 前 15 |', '|---|---|']
    for seat in SEATS:
        ranked = sorted(POOL, key=lambda gid: -seat_score(gid, seat))[:top]
        cells = []
        for rank, gid in enumerate(ranked, 1):
            score = seat_score(gid, seat)
            cells.append(f'{rank}. {POOL[gid].get("name") or gid} '
                         f'{score:.2f}（{estimated_winrate(score, seat)}%）')
        lines.append(f'| {seat}（{SEAT_ROLE[int(seat[1:])]}） | ' + '<br>'.join(cells) + ' |')
    lines += ['', f'CSV：`{csv_path.name}`']
    md_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return {'csv': str(csv_path), 'md': str(md_path), 'generals': len(POOL)}


def reload_pool(path):
    """换将池/加新武将：重新加载并清空缓存，评分自动重算。"""
    global POOL, POOL_FILE
    POOL_FILE = Path(path)
    POOL = load_pool()
    for func in (general_hp, runtime_meta, profile, seat_score):
        func.cache_clear()
    return len(POOL)


ANCHOR_FILE = ROOT / '规则资产' / '主流胜率_202611.json'


def load_anchors():
    data = json.loads(ANCHOR_FILE.read_text(encoding='utf-8-sig'))
    by_name = {}
    for gid, row in POOL.items():
        by_name.setdefault(row.get('name'), []).append(gid)
    tiers, missing = {}, []
    for tier, names in data['tiers'].items():
        ids = []
        for name in names:
            if name in by_name:
                ids.extend(by_name[name][:1])
            else:
                missing.append(name)
        tiers[tier] = ids
    listed = {gid for ids in tiers.values() for gid in ids}
    unranked = [POOL[gid].get('name') or gid for gid in POOL if gid not in listed]
    return {'source': data.get('source'), 'tiers': tiers, 'missing': missing,
            'listed_count': len(listed), 'unranked_count': len(unranked),
            'unranked': unranked}


def overall_score(gid):
    return round(sum(seat_score(gid, seat) for seat in SEATS) / len(SEATS), 2)


def compare_anchors():
    anchors = load_anchors()
    order = ['70', '60', '55', '50', '45', 'GG']
    rows = []
    for tier in order:
        ids = anchors['tiers'].get(tier, [])
        if not ids:
            continue
        values = [overall_score(gid) for gid in ids]
        rows.append({'tier': tier, 'count': len(ids),
                     'mean_score': round(sum(values) / len(values), 2),
                     'generals': [(POOL[gid].get('name'), overall_score(gid)) for gid in ids]})
    ranked = sorted(POOL, key=lambda gid: -overall_score(gid))
    listed_ids = [gid for ids in anchors['tiers'].values() for gid in ids]
    listed_names = {POOL[gid].get('name') for gid in listed_ids}
    ranked_listed = sorted(listed_ids, key=lambda gid: -overall_score(gid))
    top5 = [(POOL[gid].get('name'), POOL[gid].get('name') in listed_names) for gid in ranked[:5]]
    bottom5 = [(POOL[gid].get('name'), POOL[gid].get('name') in listed_names) for gid in ranked[-5:]]
    top5_listed = [POOL[gid].get('name') for gid in ranked_listed[:5]]
    bottom5_listed = [POOL[gid].get('name') for gid in ranked_listed[-5:]]
    return {'source': anchors['source'], 'missing': anchors['missing'],
            'listed_count': anchors['listed_count'], 'unranked_count': anchors['unranked_count'],
            'tiers': rows, 'our_top5': top5, 'our_bottom5': bottom5,
            'top5_listed': top5_listed, 'bottom5_listed': bottom5_listed,
            'top_overlap': len(set(top5_listed) & {POOL[gid].get('name') for gid in anchors['tiers'].get('70', [])})}


CALIB_FILE = ROOT / '规则资产' / '选将权重_校准.json'


def _load_calibrated():
    if not CALIB_FILE.exists():
        return
    try:
        data = json.loads(CALIB_FILE.read_text(encoding='utf-8-sig'))
    except Exception:
        return
    for key, value in (data.get('factor_weights') or {}).items():
        if key in FACTOR_WEIGHTS:
            FACTOR_WEIGHTS[key] = float(value)



def _tier_rank(tier):
    return {'70': 6, '60': 5, '55': 4, '50': 3, '45': 2, 'GG': 1}.get(tier, 0)


def _spearman(pairs):
    """pairs: [(score, tier_rank)] -> Spearman 相关系数。"""
    def ranks(values):
        order = sorted(range(len(values)), key=lambda index: values[index])
        result = [0.0] * len(values)
        index = 0
        while index < len(order):
            end = index
            while end + 1 < len(order) and values[order[end + 1]] == values[order[index]]:
                end += 1
            rank = (index + end) / 2.0 + 1
            for position in range(index, end + 1):
                result[order[position]] = rank
            index = end + 1
        return result
    scores = ranks([pair[0] for pair in pairs])
    tiers = ranks([pair[1] for pair in pairs])
    n = len(pairs)
    mean_s = sum(scores) / n
    mean_t = sum(tiers) / n
    cov = sum((scores[i] - mean_s) * (tiers[i] - mean_t) for i in range(n))
    var_s = sum((value - mean_s) ** 2 for value in scores) ** 0.5
    var_t = sum((value - mean_t) ** 2 for value in tiers) ** 0.5
    return cov / (var_s * var_t) if var_s and var_t else 0.0


def _anchor_pairs():
    anchors = load_anchors()
    pairs = []
    for tier, ids in anchors['tiers'].items():
        rank = _tier_rank(tier)
        for gid in ids:
            pairs.append((overall_score(gid), rank))
    return pairs


def calibrate(iterations=600, seed=17):
    """按主流梯队做随机权重搜索，输出校准权重。"""
    import random
    rng = random.Random(seed)
    base = dict(FACTOR_WEIGHTS)
    keys = [key for key in base if key not in ('cost', 'drawback')]

    def evaluate():
        pairs = _anchor_pairs()
        rho = _spearman(pairs)
        # 梯队均值必须单调：70 > 60 > 55 > 50 > 45 > GG
        anchors = load_anchors()
        means = {}
        for tier, ids in anchors['tiers'].items():
            if ids:
                means[tier] = sum(overall_score(gid) for gid in ids) / len(ids)
        order = ['70', '60', '55', '50', '45', 'GG']
        inversions = 0
        for left, right in zip(order, order[1:]):
            if left in means and right in means and means[left] < means[right]:
                inversions += 1
        ranked = sorted(POOL, key=lambda gid: -overall_score(gid))
        top5 = {POOL[gid].get('name') for gid in ranked[:5]}
        bottom5 = {POOL[gid].get('name') for gid in ranked[-5:]}
        top_names = {POOL[gid].get('name') for gid in anchors['tiers'].get('70', [])}
        gg_names = {POOL[gid].get('name') for gid in anchors['tiers'].get('GG', [])}
        overlap = len(top5 & top_names)
        bottom_overlap = len(bottom5 & gg_names)
        return (rho - inversions * 0.15 + overlap * 0.15 + bottom_overlap * 0.08,
                rho, inversions, overlap, means)

    best = (evaluate(), dict(base))
    for _ in range(iterations):
        trial = {}
        for key in keys:
            trial[key] = max(0.05, base[key] * rng.uniform(0.55, 1.45))
        trial['cost'] = base['cost']
        trial['drawback'] = base['drawback']
        FACTOR_WEIGHTS.update(trial)
        seat_score.cache_clear()
        result = evaluate()
        if result[0] > best[0][0]:
            best = (result, dict(trial))
    FACTOR_WEIGHTS.update(best[1])
    seat_score.cache_clear()
    CALIB_FILE.write_text(json.dumps({'factor_weights': best[1], 'score': best[0][0],
                                      'spearman': best[0][1], 'inversions': best[0][2],
                                      'top_overlap': best[0][3],
                                      'tier_means': best[0][4]},
                                     ensure_ascii=False, indent=2), encoding='utf-8')
    return {'score': best[0][0], 'spearman': best[0][1], 'inversions': best[0][2],
            'top_overlap': best[0][3], 'tier_means': best[0][4], 'weights': best[1]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=17)
    ap.add_argument('--seat', default='P1')
    ap.add_argument('--threshold', type=float, default=13.0)
    ap.add_argument('--runs', type=int, default=1, help='模拟多少次选将')
    ap.add_argument('--profile', help='查看单个武将的优势/痛点')
    ap.add_argument('--general', help='查看单个武将四个位置的评分')
    ap.add_argument('--export', action='store_true', help='导出全部武将×四位置评分')
    ap.add_argument('--pool-file', help='换将池/新武将文件（默认 规则资产/小程序武将池.json）')
    ap.add_argument('--top', type=int, default=15)
    ap.add_argument('--compare', action='store_true', help='和主流胜率锚点对比（只核对，不参与评分）')
    args = ap.parse_args()
    if args.pool_file:
        count = reload_pool(args.pool_file)
        print(json.dumps({'pool_file': args.pool_file, 'generals': count}, ensure_ascii=False))
    if args.general:
        gid = args.general
        if gid not in POOL:
            gid = next((key for key, row in POOL.items() if row.get('name') == args.general), None)
        if not gid:
            raise SystemExit(f'找不到武将：{args.general}')
        print(json.dumps({'general': (POOL.get(gid) or {}).get('name') or gid,
                          'seats': all_seat_scores(gid)}, ensure_ascii=False, indent=2))
        return
    if args.compare:
        print(json.dumps(compare_anchors(), ensure_ascii=False, indent=2))
        return
    if args.export:
        print(json.dumps(export_scores(top=args.top), ensure_ascii=False))
        return
    if args.profile:
        gid = args.profile
        if gid not in POOL:
            gid = next((key for key, row in POOL.items() if row.get('name') == args.profile), None)
        if not gid:
            raise SystemExit(f'找不到武将：{args.profile}')
        print(json.dumps(general_report(gid, args.seat), ensure_ascii=False, indent=2))
        return
    if args.runs <= 1:
        draft = DraftSession(seed=args.seed)
        seat = args.seat
        print('选将视角（只显示自己与队友，不显示对手）：')
        print(json.dumps(draft.visible_boxes(seat), ensure_ascii=False, indent=1))
        print('当前推荐：')
        print(json.dumps(draft.options(seat)[:3], ensure_ascii=False, indent=1))
        turns = draft.simulate(threshold=args.threshold)
        print('锁定过程（没有固定顺序，谁先点谁拿）：')
        print(json.dumps(turns, ensure_ascii=False, indent=1))
        print('最终公开：')
        print(json.dumps({seat: draft.picks.get(seat) for seat in SEATS}, ensure_ascii=False, indent=1))
        return

    import time
    from collections import Counter
    runs = []
    pick_counter = {seat: Counter() for seat in SEATS}
    score_sum = {seat: 0.0 for seat in SEATS}
    first_counter = Counter()
    refresh_total = 0
    missing = 0
    for run in range(args.runs):
        draft = DraftSession(seed=args.seed + run)
        turns = draft.simulate(threshold=args.threshold)
        order = [turn['seat'] for turn in turns]
        row = {'run': run + 1, 'first': order[0] if order else None,
               'picks': {}, 'scores': {}, 'refreshes': sum(1 for turn in turns if turn['refresh'])}
        refresh_total += row['refreshes']
        if order:
            first_counter[order[0]] += 1
        for turn in turns:
            seat = turn['seat']
            gid = turn['locked']
            if not gid:
                missing += 1
                row['picks'][seat] = None
                continue
            name = (POOL.get(gid) or {}).get('name') or gid
            row['picks'][seat] = name
            row['scores'][seat] = turn['score']
            pick_counter[seat][name] += 1
            score_sum[seat] += turn['score']
        runs.append(row)

    lines = [f'# 选将模拟 {args.runs} 次', '',
             '- 351 将池、40 将不重复、每人 5 框、每框可刷 1 次、同队将池互通',
             '- 没有固定选将顺序：随机点击先后，谁先点谁锁定',
             '- 选将时看不到对手', '',
             '## 汇总', '',
             '| 座位 | 第一个锁定次数 | 平均评分 | 最常选（次数） |',
             '|---|---|---|---|']
    for seat in SEATS:
        top = pick_counter[seat].most_common(5)
        avg = score_sum[seat] / max(1, args.runs)
        lines.append(f'| {seat} | {first_counter[seat]} | {avg:.2f} | ' +
                     '、'.join(f'{name}({count})' for name, count in top) + ' |')
    lines += ['', f'- 总刷新次数：{refresh_total}', f'- 未锁定成功：{missing}', '',
              '## 每次结果', '',
              '| # | 先锁 | P1 | P2 | P3 | P4 | 刷新 |',
              '|---|---|---|---|---|---|---|']
    for row in runs:
        lines.append('| {run} | {first} | {p1} | {p2} | {p3} | {p4} | {refresh} |'.format(
            run=row['run'], first=row['first'],
            p1=row['picks'].get('P1'), p2=row['picks'].get('P2'),
            p3=row['picks'].get('P3'), p4=row['picks'].get('P4'),
            refresh=row['refreshes']))
    report = ROOT / '输出报告' / f'选将模拟_{args.runs}次_{time.strftime("%Y%m%d_%H%M%S")}.md'
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'runs': args.runs, 'report': str(report),
                      'first': dict(first_counter), 'refreshes': refresh_total,
                      'missing': missing}, ensure_ascii=False))
    for row in runs[:10]:
        print(row)


if __name__ == '__main__':
    main()
