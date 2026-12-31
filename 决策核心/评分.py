# -*- coding: utf-8 -*-
"""纯算法选将/评分核心（重建版）。

设计原则（按用户 2026-12-12 口径）：
1. 每个武将的每个技能单独分析，不用现成的“武将总分表”。
2. 技能特征优先读结构化 IR（`规则资产/技能IR_结构化.json`）；
   IR effects 为空时用技能原文兜底，并标记 `source=TEXT`。
3. 每个技能产出：进攻 / 干扰控制 / 辅助 / 资源 / 生存 / 节奏 / 费用 / 关键牌。
4. 武将总分 = (进攻×干扰系数 + 辅助×干扰系数) × 位置系数；
   干扰系数暂定 `1 + k×干扰控制`（k 可配置；字面相乘会把 192/351 的武将算成 0）。
5. 选将“双强优先”：组合分 = 两人总分之和；联动只在分差 ≤ margin 时做 tie-break。

说明：位置系数与干扰系数尚未由用户定稿，全部集中在 `配置.py`，方便改一处重算。
"""
from __future__ import annotations

import json
import re
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IR_FILE = ROOT / '规则资产' / '技能IR_结构化.json'
RUNTIME_INDEX = ROOT / '武将建模' / '运行角色索引.json'

# ---------------------------------------------------------------- 配置
# 单个效果 -> 各维度权重（1 个效果点 = 若干维度分）
EFFECT_COMPONENTS = {
    'DAMAGE':         {'offense': 1.00},
    'DAMAGE_RECEIVED': {'offense': 0.60, 'control': 0.20},
    'DAMAGE_BOOST':   {'offense': 0.80, 'support': 0.40},
    'MULTI_STRIKE':   {'offense': 1.20, 'control': 0.30},
    'STRIKE_LIMIT':   {'offense': 1.50, 'control': 0.20},
    'STRIKE_REPEAT':  {'offense': 1.20, 'control': 0.20},
    'EXTRA_TARGET':   {'offense': 0.90, 'control': 0.20},
    'AOE':            {'offense': 1.20, 'control': 0.30},
    'CONVERT':        {'offense': 0.80},
    'DISTANCE':       {'offense': 0.30, 'control': 0.20},
    'EXTRA_PHASE':    {'tempo': 1.00, 'offense': 0.30, 'support': 0.40},
    'EXTRA_TURN':     {'support': 1.20, 'tempo': 1.00},
    'ALLY_DRAW':      {'support': 0.80},
    'PROTECT':        {'support': 0.50, 'survive': 0.60},
    'INVALIDATE_RESPONSE': {'offense': 0.50, 'control': 0.30},
    'MULTI_RESOLVE':  {'offense': 1.50},
    'WINE':           {'offense': 0.30, 'support': 0.40},
    'COST_SKIP':      {'cost': 0.80},
    'CONDITION':      {},
    'DISCARD':        {'control': 0.90},
    'STEAL':          {'control': 1.00},
    'CONTROL_SKIP':   {'control': 1.00},
    'CONTROL_FLIP':   {'control': 1.00},
    'RESTRICT':       {'control': 0.90},
    'CANCEL_TARGET':  {'control': 0.80},
    'JUDGE_MODIFY':   {'control': 0.80},
    'RETARGET':       {'control': -0.40},
    'SWAP':           {'control': 0.80},
    'DECLARE':        {'control': 0.30},
    'TRANSFER_TARGET': {'control': 0.50},
    'TRANSFER_DAMAGE': {'offense': 0.50},
    'LINK':           {'control': 0.50, 'offense': 0.20},
    'HEAL':           {'support': 1.00, 'survive': 0.50},
    'GIVE':           {'support': 0.80},
    'SKILL_GRANT':    {'support': 0.90},
    'SKILL_UPGRADE':  {'support': 0.70},
    'DAMAGE_PREVENT': {'support': 0.50, 'survive': 0.80},
    'IMMUNE':         {'survive': 0.80},
    'RECOVER':        {'support': 0.70, 'survive': 0.50},
    'DRAW':           {'resource': 1.00},
    'GAIN':           {'resource': 0.80, 'support': 0.10},
    'MARK':           {'resource': 0.50},
    'PEEK':           {'resource': 0.30},
    'RECORD':         {'resource': 0.20},
    'RECAST':         {'resource': 0.20},
    'EQUIP_AS':       {'resource': 0.40},
    'EQUIP_USE':      {'offense': 0.40, 'survive': 0.40},
    'RESOURCE':       {'resource': 0.40},
    'HP_LOSE':        {'cost': 1.00},
    'HP_MAX':         {'survive': 0.80},
    'HAND_LIMIT':     {'resource': 0.20},
}

TIMING_WEIGHT = {
    'EVENT.PASSIVE': 1.00, 'EVENT.PHASE_START': 0.90, 'EVENT.PHASE_END': 0.80,
    'EVENT.TURN_START': 0.70, 'EVENT.TURN_END': 0.70, 'EVENT.DAMAGE_TAKEN': 0.80,
    'EVENT.DAMAGE_DEAL': 0.80, 'EVENT.CARD_USE': 0.85, 'EVENT.CARD_TARGET_SELECT': 0.85,
    'EVENT.CARD_TARGETED': 0.75, 'EVENT.CARD_DISCARD': 0.70, 'EVENT.CARD_DRAW': 0.70,
    'EVENT.CARD_GAIN': 0.70, 'EVENT.CARD_LOSE': 0.70, 'EVENT.CARD_RESPOND': 0.75,
    'EVENT.JUDGE_POINT': 0.60, 'EVENT.JUDGE_RESULT': 0.65, 'EVENT.DYING': 0.45,
    'EVENT.DEATH': 0.35, 'EVENT.HP_CHANGE': 0.60, 'EVENT.SKILL_USE': 0.70,
    'EVENT.EQUIP_LOSE': 0.50, 'EVENT.TURN_OTHER': 0.65,
}
LIMIT_WEIGHT = {
    'LIMIT.ONCE_PER_PHASE': 1.00, 'LIMIT.ONCE_PER_TURN': 0.90,
    'LIMIT.ONCE_PER_ROUND': 0.65, 'LIMIT.ONCE_PER_GAME': 0.30,
    'LIMIT.UNLIMITED': 1.20, 'LIMIT.NONE': 1.00,
}

# 干扰系数：baseline = 1 + k×干扰控制；literal = 按字面 (进攻×干扰 + 辅助×干扰)。
# 字面模式会把 control=0 的武将算成 0（旧能力表里 192/351），默认 baseline。
CONTROL_MODE = 'baseline'
CONTROL_K = 0.20
CONTROL_CAP = 4.0

# v3：分轴加权 + 干扰做乘数；资源/生存/节奏不再冒充辅助。
AXIS_WEIGHTS = {
    'offense': 1.00, 'support': 0.55, 'resource': 0.30,
    'survive': 0.30, 'tempo': 0.20, 'bonus': 1.00, 'cost': -0.30,
}
# 位置系数：四座。暂未定稿，默认全 1.0，集中在配置里。
POSITION_COEFF = {1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0}
# 双强优先：联动只在两侧总分差 ≤ margin（视为同分）时参与 tie-break
SYNERGY_MARGIN = 0.01

CN_NUM = {'一': 1, '两': 2, '二': 2, '三': 3, '四': 4, '五': 5,
          '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}


def _amount(value):
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or '').strip()
    if text in ('X', 'Y', 'Z'):
        return 2.0
    if text in CN_NUM:
        return float(CN_NUM[text])
    match = re.fullmatch(r'([XYZ])([+\-])(\d+)', text)
    if match:
        return 2.0 + (1 if match.group(2) == '+' else -1) * int(match.group(3))
    try:
        return float(text)
    except ValueError:
        return 1.0


# ---------------------------------------------------------------- 数据
@lru_cache(maxsize=1)
def _ir_rows():
    return json.loads(IR_FILE.read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def _by_general():
    out = OrderedDict()
    for row in _ir_rows():
        out.setdefault(row['general'], []).append(row)
    return out


# ---------------------------------------------------------------- 用户梯队先验
TIER_FILE = ROOT / '规则资产' / '选将_梯队_用户.json'
TIER_BONUS = {1: 100.0, 2: 60.0, 3: 30.0, 4: 10.0, 5: 0.0}


@lru_cache(maxsize=1)
def _tier_map():
    try:
        data = json.loads(TIER_FILE.read_text(encoding='utf-8'))
    except Exception:
        return {}
    mapping = {}
    for tier, names in (data.get('tiers') or {}).items():
        for name in names:
            mapping[name] = int(tier)
    return mapping


def tier_of(name):
    return _tier_map().get(name, 5)


def tier_bonus(name):
    return TIER_BONUS.get(tier_of(name), 0.0)


# ---------------------------------------------------------------- 用户连招
COMBO_FILE = ROOT / '规则资产' / '选将_连招_用户.json'


@lru_cache(maxsize=1)
def _combo_rows():
    try:
        data = json.loads(COMBO_FILE.read_text(encoding='utf-8'))
    except Exception:
        return ()
    return tuple(data.get('combos') or ())


def combo_bonus_pair(left, right):
    """两人连招加成：用户固定条目 + 通用推导，取较大值。"""
    pair = {left, right}
    manual = 0.0
    reasons = []
    for row in _combo_rows():
        if set(row.get('generals') or ()) == pair:
            manual += float(row.get('bonus') or 0.0)
            reasons.append(str(row.get('name') or row.get('id') or '连招'))
    generic = 0.0
    left_profile = general_profile(left)
    right_profile = general_profile(right)
    if left_profile is not None and right_profile is not None:
        generic, generic_reasons = generic_combo_bonus(
            tags_of(left_profile), tags_of(right_profile))
        if generic > manual:
            reasons = generic_reasons
    return round(max(manual, generic), 3), reasons


def general_names():
    return list(_by_general())


# ---------------------------------------------------------------- 文本兜底
_TEXT_PATTERNS = [
    ('DAMAGE', re.compile(r'造成\s*([一二两三四五六七八九十X\d]+)\s*点(?:火焰|雷电|雷|火)?伤害')),
    ('DAMAGE_RECEIVED', re.compile(r'受到\s*([一二两三四五六七八九十X\d]+)\s*点(?:火焰|雷电|雷|火)?伤害')),
    ('DRAW', re.compile(r'摸\s*([一二两三四五六七八九十X\d]+)\s*张')),
    ('DRAW', re.compile(r'摸\s*等量(?:的)?牌')),
    ('HEAL', re.compile(r'回复\s*([一二两三四五六七八九十X\d]+)\s*点体力')),
    ('DISCARD', re.compile(r'弃置(?:其|一名角色|目标角色|该角色|至多[^。；]{0,6})[^。；]{0,12}?'
                           r'([一二两三四五六七八九十X\d]+)?\s*张?(?:手牌|牌)')),
    ('STEAL', re.compile(r'获得(?:其|一名角色|目标角色|该角色)[^。；]{0,12}?牌')),
    ('GIVE', re.compile(r'交给')),
    ('JUDGE_MODIFY', re.compile(r'改判|替换[^。；]{0,6}判定|判定牌生效前')),
    ('CONTROL_FLIP', re.compile(r'翻面')),
    ('CONTROL_SKIP', re.compile(r'跳过[^。；]{0,6}阶段')),
    ('MARK', re.compile(r'标记')),
    ('HP_LOSE', re.compile(r'失去\s*([一二两三四五六七八九十X\d]+)\s*点体力')),
    ('EXTRA_TURN', re.compile(r'额外的回合|额外的一个回合')),
    ('ALLY_DRAW', re.compile(r'(?:令其|该角色|令一名角色|令[^。；]{0,6}角色)摸')),
    ('PROTECT', re.compile(r'转移给')),
    ('INVALIDATE_RESPONSE', re.compile(r'下一张牌无效|不能使用【闪】|不能使用闪')),
    ('MULTI_RESOLVE', re.compile(r'额外结算')),
    ('DISTANCE', re.compile(r'无距离')),
    ('STRIKE_LIMIT', re.compile(r'无次数|不计入次数')),
    ('EXTRA_TARGET', re.compile(r'额外目标')),
]
_CONVERT = re.compile(r'当【([^】]+)】使用|视为使用(?:一张)?【([^】]+)】')
_CARD_TOKEN = re.compile(r'【([^】]+)】')


def text_effects(raw):
    """技能原文兜底：只抽可判定的效果，全部标 source=TEXT。"""
    effects = []
    for kind, pattern in _TEXT_PATTERNS:
        for match in pattern.finditer(raw or ''):
            amount = None
            for group in match.groups():
                if group:
                    amount = _amount(group)
                    break
            effects.append({'type': kind, 'amount': amount, 'text': match.group(0)})
    for match in _CONVERT.finditer(raw or ''):
        effects.append({'type': 'CONVERT', 'card': match.group(1) or match.group(2),
                        'text': match.group(0)})
    return effects


def _augment(effects, raw):
    """IR 有 effects 时，用原文补“IR 漏掉的类型”，避免孙权/夏侯惇这类技能缺项。"""
    have = {effect.get('type') for effect in effects}
    added = [effect for effect in text_effects(raw)
             if effect.get('type') not in have]
    return list(effects) + added, added


@lru_cache(maxsize=1)
def _card_whitelist():
    path = ROOT / '卡牌数据' / 'golden_2v2.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    return {row['display_name'] for row in data.get('cards') or ()
            if row.get('display_name')}


_TYPE_TOKENS = ['基本牌', '锦囊牌', '装备牌', '非装备牌', '黑色', '红色',
                '方块', '梅花', '红桃', '黑桃', '手牌', '装备区', '判定牌', '牌堆顶']


def card_types(entry):
    raw = entry.get('raw') or ''
    found = [token for token in _TYPE_TOKENS if token in raw]
    if '非装备牌' in found and '装备牌' in found:
        found.remove('装备牌')
    return found


def key_cards(entry):
    names = _card_whitelist()
    cards = set()
    groups = [entry.get('effects') or ()]
    groups += [option.get('effects') or () for option in entry.get('options') or ()]
    for effects in groups:
        for effect in effects:
            card = effect.get('card')
            if card in names:
                cards.add(card)
    for match in _CARD_TOKEN.finditer(entry.get('raw') or ''):
        token = match.group(1)
        if token in names:
            cards.add(token)
    return sorted(cards)


# ---------------------------------------------------------------- 技能评分
def _zero_components():
    return {'offense': 0.0, 'control': 0.0, 'support': 0.0,
            'resource': 0.0, 'survive': 0.0, 'tempo': 0.0, 'cost': 0.0}


_SCALED = {'DAMAGE', 'DRAW', 'HEAL', 'DISCARD', 'GAIN', 'STEAL', 'GIVE',
           'STRIKE_REPEAT', 'EXTRA_TARGET', 'DAMAGE_BOOST', 'MULTI_STRIKE',
           'HP_LOSE', 'HP_MAX'}

MECHANICS = {
    'DAMAGE': '伤害', 'DAMAGE_RECEIVED': '受伤反伤', 'DAMAGE_BOOST': '加伤', 'MULTI_STRIKE': '多刀/额外目标',
    'STRIKE_LIMIT': '杀无次数', 'STRIKE_REPEAT': '连续出杀', 'EXTRA_TARGET': '额外目标',
    'CONVERT': '转化', 'DISTANCE': '距离', 'DISCARD': '弃牌干扰', 'STEAL': '抢牌',
    'CONTROL_SKIP': '跳阶段', 'CONTROL_FLIP': '翻面', 'RESTRICT': '限制',
    'CANCEL_TARGET': '无效', 'JUDGE_MODIFY': '改判', 'SWAP': '交换', 'LINK': '铁索',
    'HEAL': '回复', 'GIVE': '给牌', 'SKILL_GRANT': '授予技能', 'SKILL_UPGRADE': '升级技能',
    'DAMAGE_PREVENT': '防伤', 'IMMUNE': '免疫', 'DRAW': '摸牌', 'GAIN': '获得牌',
    'MARK': '标记', 'RECORD': '记录', 'PEEK': '看牌', 'EXTRA_PHASE': '额外出牌阶段',
    'HP_LOSE': '失去体力', 'HP_MAX': '体力上限', 'HAND_LIMIT': '手牌上限',
    'RECAST': '重铸', 'EQUIP_AS': '装备', 'EQUIP_USE': '使用装备', 'RESOURCE': '资源',
    'RETARGET': '转移目标', 'TRANSFER_TARGET': '转移目标', 'TRANSFER_DAMAGE': '转移伤害',
    'DECLARE': '声明', 'AOE': 'AOE', 'RECOVER': '回复',
    'DAMAGE_BOOST_ENEMY': '加伤', 'FORCE_HIT': '强中',
    'EXTRA_TURN': '额外回合', 'ALLY_DRAW': '队友摸牌', 'PROTECT': '保护/转移',
    'INVALIDATE_RESPONSE': '无效响应', 'MULTI_RESOLVE': '额外结算',
    'WINE': '酒', 'COST_SKIP': '跳过阶段', 'CONDITION': '条件',
}

# 语境覆盖：同一个 IR 效果在不同文本里可能是“抢对手”而不是“给队友”。
CONTEXT_COMPONENTS = {
    'STEAL': {'control': 1.00},
    'DAMAGE_BOOST_ENEMY': {'offense': 1.00},
    'FORCE_HIT': {'offense': 0.70, 'control': 0.30},
}

# 变量 X/Y/Z 的期望值（2v2 视角；可按需校准）
VARIABLE_EXPECT = {
    '体力值': 3.5, '手牌数': 2.5, '角色数': 3.0, '其他角色数': 3.0,
    '已损失体力': 1.5, '距离': 2.0, '攻击范围': 2.0, '标记数': 2.0,
}


def _resolve_amount(effect, text):
    """把 amount / X / 等量 / 任意张 解析成可比较的数值。"""
    raw = effect.get('amount')
    if isinstance(raw, (int, float)):
        return float(raw)
    token = str(raw or '').strip()
    text = text or ''
    if token in ('X', 'Y', 'Z'):
        match = re.search(token + r'为([^）)]{1,20})', text)
        if match:
            for key, value in VARIABLE_EXPECT.items():
                if key in match.group(1):
                    return value
        return 2.0
    if token in ('等量', '任意张', '任意', 'X张', '至多X张'):
        return 2.5
    if not token or token == 'None':
        match = re.search(r'[XYZ]为其([^）)]{1,12})', text)
        if match:
            for key, value in VARIABLE_EXPECT.items():
                if key in match.group(1):
                    return value
        if '任意张' in text or '等量' in text:
            return 2.5
        return 1.0
    return _amount(raw)


def _context_kind(effect, text, skill_raw=''):
    """按技能/分支原文修正效果语义（优先于 IR 的粗类型）。"""
    kind = effect.get('type')
    text = text or ''
    skill_raw = skill_raw or text
    if kind == 'GIVE' and ('交给你' in text or '交给你一张' in text):
        return 'STEAL'
    if kind == 'GAIN' and ('获得其' in text or '获得其手牌' in text or
                          '获得其所有' in text):
        return 'STEAL'
    if kind == 'RECORD' and ('获得其手牌' in text or '获得其所有' in text):
        return 'STEAL'
    if kind == 'DAMAGE_BOOST' and ('受到伤害+1' in text or '受到的伤害+1' in text):
        return 'DAMAGE_BOOST_ENEMY'
    if kind == 'DISCARD' and ('弃置过' in text or '弃置过至少' in text):
        return 'CONDITION'
    if kind == 'DISCARD' and '使用【杀】' in skill_raw and any(
            token in text for token in ('扣置', '置于其武将牌',
                                        '不能使用【闪】', '不能使用闪', '不能响应')):
        return 'FORCE_HIT'
    if kind == 'DRAW' and any(token in skill_raw for token in
                              ('令其摸', '该角色摸', '令一名角色摸')):
        return 'ALLY_DRAW'
    if kind == 'TRANSFER_TARGET':
        return 'PROTECT'
    if kind == 'CONTROL_SKIP' and '额外的回合' in skill_raw:
        return 'COST_SKIP'
    if kind == 'CONVERT' and effect.get('card') == '酒':
        return 'WINE'
    if kind == 'STRIKE_REPEAT' and '额外结算' in text:
        return 'MULTI_RESOLVE'
    return kind


def _components(effects, weight, text='', prefer_effect_text=False, rows=None,
                skill_raw=''):
    comp = _zero_components()
    unknown = []
    seen = set()
    for effect in effects:
        raw_kind = effect.get('type')
        context = effect.get('text') if prefer_effect_text and effect.get('text') else text
        kind = _context_kind(effect, context, skill_raw or text)
        table = CONTEXT_COMPONENTS.get(kind) or EFFECT_COMPONENTS.get(kind)
        if table is None:
            if raw_kind:
                unknown.append(raw_kind)
            continue
        scale = _resolve_amount(effect, context)
        key = (kind, round(scale, 3))
        if key in seen:
            continue
        seen.add(key)
        contribution = {}
        for dim, value in table.items():
            contribution[dim] = round(value * scale * weight, 3)
            comp[dim] += value * scale * weight
        if rows is not None:
            rows.append({
                'type': kind,
                'raw_type': raw_kind,
                'raw_amount': effect.get('amount'),
                'resolved': round(scale, 3),
                'weight': round(weight, 3),
                'contribution': contribution,
            })
    return comp, unknown


def _option_value(comp):
    positive = sum(comp[key] for key in ('offense', 'control', 'support',
                                        'resource', 'survive', 'tempo'))
    return positive - 0.5 * comp['cost']


_MODE_RE = re.compile(r'(?:^|[；;。：:])\s*(平|仄|转韵)\s*[：:]')


def _split_modes(raw):
    """把「平：…；仄：…；转韵：…」拆成互斥模式。"""
    matches = list(_MODE_RE.finditer(raw or ''))
    if len(matches) < 2:
        return []
    rows = []
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        rows.append((match.group(1), (raw or '')[start:end].strip('；;。 ')))
    return rows


_OUT_EVENTS = {'EVENT.CARD_USE', 'EVENT.CARD_RESPOND', 'EVENT.CARD_TARGETED',
               'EVENT.DAMAGE_TAKEN', 'EVENT.DYING', 'EVENT.TURN_OTHER',
               'EVENT.CARD_DISCARD', 'EVENT.CARD_GAIN', 'EVENT.CARD_LOSE'}


def _effective_event(entry):
    """IR 时机有时把“回合结束后”当触发点；按原文修正。"""
    raw = entry.get('raw') or ''
    if '当你使用【杀】' in raw or '当你使用一张【杀】' in raw:
        return 'EVENT.CARD_USE'
    if '当你使用或打出' in raw:
        return 'EVENT.CARD_RESPOND'
    if '当你受到伤害' in raw or '你受到伤害后' in raw:
        return 'EVENT.DAMAGE_TAKEN'
    return (entry.get('timing') or {}).get('event')


def _scope(entry):
    """own_turn / out_of_turn / both。"""
    raw = entry.get('raw') or ''
    if '出牌阶段' in raw or '当你使用【杀】' in raw:
        return 'own_turn'
    if '当你使用或打出' in raw or '你受到伤害后' in raw or '其他角色' in raw:
        return 'out_of_turn'
    if '非装备牌' in raw and '使用' in raw:
        return 'both'
    event = _effective_event(entry)
    if event in _OUT_EVENTS:
        return 'out_of_turn'
    return 'any'


def _out_of_turn(entry):
    """回合外可触发：响应/受伤/他人回合，或“使用...结算结束后”。"""
    return _scope(entry) in ('out_of_turn', 'both')


def skill_profile(entry):
    raw = entry.get('raw') or ''
    base_effects = list(entry.get('effects') or ())
    options = list(entry.get('options') or ())
    modes = _split_modes(raw)
    source = 'IR'
    text_added = []
    if not base_effects and not options and not modes:
        base_effects = text_effects(raw)
        source = 'TEXT'
    elif not options and not modes:
        base_effects, text_added = _augment(base_effects, raw)
        if text_added:
            source = 'IR+TEXT'
    timing_event = _effective_event(entry)
    timing = TIMING_WEIGHT.get(timing_event, 0.80)
    limit = LIMIT_WEIGHT.get(((entry.get('limit') or {}).get('type')), 1.00)
    weight = timing * limit

    mode_rows = []
    chosen_mode = None
    if modes and not options:
        # 多模式技能（平/仄/转韵）互斥：按最优模式计入，不能全部相加。
        for label, text in modes:
            effects = text_effects(text)
            comp, _ = _components(effects, weight, text, skill_raw=raw)
            mode_rows.append({
                'id': label,
                'raw': text,
                'effects': effects,
                'mechanics': sorted({MECHANICS[k] for k in
                                     {_context_kind(effect, text, raw)
                                      for effect in effects}
                                     if k in MECHANICS}),
                'components': {k: round(v, 3) for k, v in comp.items()},
                'value': round(_option_value(comp), 3),
            })
        chosen_mode = max(mode_rows, key=lambda row: row['value'])
        base_effects = list(chosen_mode['effects'])
        source = 'TEXT+MODES'

    base_rows = []
    base_comp, unknown = _components(base_effects, weight, raw,
                                     prefer_effect_text=True, rows=base_rows,
                                     skill_raw=raw)
    branch_rows = []
    for option in options:
        option_raw = option.get('raw') or raw
        option_effects, option_added = _augment(
            list(option.get('effects') or ()), option_raw)
        if option_added and source == 'IR':
            source = 'IR+TEXT'
        option_rows = []
        comp, option_unknown = _components(option_effects, weight, option_raw,
                                           rows=option_rows, skill_raw=raw)
        unknown.extend(option_unknown)
        branch_rows.append({
            'id': option.get('id'),
            'raw': option_raw,
            'text_added': sorted({effect.get('type') for effect in option_added}),
            'effects': option_rows,
            'components': {k: round(v, 3) for k, v in comp.items()},
            'value': round(_option_value(comp), 3),
            'mechanics': sorted({MECHANICS[k] for k in
                                 {_context_kind(e, option_raw, raw)
                                  for e in option_effects}
                                 if k in MECHANICS}),
        })
    # 多分支技能按“每个维度取最优分支”计入，避免只取一条分支丢掉灵活性。
    comp = dict(base_comp)
    for dim in comp:
        values = [row['components'][dim] for row in branch_rows]
        if values:
            comp[dim] += max(0.0, max(values))
    chosen = max(branch_rows, key=lambda row: row['value']) if branch_rows else None
    mechanics = set()
    for effect in base_effects:
        mechanics.add(MECHANICS.get(_context_kind(effect, effect.get('text') or raw, raw)))
    for row in branch_rows:
        mechanics.update(row['mechanics'])
    mechanics.discard(None)
    return {
        'name': entry.get('skill'),
        'kind': entry.get('kind'),
        'timing': timing_event,
        'timing_ir': (entry.get('timing') or {}).get('event'),
        'limit': (entry.get('limit') or {}).get('type'),
        'source': source,
        'scope': _scope(entry),
        'out_of_turn': _out_of_turn(entry),
        'effect_values': base_rows,
        'modes': mode_rows,
        'chosen_mode': chosen_mode['id'] if chosen_mode else None,
        'base_effects': [{'type': e.get('type'), 'amount': e.get('amount')}
                         for e in base_effects],
        'options': branch_rows,
        'chosen_option': chosen['id'] if chosen else None,
        'mechanics': sorted(mechanics),
        'text_added': sorted({effect.get('type') for effect in text_added}),
        'unknown': sorted(set(unknown)),
        'components': {k: round(v, 3) for k, v in comp.items()},
        'cards': key_cards(entry),
        'card_types': card_types(entry),
        'raw': raw,
    }


def combos_of(mechanics):
    """武将内部可解释的机制组合（不改变合法性，只做研究/排序证据）。"""
    mech = set(mechanics)
    out = []
    if '抢牌' in mech and '加伤' in mech:
        out.append('抢牌+加伤：先抢闪/关键牌，再挂加伤提高后续伤害')
    if '抢牌' in mech and mech & {'多刀/额外目标', '杀无次数', '连续出杀'}:
        out.append('抢牌+多刀：先拆防御牌，再连续出杀')
    if '失去体力' in mech and '回复' in mech:
        out.append('卖血+回复：自损后回复，维持资源循环')
    if '给牌' in mech and mech & {'多刀/额外目标', '杀无次数'}:
        out.append('给牌+多刀：把杀/资源喂给输出')
    if '额外出牌阶段' in mech and '伤害' in mech:
        out.append('额外出牌阶段+伤害：一回合多轮输出')
    if '改判' in mech and '记录' in mech:
        out.append('改判+记录：控顶/记录提高后续判定质量')
    if '翻面' in mech and '伤害' in mech:
        out.append('翻面+伤害：控住目标后输出')
    if '弃牌干扰' in mech and '加伤' in mech:
        out.append('弃牌干扰+加伤：拆牌后提高伤害命中')
    if '记录' in mech and '抢牌' in mech:
        out.append('记录+抢牌：先记录关键牌名，再抢走对手所有该牌')
    return out


def tags_of(profile):
    """连招用的通用标签：酒/杀/多结算/强中/多刀/抢牌/加伤/额外回合..."""
    mech = set()
    cards = {card['card'] for card in profile.get('key_cards') or ()}
    effect_types = set()
    for skill in profile.get('skills') or ():
        if skill.get('limit') == 'LIMIT.ONCE_PER_GAME':
            continue  # 限定技不作为稳定连招依据
        mech.update(skill.get('mechanics') or ())
        effect_types.update(row['type'] for row in skill.get('effect_values') or ())
        for mode in skill.get('modes') or ():
            mech.update(mode.get('mechanics') or ())
            effect_types.update(effect.get('type') for effect in mode.get('effects') or ())
    tags = set()
    if '酒' in mech or '酒' in cards or 'WINE' in effect_types:
        tags.add('酒')
    if '杀' in cards or '转化' in mech or '杀无次数' in mech or '连续出杀' in mech:
        tags.add('杀')
    if '额外结算' in mech or 'MULTI_RESOLVE' in effect_types:
        tags.add('多结算')
    if '强中' in mech or '无效响应' in mech or 'FORCE_HIT' in effect_types:
        tags.add('强中')
    if '多刀/额外目标' in mech or '连续出杀' in mech or 'EXTRA_TARGET' in effect_types:
        tags.add('多刀')
    if '抢牌' in mech or 'STEAL' in effect_types:
        tags.add('抢牌')
    if '加伤' in mech or 'DAMAGE_BOOST' in effect_types:
        tags.add('加伤')
    if '额外回合' in mech or 'EXTRA_TURN' in effect_types:
        tags.add('额外回合')
    if '回复' in mech or 'HEAL' in effect_types:
        tags.add('回复')
    if '失去体力' in mech or 'HP_LOSE' in effect_types:
        tags.add('卖血')
    if '改判' in mech or 'JUDGE_MODIFY' in effect_types:
        tags.add('改判')
    if '记录' in mech or 'RECORD' in effect_types:
        tags.add('记录')
    if '给牌' in mech or 'GIVE' in effect_types:
        if float(profile.get('components', {}).get('support') or 0.0) >= 0.8:
            tags.add('给牌')
    if '保护/转移' in mech or 'PROTECT' in effect_types:
        tags.add('保护')
    if float(profile.get('components', {}).get('offense') or 0.0) >= 1.0:
        tags.add('输出')
    return tags


def generic_combo_bonus(left_tags, right_tags):
    """通用连招推导：只加可解释的组合，封顶 6；每条规则只算一次。"""
    total = 0.0
    reasons = []

    def pair_has(a, b):
        return (a in left_tags and b in right_tags) or (a in right_tags and b in left_tags)

    if pair_has('酒', '多结算'):
        total += 3.0
        reasons.append('酒+额外结算')
    if pair_has('强中', '多结算') or pair_has('强中', '多刀'):
        total += 1.5
        reasons.append('强中+多结算/多刀')
    if pair_has('抢牌', '加伤'):
        total += 1.5
        reasons.append('抢牌+加伤')
    if pair_has('额外回合', '输出'):
        total += 2.0
        reasons.append('额外回合+输出')
    if pair_has('给牌', '输出'):
        total += 1.0
        reasons.append('给牌+输出')
    if pair_has('改判', '记录'):
        total += 1.0
        reasons.append('改判+记录')
    return min(6.0, total), reasons


def combo_bonus(mechanics, out_of_turn_steal=False):
    """组合加成：只加可解释的机制组合，封顶有限，不改变合法性。"""
    mech = set(mechanics)
    bonus = _zero_components()

    def add(dim, value):
        bonus[dim] += value

    if '强中' in mech and mech & {'多刀/额外目标', '杀无次数', '连续出杀'}:
        add('offense', 0.60)          # 强中+多刀：拆完防御再连杀
    if '抢牌' in mech and '加伤' in mech:
        add('offense', 0.40)          # 抢闪/关键牌后加伤
        add('control', 0.20)
    if '记录' in mech and '抢牌' in mech:
        add('control', 0.30)          # 记录牌名后抢走所有该牌
    if out_of_turn_steal:
        add('control', 0.20)          # 回合外也能拆手牌
    if '失去体力' in mech and '回复' in mech:
        add('support', 0.30)          # 卖血+回复
    if '给牌' in mech and mech & {'多刀/额外目标', '杀无次数'}:
        add('offense', 0.30)          # 给杀/资源喂输出
    if '改判' in mech and '记录' in mech:
        add('support', 0.20)
    if '额外出牌阶段' in mech and '伤害' in mech:
        add('offense', 0.40)
    return bonus


def general_profile(name):
    rows = _by_general().get(name)
    if not rows:
        return None
    skills = [skill_profile(row) for row in rows]
    total = {k: 0.0 for k in ('offense', 'control', 'support',
                              'resource', 'survive', 'tempo', 'cost', 'bonus')}
    for skill in skills:
        for key, value in skill['components'].items():
            total[key] += value
    cards = OrderedDict()
    for skill in skills:
        for card in skill['cards']:
            cards.setdefault(card, []).append(skill['name'])
    mechanics = sorted({m for s in skills for m in s['mechanics']})
    combos = combos_of(mechanics)
    out_of_turn_steal = ('抢牌' in mechanics and
                         any(s['out_of_turn'] for s in skills))
    if out_of_turn_steal:
        combos.append('回合外抢牌：响应/受伤时也能拆对手手牌结构')
    bonus = combo_bonus(mechanics, out_of_turn_steal)
    total['bonus'] = sum(bonus.values())
    tags = tags_of({'mechanics': mechanics,
                    'key_cards': [{'card': card} for card in cards],
                    'skills': skills,
                    'components': total})
    return {
        'general': name,
        'tier': tier_of(name),
        'tags': sorted(tags),
        'skills': skills,
        'components': {k: round(v, 3) for k, v in total.items()},
        'combo_bonus': {k: round(v, 3) for k, v in bonus.items() if v},
        'mechanics': mechanics,
        'combos': combos,
        'key_cards': [{'card': c, 'skills': v} for c, v in cards.items()],
        'card_types': sorted({t for s in skills for t in s['card_types']}),
        'text_fallback_skills': [s['name'] for s in skills if s['source'] == 'TEXT'],
        'out_of_turn_skills': [s['name'] for s in skills if s['out_of_turn']],
        'unknown_effects': sorted({u for s in skills for u in s['unknown']}),
    }


def all_profiles():
    return [general_profile(name) for name in general_names()]


# ---------------------------------------------------------------- 总分
def total_score(components, seat=1):
    """v3：分轴加权 + 干扰乘数 × 位置系数。

    v3  = (进攻×1.0 + 辅助×0.55 + 资源×0.30 + 生存×0.30 + 节奏×0.20
           + 组合加成 − 费用×0.30) × (1 + 0.20×min(干扰, 4))
    literal = 字面 (进攻×干扰 + 辅助×干扰)，对照用。
    """
    offense = float(components.get('offense') or 0.0)
    support = float(components.get('support') or 0.0)
    control = min(float(components.get('control') or 0.0), CONTROL_CAP)
    bonus = float(components.get('bonus') or 0.0)
    if CONTROL_MODE == 'literal':
        base = offense * control + support * control + bonus
    else:
        base = (AXIS_WEIGHTS['offense'] * offense
                + AXIS_WEIGHTS['support'] * support
                + AXIS_WEIGHTS['resource'] * float(components.get('resource') or 0.0)
                + AXIS_WEIGHTS['survive'] * float(components.get('survive') or 0.0)
                + AXIS_WEIGHTS['tempo'] * float(components.get('tempo') or 0.0)
                + AXIS_WEIGHTS['bonus'] * bonus
                + AXIS_WEIGHTS['cost'] * float(components.get('cost') or 0.0))
        base = max(0.05, base)
        base *= (1.0 + CONTROL_K * control)
    return round(base * POSITION_COEFF.get(seat, 1.0), 3)


def prior_score(components, name=None, seat=1):
    """梯队先验 + 计算分：用户梯队优先，同梯队内仍按计算分排序。"""
    return round(total_score(components, seat) + tier_bonus(name), 3)
