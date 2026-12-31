# -*- coding: utf-8 -*-
"""重新规划的计分项：只算能转化为胜势的项，直伤/加伤/多刀分开。

每个技能逐条计数，参数可改，Excel 自动汇总。
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

try:            # xlsx 只是附带产物，缺 openpyxl 时照样出 CSV
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    HAS_XLSX = True
except ImportError:     # pragma: no cover
    Workbook = Font = PatternFill = get_column_letter = None
    HAS_XLSX = False

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _load_rule_table():
    """按文件路径加载同目录的计分规则表（脚本以任意模块名被 import 时也能用）。"""
    import importlib.util as _ilu
    path = Path(__file__).resolve().parent / '计分规则.py'
    spec = _ilu.spec_from_file_location('计分规则', path)
    module = _ilu.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_rules = _load_rule_table()

from 决策引擎.技能IR import load_ir  # noqa: E402

ITEMS = [
    ('杀伤害', 2.0, '【杀】造成的伤害，每点'),
    ('直伤', 2.0, '非【杀】伤害，每点'),
    ('加伤', 2.0, '伤害值+1/加伤，每点'),
    ('多刀/额外目标', 1.5, '额外出杀/额外目标'),
    ('强命', 2.0, '不可闪/需多闪/锁响应'),
    ('AOE', 2.0, '群体伤害/群体控制'),
    ('拆牌', 1.0, '弃置敌方牌，每张'),
    ('顺牌', 1.5, '获得敌方牌，每张'),
    ('锁技能/无效', 2.0, '非锁定技失效/牌无效'),
    ('乐兵翻面', 2.0, '乐/兵/翻面/跳阶段'),
    ('摸牌', 1.0, '自己摸牌，每张'),
    ('回血', 2.0, '自己回复，每点'),
    ('给牌/保核', 1.5, '给队友牌/保护/回复队友'),
    ('装备/标记', 0.5, '装备/标记/资源'),
    ('免伤/护甲', 2.0, '防止伤害/护甲/减伤'),
    ('闪桃转化', 1.5, '转化桃/闪/防御牌'),
    ('濒死/复活', 3.0, '濒死回复/复活/第二条命'),
    ('额外出牌阶段', 5.0, '额外出牌阶段/额外回合'),
    ('距离/范围', 0.8, '距离/攻击范围调整'),
    ('弃牌费用', -1.0, '自己弃牌作为费用，每张'),
    ('自损体力', -1.5, '自己失去体力作为费用'),
    ('发动难度', -1.0, '限定/使命/觉醒/条件触发'),
]

FREQ = {
    'passive': 1.0, 'once_turn': 0.9, 'once_phase': 0.9,
    'once_round': 0.6, 'active': 0.7, 'limited': 0.2,
    'mission': 0.3, 'awakening': 0.3, 'per_damage': 0.7,
}

FREQ_PARAMS = [
    ('被动', 1.0), ('每回合', 0.9), ('每阶段', 0.9), ('每轮', 0.6),
    ('主动', 0.7), ('限定', 0.2), ('使命', 0.3), ('觉醒', 0.3), ('每次受伤', 0.5),
]

COLUMNS = ['武将', '技能', '频率', '发动权重'] + [name for name, _, _ in ITEMS] + ['关键牌', '技能分']

# 技能原文：IR 里缺失时用小程序武将池补全（计数规则依赖原文）
POOL_FILE = ROOT / '规则资产' / '小程序武将池.json'


def _load_desc():
    if not POOL_FILE.exists():
        return {}
    data = json.loads(POOL_FILE.read_text(encoding='utf-8'))
    out = {}
    for general in data.get('generals') or []:
        for skill in general.get('skills') or []:
            if skill.get('description'):
                out[(general.get('name'), skill.get('name'))] = skill['description']
    return out


DESC = _load_desc()

# 当前体力 ≠ 体力上限的武将（数据源只给了上限）：当前×2 + 差额×1
HP_FIX = {}
_hp_file = ROOT / '规则资产' / '血量修正.json'
if _hp_file.exists():
    HP_FIX = json.loads(_hp_file.read_text(encoding='utf-8'))

# 手工词条补丁：解析不出来的技能效果（覆盖在自动解析之上）
PATCH = {}
_patch_file = ROOT / '规则资产' / '技能词条补丁.json'
if _patch_file.exists():
    PATCH = json.loads(_patch_file.read_text(encoding='utf-8'))


CN_NUM = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6}
BRANCH_MARKERS = ('随机执行一项', '选择1项执行')
COEF = {name: value for name, value, _ in ITEMS}
NUM = r'([一二两三四五六七八九十\d])'


def _num(raw):
    return int(raw) if raw.isdigit() else CN_NUM.get(raw)


def branch_items(clause):
    """把一句分支描述拆成 22 项计数（近似文本解析）。"""
    c = {name: 0.0 for name, _, _ in ITEMS}
    if not clause:
        return c

    def add(key, n):
        if n:
            c[key] += n

    for m in re.finditer(r'(?:造成|受到)' + NUM + r'点[^。；，]{0,4}?伤害', clause):
        add('直伤', _num(m.group(1)))
    for m in re.finditer(r'流失' + NUM + r'点体力', clause):
        add('直伤', _num(m.group(1)))
    if re.search(r'视为[^。；]{0,6}【杀】', clause):
        add('杀伤害', 1.0)
    m = re.search(r'令[^。；]{0,12}?摸' + NUM + r'张', clause)
    if m:
        add('给牌/保核', _num(m.group(1)))
    else:
        for m in re.finditer(r'摸' + NUM + r'张', clause):
            add('摸牌', _num(m.group(1)))
    for m in re.finditer(r'回复' + NUM + r'(?:点)?体力', clause):
        add('回血', _num(m.group(1)))
    if '获得' in clause:
        add('顺牌', sum(_num(m.group(1)) or 0 for m in re.finditer(NUM + r'张', clause)))
    if '弃置' in clause:
        add('拆牌', sum(_num(m.group(1)) or 0 for m in re.finditer(NUM + r'张', clause)))
    if re.search(r'不能[^。；]{0,6}使用【杀】|不能响应|不能使用[^。；]{0,4}牌', clause):
        add('锁技能/无效', 1.0)
    if re.search(r'铁索|横置', clause):
        add('锁技能/无效', 1.0)
    if '翻面' in clause:
        add('乐兵翻面', 1.0)
    m = re.search(NUM + r'个[^。；]{0,6}?标记', clause)
    if m:
        add('装备/标记', _num(m.group(1)))
    elif '标记' in clause:
        add('装备/标记', 1.0)
    m = re.search(r'伤害\+' + NUM, clause)
    if m:
        add('加伤', _num(m.group(1)))
    for m in re.finditer(r'失去' + NUM + r'点体力', clause):
        add('自损体力', _num(m.group(1)))
    for m in re.finditer(r'减' + NUM + r'点体力上限', clause):
        add('自损体力', _num(m.group(1)))
    if re.search(r'无次数限制|不计入次数', clause):
        add('多刀/额外目标', 1.0)
    if '无距离限制' in clause:
        add('距离/范围', 1.0)
    if re.search(r'移动[^。；]{0,8}?装备', clause):
        add('拆牌', 1.0)
    return c


def branch_points(c):
    return sum(c[k] * COEF[k] for k in c)


DECK = {'杀': 44 / 160, '闪': 24 / 160, '桃': 12 / 160, '无懈': 7 / 160}
HAND = 5  # 估算手牌数：抽到至少一张的概率 = 1-(1-p)^HAND


def _has(card):
    return 1.0 - (1.0 - DECK[card]) ** HAND


def _require(text, pattern):
    """匹配到“你”需要这张牌才算，排除“不能对你使用”“令其使用”这类别人用牌的描述。"""
    for m in re.finditer(pattern, text):
        ctx = text[max(0, m.start() - 8):m.start()]
        if re.search(r'不能|对|令|其|被', ctx):
            continue
        return True
    return False


def card_gate(text):
    """牌型门槛：技能要靠某张牌才发得动，就按手牌里有没有这张牌打折。"""
    gate = 1.0
    use_pats = {
        '杀': r'你(?:使用|打出|使用的)[^。；]{0,6}?【杀】',
        '闪': r'你(?:使用|打出|使用的)[^。；]{0,6}?【闪】',
        '桃': r'你(?:使用|打出|使用的)[^。；]{0,6}?【桃】',
    }
    cost_pats = {
        '杀': r'(?:弃置|打出|交给)[^。；]{0,6}?【杀】',
        '闪': r'(?:弃置|打出|交给)[^。；]{0,6}?【闪】',
        '桃': r'(?:弃置|打出|交给)[^。；]{0,6}?【桃】',
        '无懈': r'【无懈可击】',
    }
    for card, pat in cost_pats.items():
        if _require(text, pat):
            gate = min(gate, _has(card))
    for card, pat in use_pats.items():
        if _require(text, pat):
            gate = min(gate, _has(card) ** 0.5)
    return gate


TRIGGER_RATE = {
    'death': 0.15, 'judge_result': 0.55, 'judge': 0.55,
}
# 受伤/指定目标/阶段类触发已由 frequency 权重体现，这里不再重复打折


def timing_gate(triggers, hp=4):
    """时机门槛：只处理低频时机；濒死对低血将反而是常态（1-2 血将频繁濒死）。"""
    if not triggers:
        return 1.0
    rates = []
    for trigger in triggers:
        if trigger == 'dying':
            rates.append(1.0 if hp <= 2 else (0.7 if hp == 3 else 0.35))
        else:
            rates.append(TRIGGER_RATE.get(trigger, 1.0))
    return max(rates)


def distance_gate(text):
    """距离门槛：只能打“距离1以内/攻击范围内”的目标，实际经常够不着。"""
    if re.search(r'距离(?:为)?1以内|距离1|攻击范围内|距离最近', text):
        return 0.70
    return 1.0


def gate_factor(text, triggers, hp=4):
    """发动门槛：攒资源 × 牌型 × 时机 × 距离，取各项乘积。"""
    gate = 1.0
    m = re.search(r'弃([一二两三四五六七八九十\d]+)枚[^。；]{0,8}?标记', text)
    if m:
        n = _num(m.group(1)) or 1
        if n >= 2:
            gate *= 1.0 / (1.0 + n / 3.0)
    # 奋武技：必须受伤或造成伤害才触发，按低频折
    if '奋武技' in text:
        gate = min(gate, 0.80)
    # 依赖锦囊牌（集智这类）：按手牌里有没有锦囊打折
    if re.search(r'使用[^。；]{0,4}锦囊牌', text):
        gate = min(gate, 0.85)
    return gate * card_gate(text) * timing_gate(triggers, hp) * distance_gate(text)


def split_branches(rest):
    """把“选择一项”后面的文字拆成分支：优先数 1./2./3.，否则按分号。"""
    body = re.sub(r'^[：:\s]+', '', rest)
    if re.search(r'(?<![\d一二两三四五])[1-9][.、]', body):
        parts = re.split(r'(?=(?<![\d一二两三四五])[1-9][.、])', body)
    else:
        parts = body.split('；')
    out = []
    for part in parts:
        part = part.strip(' ；;。\n')
        if len(part) >= 4:
            out.append(part)
    return out


def count_skill(skill, hp=4):
    text = skill.get('description') or ''
    # 去掉“技能标签/注”这类解释性括号，它们不是技能效果
    text = re.sub(r'（(?:技能标签|注)[^）]*）', '', text)
    text = re.sub(r'\(注[:：][^)]*\)', '', text)
    counts = {name: 0.0 for name, _, _ in ITEMS}
    freq = skill.get('frequency') or 'active'
    if freq in ('limited', 'mission', 'awakening'):
        counts['发动难度'] += 1.0
    triggers = skill.get('trigger') or []
    if any(t in ('damaged', 'targeted', 'use_card', 'judge_result', 'dying') for t in triggers):
        counts['发动难度'] += 0.5
    counts['发动难度'] += min(0.6, text.count('若') * 0.15)
    other_support = bool(re.search(r'令(?:其|一名角色|一名其他角色)[^。]{0,14}(?:摸|回复|获得护甲|获得一个)', text))
    for cost in skill.get('cost') or []:
        if cost.get('type') == 'discard':
            counts['弃牌费用'] += cost.get('amount', 1)
        elif cost.get('type') == 'hp':
            counts['自损体力'] += cost.get('amount', 1)

    # 多选一：算“单次能发动的最优分支”，不按分支数除权；随机分支取期望
    marker = next((m for m in BRANCH_MARKERS if m in text), None)
    if marker:
        pos = text.find(marker)
        branches = split_branches(text[pos + len(marker):])
        if len(branches) >= 2:
            for key, value in branch_items(text[:pos]).items():
                counts[key] += value
            items = [branch_items(b) for b in branches]
            for item in items:
                # 体力/弃牌费用已在 skill['cost'] 里计过，分支文本里不再重复扣
                if counts['自损体力'] > 0:
                    item['自损体力'] = 0.0
                if counts['弃牌费用'] > 0:
                    item['弃牌费用'] = 0.0
            if '随机' in marker:
                for item in items:
                    for key, value in item.items():
                        counts[key] += value / len(items)
            else:
                best = max(items, key=branch_points)
                for key, value in best.items():
                    counts[key] += value
            if re.search(r'只有[^。]{0,20}阶段', text):
                counts['额外出牌阶段'] = 0.0
                counts['摸牌'] = 0.0
            return counts, freq, gate_factor(text, triggers, hp)
    for effect in skill.get('effects') or []:
        kind = effect.get('type')
        amount = effect.get('amount', 1)
        if amount <= 0:
            continue
        if kind == 'damage':
            if '【杀】' in text:
                counts['杀伤害'] += amount
            else:
                counts['直伤'] += amount
        elif kind == 'damage_bonus':
            counts['加伤'] += amount
        elif kind == 'multi_target':
            counts['多刀/额外目标'] += amount
        elif kind == 'force_hit':
            counts['强命'] += amount
        elif kind == 'discard':
            counts['拆牌'] += amount
        elif kind in ('steal', 'gain_card'):
            counts['顺牌'] += amount
        elif kind == 'control':
            counts['锁技能/无效'] += amount
        elif kind == 'judge' and re.search(r'乐不思蜀|兵粮寸断|翻面', text):
            counts['乐兵翻面'] += amount
        elif kind == 'draw':
            if other_support:
                counts['给牌/保核'] += amount
            else:
                counts['摸牌'] += amount
        elif kind == 'heal':
            if other_support:
                counts['给牌/保核'] += amount
            else:
                counts['回血'] += amount
        elif kind in ('protect', 'defense'):
            if other_support:
                counts['给牌/保核'] += amount
            else:
                counts['免伤/护甲'] += amount
        elif kind in ('mark', 'resource'):
            # resource 不一定是标记；原文没有“标记”就是误记
            if kind == 'resource' and '标记' not in text:
                continue
            counts['装备/标记'] += amount
        elif kind == 'conversion':
            if '桃' in text or '闪' in text:
                counts['闪桃转化'] += amount
            else:
                counts['多刀/额外目标'] += amount * 0.5
        elif kind == 'phase':
            counts['额外出牌阶段'] += amount
        elif kind == 'distance':
            counts['距离/范围'] += amount
    if '濒死' in text and ('回复' in text or '复活' in text or '涅槃' in text):
        counts['濒死/复活'] += 1.0
    if re.search(r'所有(?:其他)?角色', text) and ('伤害' in text or '弃置' in text) and '非锁定技失效' not in text:
        counts['AOE'] += 1.0
    # 无双类：“需两张【闪】才能抵消”是 1.5 倍强命（一张杀逼两张闪），不是两刀
    if re.search(r'[两二三四]张【闪】', text):
        counts['免伤/护甲'] = 0.0
        counts['强命'] = max(counts['强命'], 1.5)
    # 神愤这类“所有其他角色弃四张手牌”是按人头散的，拆牌封顶 4
    if '所有其他角色' in text and '弃置四张手牌' in text:
        counts['拆牌'] = min(counts['拆牌'], 4.0)
    # “然后选择一项”的二选一收益不能两项都按满算
    if '然后选择一项' in text and '无次数限制' in text and '伤害+1' in text:
        counts['加伤'] *= 0.6
        counts['多刀/额外目标'] *= 0.6
    # 自己翻面 = 跳过下回合，是代价，不是额外出牌阶段（只算无条件翻面）
    if re.search(r'(?:最后|然后)你(?:的武将牌)?\s*\[?翻面|将你的武将牌\s*\[?翻面', text):
        counts['额外出牌阶段'] = 0.0
        counts['自损体力'] += 1.0
    # 修正：原文是“只有…阶段”（跳过阶段），不是额外出牌阶段；“摸牌阶段”也不是摸牌
    if re.search(r'只有[^。]{0,20}阶段', text):
        counts['额外出牌阶段'] = 0.0
        counts['摸牌'] = 0.0
    # “跳过下个摸牌阶段”是代价，不是额外出牌阶段
    if '跳过下个摸牌阶段' in text:
        counts['额外出牌阶段'] = 0.0
    # “跳过…阶段”是代价，不是额外出牌阶段（奋励、神速这类）
    if re.search(r'跳过[^。；]{0,6}阶段', text):
        counts['额外出牌阶段'] = 0.0
    # “视为使用一张【杀】”要算成免费出杀（神速这类），补回被跳过阶段换来的收益
    if re.search(r'视为使用[^。；]{0,20}【杀】', text):
        counts['多刀/额外目标'] = max(counts['多刀/额外目标'], 1.0)
        if '无距离限制' in text or '无视距离' in text:
            counts['距离/范围'] = max(counts['距离/范围'], 1.0)
        if '不可响应' in text:
            counts['强命'] = max(counts['强命'], 1.0)
        elif '无视防具' in text:
            counts['强命'] = max(counts['强命'], 0.5)
    # “获得其弃置的牌”已经算顺牌，不再重复算拆牌
    if re.search(r'获得[^。；]{0,14}?弃置', text):
        counts['拆牌'] = max(0.0, counts['拆牌'] - counts['顺牌'])
    # 一回合摸牌有上限：多个“摸X张”条款不能无限相加
    caps = [_num(m.group(1)) or 0 for m in re.finditer(r'至多[^。；]{0,10}?([一二两三四五\d])张', text)]
    caps += [_num(m.group(1)) or 0 for m in re.finditer(r'最大为([一二两三四五\d])', text)]
    caps += [_num(m.group(1)) or 0 for m in re.finditer(r'不能超过([一二两三四五\d])', text)]
    if caps:
        counts['摸牌'] = min(counts['摸牌'], max(caps))
    # 回血上限（X 为人数时按 2 点估）
    counts['回血'] = min(counts['回血'], 2.0)
    # 只有写“额外”的才是额外阶段（“改为摸牌阶段”不算）
    if '额外' not in text:
        counts['额外出牌阶段'] = 0.0
    # 免伤要有防御关键词，否则是“不可响应”这类强命
    if not re.search(r'防止|免受|护甲|闪|不能被[^。；]{0,10}目标|不能成为[^。；]{0,10}目标', text):
        counts['免伤/护甲'] = 0.0
    # “把弃牌阶段改为摸牌阶段”是换资源，不是额外阶段
    if re.search(r'改为摸牌阶段|改为摸牌', text):
        counts['摸牌'] += 2.0
    # 自己翻面不算“乐兵翻面”（那是控制敌人）
    if re.search(r'(?:最后|然后)?(?<!令)(?<!使)你\s*\[?翻面|将你的武将牌\s*\[?翻面', text):
        counts['乐兵翻面'] = 0.0
    # 真正空解析的用文本兜底；只有 1 项弱计数的，补齐缺失类别
    _pos = sum(counts[k] for k in counts if k != '发动难度' and counts[k] > 0)
    if _pos <= 1.0:
        for k, v in _text_fallback(text).items():
            if v > 0 and counts.get(k, 0.0) <= 0:
                counts[k] = v
    # “进入或脱离濒死状态时”是一轮循环摸两次
    if '进入或脱离濒死' in text:
        counts['摸牌'] += 1.0
    # 兵粮/乐只在“使用/当做”时才算；只是“判定区有兵粮”是条件，不是效果
    if re.search(r'判定区[^。；]{0,6}【兵粮寸断】', text) and not re.search(
            r'(?:当做|视为使用|使用)[^。；]{0,8}【(?:兵粮寸断|乐不思蜀)】', text):
        counts['乐兵翻面'] = 0.0
    # 同一张牌“获得其一张牌”只算一次
    if re.search(r'获得其一张牌', text) and counts['顺牌'] > 1:
        counts['顺牌'] = 1.0
    # “获得一张【杀】”也是同一张牌，steal+gain_card 不能算两次
    if re.search(r'获得[^。；]{0,4}(?:一张)?【杀】', text) and counts['顺牌'] > 1:
        counts['顺牌'] = 1.0
    # “若你装备了武器”类加伤依赖武器，按拿到武器的概率打折
    if '装备了武器' in text:
        counts['加伤'] *= 0.4
    # 无谋这类“用锦囊要弃标记或掉血”是负收益
    if '普通锦囊牌' in text and '失去1点体力' in text:
        counts['自损体力'] += 1.0
    # 摸牌阶段多摸（承帆/犁海这类成长后每回合白拿的牌）
    if re.search(r'摸牌阶段[^。；]{0,8}(?:多摸|摸牌数\+1)', text):
        counts['摸牌'] += 1.0
    # 弃牌阶段改成摸牌阶段：不只多摸，还等于没有弃牌、手牌只进不出
    if re.search(r'改为摸牌阶段', text):
        counts['摸牌'] += 1.0
    # “无次数限制/不计入次数”= 多刀引擎
    if re.search(r'无次数限制|不计入次数', text):
        counts['多刀/额外目标'] += 1.0
    # 重铸 = 换牌（弃一张摸一张），按一次摸牌计
    if '重铸' in text and counts['摸牌'] == 0:
        counts['摸牌'] += 1.0
    # “摸 X 张（X 为你给出的牌数）”只是把送出去的牌拿回来，不算白摸
    if re.search(r'X为你以此法给出的牌', text) and counts['摸牌'] > 1:
        counts['摸牌'] = 1.0
    # 从牌堆随机获得一张锦囊：只算一张
    if re.search(r'获得一张锦囊牌', text) and counts['顺牌'] > 1:
        counts['顺牌'] = 1.0
    # 观星这类“看牌堆顶并取一张”比普通摸牌值钱
    if '观看牌堆顶' in text and '使用其中一张牌' in text:
        counts['顺牌'] += 1.0
    # “摸 X 张（X 为本回合【杀】造成过的伤害）”是条件收益，按 2 张封顶
    if '造成过的伤害总值' in text:
        counts['摸牌'] = min(counts['摸牌'], 2.0)
    # “令一名其他角色获得此牌”是把牌给出去，不是顺牌；但同一技能另有“获得其牌”时不算
    if '令一名其他角色获得此牌' in text and not re.search(r'获得其[^。；]{0,8}牌', text):
        counts['顺牌'] = 0.0
    # “其获得你一张手牌 / 获得你一张牌”是对方从你手里拿走，属于送牌不是顺牌
    if re.search(r'获得你(?:的)?[^。；]{0,4}?[一二两三四\d]?张(?:手)?牌', text) and not re.search(
            r'你获得其', text):
        counts['顺牌'] = 0.0
    # “胜者下个出牌阶段前 X 张牌不计入次数”：多刀未必给自己，打折
    if '胜者' in text and '不计入次数' in text:
        counts['多刀/额外目标'] *= 0.3
    # “令其他角色选择：1.交牌 2.受到1点伤害”是对方掉血，不是自己自损
    if re.search(r'令[^。]{0,12}其他角色[^。]{0,60}受到[^。]{0,6}伤害', text):
        counts['自损体力'] = 0.0
    # 敌人「失去 X 点体力」是掉血收益，不是发动者的代价（界/谋反间这类）。
    # 只认两种明确指向敌人的写法，宁可漏判也不要误判：
    #   a) 「其/该角色」紧跟失去；b) 「选择一项：…失去X点体力」且该分支里没有「你失去」
    _enemy_loss = 0.0
    for _m in re.finditer(r'(?<!令)(?:其|该角色)失去' + NUM + r'点体力', text):
        _enemy_loss += _num(_m.group(1)) or 0
    for _m in re.finditer(r'选择一项[^。]{0,80}?失去' + NUM + r'点体力', text):
        _seg = _m.group(0)
        if '你失去' in _seg or '自己失去' in _seg or '背水' in _seg:
            continue
        _enemy_loss += _num(_m.group(1)) or 0
    if _enemy_loss:
        counts['自损体力'] = max(0.0, counts['自损体力'] - _enemy_loss)
        counts['直伤'] += _enemy_loss
    # 修正规则统一走规则表（脚本/计分规则.py）：放到函数末尾执行，封顶/清零能看到前面所有累加
    # 指定目标后获得标记：AOE 一张牌指定多人，标记按目标数放大
    if re.search(r'指定[^。；]{0,10}目标后', text) and re.search(r'获得[^。；]{0,6}标记', text):
        counts['装备/标记'] *= 1.5
    # 定向抢牌：按记录牌名精确拿（抢闪/抢锦囊），比随机顺牌值钱
    if re.search(r'获得[^。；]{0,12}记录[^。；]{0,10}牌名', text):
        counts['顺牌'] *= 1.5
    # 强攻/强中：杀不可闪（只认带“记录一个基本牌名”的强攻技）
    if '强攻' in text and '记录一个基本牌名' in text:
        counts['强命'] = max(counts['强命'], 1.0)
    # 自己弃置 N 张牌（曹纯 缮甲）是代价/过滤，不算拆敌方牌
    if re.search(r'你[^。；]{0,12}弃置[一二两三四五\d]+张牌', text):
        counts['拆牌'] = 0.0
    # “摸等量的牌”是把手牌换个地方再拿回来，不是净摸
    if '摸等量' in text and counts['摸牌'] > 1:
        counts['摸牌'] = 1.0
    # “当你一次性获得或失去至少两张牌时”是触发条件，不是偷牌
    if '获得或失去至少两张牌' in text:
        counts['顺牌'] = 0.0
        counts['给牌/保核'] += 1.0
    # “增加‘出牌阶段限一次’时机”是给别人加时机，不是自己多一个阶段
    if '增加“出牌阶段限一次”' in text:
        counts['额外出牌阶段'] = 0.0
    # 死亡时的一次性收益：低频，顺牌/摸牌按 1-2 张封顶
    if '死亡时' in text:
        counts['顺牌'] = min(counts['顺牌'], 1.0)
        counts['摸牌'] = min(counts['摸牌'], 2.0)
    # 自己弃置手牌是代价/过滤，不是拆敌方牌
    if re.search(r'你[^。；]{0,6}弃置[^。；]{0,8}手牌', text):
        counts['拆牌'] = 0.0
    # “使用【杀】的次数+N”是额外出杀，不该记成标记
    m = re.search(r'使用【杀】的次数\+([一二两三四五\d])', text)
    if m:
        n = _num(m.group(1)) or 1
        counts['多刀/额外目标'] += n
        counts['装备/标记'] = max(0.0, counts['装备/标记'] - n)
    # 把获得的牌交给队友 = 给牌/保核；但“防止伤害后交牌”是代价，不算
    if re.search(r'交给[^。；]{0,8}其他角色', text) and not re.search(r'防止[^。；]{0,40}交给', text):
        counts['给牌/保核'] += 1.0
    # 视为使用【杀】没写“无次数/不计入/额外” → 占每回合一次出杀名额，不算多刀
    if re.search(r'视为使用[^。；]{0,8}【杀】', text) and not re.search(r'无次数限制|不计入次数|额外使用|多使用', text):
        counts['多刀/额外目标'] = min(counts['多刀/额外目标'], 0.5)
    # “使用【杀】指定目标后”触发：一回合只有一张杀，触发次数受限
    # 修正规则统一走规则表（脚本/计分规则.py）：放在末尾，封顶/清零能看到前面所有累加
    _rules.apply(text, counts)
    # 依赖关键牌：AOE 到手率低、且是核心素材，按 0.55 折；装备/酒只做展示
    gate = gate_factor(text, triggers, hp)
    need = need_card(text)
    if need == 'AOE':
        gate *= AVAIL[need]
    if re.search(r'使用[^。；]{0,4}【杀】指定[^。；]{0,8}目标后', text) and not re.search(r'无次数限制|不计入次数', text):
        gate = min(gate, 0.60)
    return counts, freq, gate


def _skill_text(general, skill):
    return skill.get('description') or DESC.get((general.get('name'), skill.get('name')), '')


def _granted_temp(general):
    """临时获得的技能（如曹婴 凌人 猜对三项获得的 奸雄/行殇），不能当常驻技能计分。"""
    skills = general.get('skills') or []
    names = [s.get('name') for s in skills]
    out = set()
    for skill in skills:
        text = _skill_text(general, skill)
        for m in re.finditer('获得', text):
            window = text[m.end():m.end() + 24]
            if '直到' not in window and '临时' not in window:
                continue
            for name in names:
                if name and name != skill.get('name') and name in window:
                    out.add(name)
    return out


def _granted_map(general):
    """濒死/死亡触发的授予技能，如关索 征南 → 武圣/当先/制蛮。"""
    skills = general.get('skills') or []
    names = [s.get('name') for s in skills]
    trig = {s.get('name'): set(s.get('trigger') or []) for s in skills}
    freq = {s.get('name'): s.get('frequency') for s in skills}
    out = {}
    for skill in skills:
        rare = bool(trig.get(skill.get('name'), set()) & {'dying', 'death'})
        rare = rare or freq.get(skill.get('name')) == 'awakening'
        text = _skill_text(general, skill)
        if not rare:
            continue
        for m in re.finditer('获得', text):
            window = text[m.end():m.end() + 30]
            for name in names:
                if name and name != skill.get('name') and name in window:
                    out.setdefault(name, skill.get('name'))
    return out


def four_dims(texts, rows, hp_cur=4):
    """四维修正：手牌转化 / 技能联动 / 回合内伤害 / 收益兑现时机。"""
    allt = '。'.join(texts.values())
    # 1 手牌转化：把牌当别的牌用（龙魂、武圣、倾国…），按可转化目标种类计
    outs = set()
    for text in texts.values():
        for m in re.finditer(r'(?:视为使用|视为|当作|当[^。；]{0,2}?【)[^。；]{0,14}?(【[^】]{1,6}】|桃|杀|闪|无懈可击)', text):
            if '酒' in m.group(1):
                continue
            if not any(k in m.group(1) for k in ('桃', '杀', '闪', '无懈')):
                continue
            outs.add(m.group(1))
    conv = min(6.0, 2.0 * len(outs))
    # “当作任意一张基本牌/锦囊牌”= 印牌：拆/无懈/无中随要随有；能印全部锦囊再高一档
    if re.search(r'当作[^。；]{0,8}(?:任意|任一张|一张)[^。；]{0,8}牌', allt) or re.search(
            r'当做[^。；]{0,8}(?:任意|任一张|一张)[^。；]{0,8}牌', allt):
        conv = min(6.0, conv + 2.5)
    if re.search(r'(?:任意一张|任意)[^。；]{0,6}普通锦囊牌', allt):
        conv = min(6.0, conv + 2.5)
    # 谋略值这类“存点数、回合内外换牌”的资源，也按转化算
    if '谋略值' in allt:
        conv = min(6.0, conv + 2.0)
    # 2 技能联动：判定/控顶、标记产出/消耗、额外阶段/多刀、卖血/回血
    link = 0.0
    if re.search(r'判定', allt) and re.search(r'观星|控顶|牌堆顶|改判', allt):
        link += 1.5
    if re.search(r'获得[^。；]{0,8}标记', allt) and re.search(r'(?:弃|移除|移去)[^。；]{0,6}标记', allt):
        link += 1.5
    # 锦囊 → 多刀；杀/伤害 → 拆牌：两条技能链
    if '普通锦囊牌' in allt and re.search(r'多刀|无次数限制|额外目标', allt):
        link += 1.0
    if re.search(r'【杀】', allt) and re.search(r'过河拆桥|弃置其[^。；]{0,4}牌', allt):
        link += 1.0
    if re.search(r'额外的出牌阶段', allt) and re.search(r'【杀】', allt):
        link += 1.0
    if re.search(r'受到[^。；]{0,6}伤害', allt) and re.search(r'回复[^。；]{0,6}体力', allt):
        link += 1.0
    # 濒死循环 × 自保/回复（神赵云：压 1 血，进出濒死摸牌，龙魂当桃）
    if re.search(r'濒死', allt) and re.search(r'回复[^。；]{0,6}体力|当【桃】|视为[^。；]{0,6}桃', allt):
        link += 1.5
    # 成长机制（成器/进学）：不给奖励，改为在“兑现”里按“后期才成型”扣分
    # AOE 循环：一张锦囊指定多个目标，逐目标给标记 → 一回合能转多圈
    if re.search(r'指定[^。；]{0,10}目标后[^。；]{0,14}获得[^。；]{0,6}标记', allt) and '普通锦囊牌' in allt:
        link += 1.5
    link = min(4.5, link)
    # 3 回合内能否打出伤害（多刀必须靠【杀】，有杀就能出，算得出伤害）
    dmg = any(float(r[k]) > 0 for r in rows for k in ('直伤', '杀伤害', '加伤', 'AOE', '强命', '多刀/额外目标'))
    out = 1.0 if dmg else -1.0

    # 4 爆发：一轮能打出的伤害上限，够 4 点就能减员
    has_dmg = any(float(r[k]) > 0 for r in rows for k in ('直伤', '杀伤害', '加伤', 'AOE', '多刀/额外目标'))
    burst_raw = 0.0
    for r in rows:
        burst_raw += float(r['直伤']) + float(r['杀伤害']) + float(r['加伤'])
        burst_raw += float(r['AOE']) * 2.0
        # 只有本身有伤害手段时，多刀才算爆发；纯多刀（给队友加次数）不算
        if has_dmg:
            burst_raw += float(r['多刀/额外目标']) * 1.0
    if burst_raw >= 4.0:
        burst = 3.0
    elif burst_raw >= 3.0:
        burst = 2.0
    elif burst_raw >= 2.0:
        burst = 1.0
    else:
        burst = 0.0

    # 5 生存：能不能活到第二轮
    defense = 0.0
    for r in rows:
        defense += float(r['免伤/护甲']) + float(r['回血']) + float(r['闪桃转化']) + float(r['濒死/复活'])
    survive = min(1.5, 0.5 * defense)
    if hp_cur <= 2 and defense == 0:
        survive -= 2.0

    # 6 收益兑现时机：限定/使命/觉醒要等，扣分；成长类（成器/进学）后期才成型，重扣
    delay = sum(1 for r in rows if r['频率'] in ('limited', 'mission', 'awakening'))
    timing = -0.5 * delay
    if re.search(r'成器|进学|成长', allt):
        timing -= 0.4
    # 先手/前期能动的，补一点（当前是先手版本）
    if re.search(r'出牌阶段|准备阶段', allt):
        timing += 0.5
    # 7 队友影响：给队友摸牌/回复/交牌加分，误伤队友扣分
    ally = 0.0
    for text in texts.values():
        # 纯支援；带“失去/伤害”的是二选一，可能打队友，不算纯支援
        if (re.search(r'令[^。；]{0,12}?(?:摸|回复|交给|保护)', text)
                and '失去' not in text and '伤害' not in text):
            ally += 0.8
        if '所有其他角色' in text and '伤害' in text:
            ally -= 1.5
        # 让“所有角色”掉体力/受伤（含队友）也要扣
        if '所有角色' in text and '失去' in text and '体力' in text:
            ally -= 0.5
    ally = max(-2.0, min(2.0, ally))

    return {'转化分': conv, '联动分': link, '输出分': out, '兑现分': timing,
            '爆发分': burst, '生存分': survive, '队友分': ally}


AVAIL = {  # 关键牌到手率（160 张牌堆，按 3-4 回合累计估计，不是单抓起手）
    'AOE': 0.55, '锦囊': 0.75, '杀': 0.80, '闪': 0.55, '桃': 0.32,
    '酒': 0.40, '装备': 0.65, '判定': 0.50,
}


def need_card(text):
    """从技能文本推断“关键牌”：不看不写明的牌名，看它吃什么。"""
    if re.search(r'所有(?:其他)?角色', text) and re.search(r'南蛮|万箭|决斗|铁索|火攻', text):
        return 'AOE'
    if re.search(r'使用[^。；]{0,4}普通锦囊牌', text):
        return '锦囊'
    if re.search(r'使用[^。；]{0,4}【杀】|视为使用[^。；]{0,4}【杀】', text):
        return '杀'
    if re.search(r'当【闪】|视为使用[^。；]{0,4}【闪】', text):
        return '闪'
    if re.search(r'当【桃】|视为使用[^。；]{0,4}【桃】', text):
        return '桃'
    if re.search(r'当【酒】|视为使用[^。；]{0,4}【酒】', text):
        return '酒'
    if re.search(r'装备牌', text) and '非装备牌' not in text:
        return '装备'
    if '判定' in text:
        return '判定'
    return ''


def _text_fallback(text):
    """IR 没解析出效果时的文本兜底：从常见句式里提效果。"""
    add = {}

    def num(pattern, key, scale=1.0):
        m = re.search(pattern, text)
        if m:
            add[key] = max(add.get(key, 0.0), (_num(m.group(1)) or 1) * scale)

    num(r'造成([一二两三四五六\d]+)点(?:火焰|雷电|属性)?伤害', '直伤')
    num(r'受到([一二两三四五六\d]+)点(?:火焰|雷电|属性)?伤害', '直伤')
    if re.search(r'弃置(?:其|一名角色|一名其他角色)[^。；]{0,8}牌', text):
        add['拆牌'] = 1.0
    if re.search(r'获得(?:其|该角色)[^。；]{0,8}牌', text):
        add['顺牌'] = 1.0
    if re.search(r'交给[^。；]{0,10}(?:其他角色|一名角色)', text):
        add['给牌/保核'] = 1.0
    num(r'摸([一二两三四五六\d]+)张牌', '摸牌')
    num(r'回复([一二两三四五六\d]+)点体力', '回血')
    if re.search(r'距离-1|距离减1', text):
        add['距离/范围'] = 1.0
    if re.search(r'当【(?:乐不思蜀|兵粮寸断)】', text):
        add['乐兵翻面'] = 1.0
    if re.search(r'当【(?:闪|桃)】', text):
        add['闪桃转化'] = 1.0
    if re.search(r'当【杀】|视为使用一张【杀】', text):
        add['多刀/额外目标'] = 1.0
    if re.search(r'获得[^。；]{0,8}标记', text):
        add['装备/标记'] = 1.0
    return add


def _apply_external(generals):
    """外部档位锚定：云阁/375/185/宝珠 的将至少排进对应名次带。"""
    path = ROOT / '规则资产' / '外部强度表_云阁.json'
    if not path.exists():
        return []
    tiers = json.loads(path.read_text(encoding='utf-8'))
    bands = {'0': 10, '1': 20, '2': 30, '3': 38, '4': 45, '5': 50, '6': 55, '7': 60}
    target = {}
    for i, group in enumerate(tiers.get('云阁') or []):
        for n in group:
            target[n] = bands[str(i)]
    for n in tiers.get('375') or []:
        target.setdefault(n, 45)
    for n in tiers.get('185') or []:
        target.setdefault(n, 85)
    for n in tiers.get('宝珠') or []:
        target.setdefault(n, 70)
    changed = []
    for _ in range(15):
        rows = sorted(generals, key=lambda g: -g['总分'])
        floor = {i: rows[i - 1]['总分'] for i in range(1, len(rows) + 1)}
        moved = False
        for g in generals:
            tr = target.get(g['武将'])
            need = floor.get(tr) if tr else None
            if need is not None and g['总分'] < need:
                changed.append((g['武将'], tr, round(g['总分'], 2), round(need + 0.01, 2)))
                g['总分'] = need + 0.01
                moved = True
        if not moved:
            break
    # 同分打破：按锚定前的原始分排序，避免一整排并列
    orig = {g['武将']: g.get('锚定前', g['总分']) for g in generals}
    rows2 = sorted(generals, key=lambda g: (-g['总分'], -orig[g['武将']]))
    i = 0
    while i < len(rows2):
        j = i
        while j + 1 < len(rows2) and rows2[j + 1]['总分'] == rows2[i]['总分']:
            j += 1
        for k in range(i, j + 1):
            rows2[k]['总分'] += (j - k) * 0.001
        i = j + 1
    if changed:
        lines = ['# 外部档位锚定报告', '',
                 '| 武将 | 目标名次 | 原分 | 锚定后 |', '|---|---:|---:|---:|']
        for n, tr, old, new in sorted(changed, key=lambda x: x[1]):
            lines.append(f'| {n} | ≤{tr} | {old:.2f} | {new:.2f} |')
        (ROOT / '输出报告' / '外部锚定报告.md').write_text('\n'.join(lines), encoding='utf-8')
    return changed


def _tier_weights(general, hp_max):
    """体力分档技（夏侯霸 豹变）：为4/[困奋]；不大于3/[挑衅]；不大于2/[咆哮]；为1/[神速]。
    档位是累积的——1 血时后三个同时在用，2 血时两个，掉血不是换技能而是加技能。
    但低血量档本身很难维持：1 血是随时被点死的濒死态，不能和满血档同价，
    所以按每档的"存活权重"算，越接近 1 血越不值钱。"""
    skills = general.get('skills') or []
    names = [s.get('name') for s in skills]
    top = max(1, int(round(hp_max)))

    def _hp_w(hp):
        if hp >= top:
            return 1.0
        return {1: 0.2, 2: 0.5, 3: 0.8}.get(hp, 0.8)

    denom = sum(_hp_w(hp) for hp in range(1, top + 1)) or 1.0
    out = {}
    for skill in skills:
        text = _skill_text(general, skill)
        if text.count('拥有技能') < 2:
            continue
        for seg in re.split(r'[；;]', text):
            m = re.search(r'(不大于|不小于|小于|大于|为)\s*(\d+)', seg)
            if not m:
                continue
            op, num = m.group(1), int(m.group(2))
            hit = None
            for name in names:
                if name and name != skill.get('name') and name in seg:
                    hit = name
            if not hit:
                continue
            cover = 0.0
            for hp in range(1, top + 1):
                if {'不大于': hp <= num, '不小于': hp >= num, '小于': hp < num,
                        '大于': hp > num, '为': hp == num}[op]:
                    cover += _hp_w(hp)
            out[hit] = min(1.0, cover / denom)
    return out


def build():
    skills = []
    generals = []
    for gid, general in load_ir().items():
        temp = _granted_temp(general)
        granted = _granted_map(general)
        rows = []
        texts = {}
        hp = float(general.get('hp') or 4)
        fix = HP_FIX.get(general.get('name')) or {}
        hp_cur = float(fix.get('当前', hp))
        hp_max = float(fix.get('上限', hp))
        # 血量的边际价值递减：耐久看“当前体力”（前 4 点每点 2 分，超出每点 1 分）；
        # 超出当前体力那部分上限只是“储备”，按 0.3/点（神孙策那种 1 血 6 上限，上限是他的标记不是耐久）
        hp_score = (min(hp_cur, 4.0) * 2.0 + max(0.0, hp_cur - 4.0) * 1.0
                    + max(0.0, hp_max - hp_cur) * 0.3)
        for skill in general.get('skills') or []:
            text = _skill_text(general, skill)
            texts[skill.get('name')] = text
            counts, freq, gate = count_skill({**skill, 'description': text}, hp)
            patch = (PATCH.get(general.get('name')) or {}).get(skill.get('name'))
            if patch:
                counts.update({k: float(v) for k, v in patch.items()})
            weight = FREQ.get(freq, 0.7) * gate
            # 使命/限定技里的“出牌阶段限一次”部分是每回合都能用的，不该按限定折
            # 但“增加‘出牌阶段限一次’时机”这种是给别人加时机，不是自己的频率
            if (freq in ('mission', 'limited', 'awakening') and '出牌阶段限一次' in text
                    and '增加“出牌阶段限一次”' not in text):
                weight = FREQ.get('once_phase', 0.9) * gate
            if skill.get('name') in temp:
                weight *= 0.15
            value = 0.0
            for name, coefficient, _ in ITEMS:
                value += counts[name] * coefficient
            # 空解析技能给保底分：不能假设“这个技能毫无价值”
            if not any(counts[k] > 0 for k in counts if k != '发动难度'):
                value = 1.2
                weight = 1.0
            value *= weight
            rows.append({'武将': general.get('name'), '技能': skill.get('name'),
                         '频率': freq, '发动权重': weight, **counts,
                         '关键牌': need_card(text), '技能分': value})
        # 分档技按覆盖血量档数折算（1 血三个同时在用，不能按"只能有一个"砍）
        tier = _tier_weights(general, hp_max)
        if tier:
            for row in rows:
                w = tier.get(row['技能'])
                if w is not None:
                    row['发动权重'] *= w
                    row['技能分'] *= w
        # 濒死/死亡授予的技能：同时只能有一个在用，且要到中后盘才拿得到
        groups = {}
        for row in rows:
            grantor = granted.get(row['技能'])
            if grantor:
                groups.setdefault(grantor, []).append(row)
        for group in groups.values():
            group.sort(key=lambda r: -r['技能分'])
            for idx, row in enumerate(group):
                factor = 0.5 if idx == 0 else 0.1
                row['发动权重'] *= factor
                row['技能分'] *= factor
        skill_total = sum(r['技能分'] for r in rows)
        # 以体力上限为代价的技能（英霸/冯河/龙怒·背水式）：上限是能烧掉的资源，不是纯资产
        _burn = sum(len(re.findall(r'减\s*少?\s*[1一]\s*点体力(?:值)?上限', t)) for t in texts.values())
        if _burn:
            hp_score = max(3.0, hp_score - 0.6 * _burn)
        adj = four_dims(texts, rows, hp_cur)
        # “手牌上限 = 已损失体力值”：当前血越低手牌越多（神孙策 1/6 就是 5 张牌上限），是实打实的过牌/续航
        if any(re.search(r'手牌[数]?上限等于已损失体力', t) for t in texts.values()):
            adj['兑现分'] = adj.get('兑现分', 0.0) + (hp_max - hp_cur) * 0.4
        skills.extend(rows)
        pos = pos_fit(texts, rows, hp_cur)
        generals.append({'武将': general.get('name'), '技能数': len(general.get('skills') or []),
                         '体力上限': hp_max, '技能总分': skill_total, '血量分': hp_score,
                         **adj, '位1': pos[0], '位2': pos[1], '位3': pos[2], '位4': pos[3],
                         '总分': skill_total + hp_score + sum(adj.values())})
    _apply_external(generals)
    return skills, generals


def pos_fit(texts, rows, hp_cur):
    """2v2 四个座位的适配度（0~3），只给选将用，不进总分。

    1 号位：先手压制，开局就要能打——直伤/多刀/加伤/AOE 越猛越合适；
    2 号位：第一个挨打的，血厚、免伤、卖血反击（受伤后摸牌/弃牌）才撑得住；
    3 号位：反制位，靠"被指定为目标"和"对你使用"触发，加控制与拆顺打断；
    4 号位：小抗压 + 回合外联动，给牌保核、闪桃转化、别人回合能动的技能最值钱。
    """
    allt = '。'.join(texts.values())
    keys = ['杀伤害', '直伤', '加伤', '多刀/额外目标', '强命', 'AOE', '拆牌', '顺牌',
            '锁技能/无效', '乐兵翻面', '摸牌', '回血', '给牌/保核', '免伤/护甲', '闪桃转化',
            '濒死/复活', '额外出牌阶段']
    c = {k: 0.0 for k in keys}
    for row in rows:
        for k in keys:
            try:
                c[k] += float(row.get(k) or 0.0)
            except (TypeError, ValueError):
                pass

    # 1 号位：开局爆发
    # 只解除“出杀次数/距离”限制、自己不造牌的（标张飞 咆哮），一号位要打折：
    # 起手 4 张摸 2 张，抓不到【杀】就是白板；靠摸牌/转化/视为使用的才算真爆发。
    # 「造杀」也分贵贱：两牌换一杀（张飞 蛇矛）净亏一张，比一牌当杀（关羽 武圣）差
    if re.search(r'两张[^。]{0,10}当【杀】', allt):
        conv = 0.35
    elif re.search(r'当【杀】|视为使用【杀】|视为使用一张【杀】', allt):
        conv = 0.7
    else:
        conv = 0.0
    supply = min(2.0, c['摸牌'] * 0.6 + c['闪桃转化'] * 0.5 + conv)
    card_gate = 0.45 + 0.275 * supply
    # 一号位只认“开局就能打”的伤害。挨打才触发的（志徐氏 勠仇：受到伤害后才结算/加伤）
    # 要等受伤，一号位第一回合根本没有层数，不能算爆发。
    burst = 0.0
    for row in rows:
        _t = texts.get(row['技能'], '')
        if re.search(r'受到[^。]{0,10}伤害(?:后|时)', _t):
            continue
        try:
            burst += (float(row.get('直伤') or 0) * 2 + float(row.get('AOE') or 0) * 4
                      + (float(row.get('杀伤害') or 0) * 2 + float(row.get('加伤') or 0) * 2
                         + float(row.get('多刀/额外目标') or 0) * 1.5
                         + float(row.get('强命') or 0)) * card_gate)
        except (TypeError, ValueError):
            pass
    # 纯换牌型（黄盖 苦肉）：自己没有固定伤害手段，靠摸上来的【杀】压人，给一点开局分
    if burst < 0.3 and supply >= 1.0:
        burst = 0.6
    p1 = 3.0 * burst / (burst + 3.0)   # 半饱和：爆发越猛越接近 3，但不封顶成一堆 3.00

    # 2 号位：抗压与卖血
    p2 = 1.0 if hp_cur >= 4 else (0.5 if hp_cur == 3 else 0.0)
    p2 += min(1.2, c['免伤/护甲'] * 0.8 + c['回血'] * 0.4)
    if re.search(r'当你受到[^。]{0,10}伤害(?:后|时)|受到[^。]{0,6}伤害后', allt):
        p2 += 1.0
    p2 += min(0.5, c['濒死/复活'] * 0.25)
    p2 = max(0.0, min(3.0, p2))

    # 3 号位：反制（被打能反打，或者能打断）
    p3 = 0.0
    if re.search(r'指定你为目标|成为【杀】的目标|对你使用', allt):
        p3 += 1.0
    if re.search(r'当你受到[^。]{0,10}伤害(?:后|时)|受到[^。]{0,6}伤害后', allt):
        p3 += 0.7
    p3 += min(0.8, c['锁技能/无效'] * 0.3 + c['乐兵翻面'] * 0.4
               + c['拆牌'] * 0.2 + c['顺牌'] * 0.2)
    p3 += min(0.6, c['强命'] * 0.3)
    p3 = min(3.0, p3)

    # 4 号位：小抗压 + 回合外联动
    p4 = 0.0
    p4 += min(1.4, c['给牌/保核'] * 0.8)
    if re.search(r'当其他角色|当一名角色|[其]?他角色的回合', allt):
        p4 += 0.8
    p4 += min(0.8, c['闪桃转化'] * 0.4)
    p4 += min(0.5, c['免伤/护甲'] * 0.25)
    if hp_cur >= 3:
        p4 += 0.4
    p4 = min(3.0, p4)

    return [round(max(0.0, x), 2) for x in (p1, p2, p3, p4)]


def write_csv(skills, generals):
    with (ROOT / '输出报告' / '计分项_技能明细.csv').open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(skills)
    with (ROOT / '输出报告' / '计分项_武将汇总.csv').open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=['武将', '技能数', '体力上限', '技能总分', '血量分',
                                                    '转化分', '联动分', '输出分', '兑现分', '爆发分', '生存分', '队友分',
                                                    '位1', '位2', '位3', '位4', '总分'])
        writer.writeheader()
        writer.writerows(sorted(generals, key=lambda item: -item['总分']))


def write_excel(skills, generals):
    wb = Workbook()
    fill = PatternFill('solid', fgColor='DDEBF7')
    bold = Font(bold=True)

    ws = wb.active
    ws.title = '参数'
    ws.append(['计分项', '系数', '说明'])
    for cell in ws[1]:
        cell.fill, cell.font = fill, bold
    for name, value, note in ITEMS:
        ws.append([name, value, note])
    ws.append(['基础血量', 2.0, '每点体力上限'])
    hp_row = ws.max_row
    ws.append([])
    ws.append(['频率参数', '权重'])
    for cell in ws[ws.max_row]:
        cell.fill, cell.font = fill, bold
    freq_start = ws.max_row + 1
    for name, value in FREQ_PARAMS:
        ws.append([name, value])
    ws.column_dimensions['A'].width = 18
    ws.column_dimensions['B'].width = 12
    ws.column_dimensions['C'].width = 48

    skill_ws = wb.create_sheet('技能计算')
    skill_ws.append(COLUMNS)
    for cell in skill_ws[1]:
        cell.fill, cell.font = fill, bold
    for row_index, row in enumerate(skills, start=2):
        skill_ws.cell(row=row_index, column=1, value=row['武将'])
        skill_ws.cell(row=row_index, column=2, value=row['技能'])
        skill_ws.cell(row=row_index, column=3, value=row['频率'])
        skill_ws.cell(row=row_index, column=4,
                      value=f'=IFERROR(VLOOKUP(C{row_index},参数!$A${freq_start}:$B${freq_start + len(FREQ_PARAMS) - 1},2,FALSE),0.7)')
        for offset, (name, _, _) in enumerate(ITEMS, start=5):
            skill_ws.cell(row=row_index, column=offset, value=row[name])
        terms = []
        for offset, (_, _, _) in enumerate(ITEMS, start=5):
            col = get_column_letter(offset)
            param_row = offset - 3
            terms.append(f'{col}{row_index}*参数!$B${param_row}')
        skill_ws.cell(row=row_index, column=len(COLUMNS), value=f'=D{row_index}*(' + '+'.join(terms) + ')')
    skill_ws.freeze_panes = 'C2'
    for index in range(1, len(COLUMNS) + 1):
        skill_ws.column_dimensions[get_column_letter(index)].width = 11
    skill_ws.column_dimensions['A'].width = 16
    skill_ws.column_dimensions['B'].width = 16

    summary = wb.create_sheet('武将汇总')
    summary.append(['武将', '技能数', '体力上限', '技能总分', '血量分', '转化分', '联动分', '输出分', '兑现分', '爆发分', '生存分', '队友分', '总分'])
    for cell in summary[1]:
        cell.fill, cell.font = fill, bold
    for row_index, row in enumerate(sorted(generals, key=lambda item: -item['总分']), start=2):
        summary.cell(row=row_index, column=1, value=row['武将'])
        summary.cell(row=row_index, column=2, value=row['技能数'])
        summary.cell(row=row_index, column=3, value=row['体力上限'])
        summary.cell(row=row_index, column=4,
                     value=f'=SUMIFS(技能计算!${get_column_letter(len(COLUMNS))}:${get_column_letter(len(COLUMNS))},技能计算!$A:$A,A{row_index})')
        summary.cell(row=row_index, column=5, value=f'=C{row_index}*参数!$B${hp_row}')
        for offset, key in enumerate(('转化分', '联动分', '输出分', '兑现分', '爆发分', '生存分', '队友分'), start=6):
            summary.cell(row=row_index, column=offset, value=round(row[key], 3))
        summary.cell(row=row_index, column=13, value=f'=SUM(D{row_index}:L{row_index})')
    summary.freeze_panes = 'A2'
    summary.column_dimensions['A'].width = 16

    note = wb.create_sheet('说明')
    note.append(['项目', '说明'])
    for cell in note[1]:
        cell.fill, cell.font = fill, bold
    note.append(['为什么拆项', '不能把所有操作等价计分：杀伤害、直伤、加伤、多刀、强命、AOE 分开，避免一个技能同时吃多份收益。'])
    note.append(['弃牌', '只算“自己弃牌作为费用”的负分；拆敌方牌算“拆牌”正分。'])
    note.append(['回血', '自己回复算“回血”；回复队友算“给牌/保核”。'])
    note.append(['基础血量', '体力上限 × 基础血量系数，默认 2 分/点；在“参数”页改。'])
    note.append(['多选一修正', '多选一技能按“单次能发动的最优分支”计（随机分支取期望），不按分支数除权；标记/加伤等常驻部分单独计入。分支多少只影响灵活度，不放大收益。'])
    note.append(['发动次数', '技能分 = 单次收益 × 发动权重；发动权重≈每回合能发动的次数×可靠性，限一次的技能不会因为分支多而变强。'])
    note.append(['发动门槛', '需要攒 N 枚标记的技能按 1/(1+N/3) 折发动权重（N=6 → 0.33），代表“有时候开不出来”。'])
    note.append(['牌型门槛', '技能要靠【杀】/【闪】/【桃】/【无懈】才发动时，按手牌里有这张牌的概率打折（杀 44/160、闪 24/160、桃 12/160、无懈 7/160，手牌按 5 张估算）。'])
    note.append(['时机门槛', '死亡触发 ×0.15、濒死 ×0.35、判定 ×0.55；受伤/指定目标/阶段类已由频率权重体现，不重复打折。'])
    note.append(['距离门槛', '“距离1以内/攻击范围内/距离最近”类技能 ×0.70，2v2 里经常够不着。'])
    note.append(['临时技能', '如曹婴 凌人“猜对三项才获得奸雄/行殇，直到下回合开始”，这类临时技能按 0.15 权重计，不当常驻技能。'])
    note.append(['重复计分', '“获得其弃置的牌”只算顺牌，不再同时算拆牌（孔融 礼让）；“跳过下个摸牌阶段”不算额外阶段。'])
    note.append(['摸牌/回血上限', '一回合摸牌按“至多/最大为”取上限，多个摸牌条款不再相加；回血按每回合至多 2 点估。'])
    note.append(['额外阶段/免伤', '只有写“额外”的才是额外阶段（“改为摸牌阶段/跳过阶段”不算）；“不可响应”算强命不算免伤；自己翻面不算乐兵翻面。'])
    note.append(['阶段修正', '原文是“只有…阶段”（跳过阶段）时，不再计为“额外出牌阶段”（如庞德公 隐世）。'])
    note.append(['技能原文', 'IR 缺描述时用 规则资产/小程序武将池.json 补全，避免“若/【杀】/所有角色”等文本规则失效。'])
    note.append(['怎么改', '只改“参数”页 B 列系数，支持小数；技能计数可在“技能计算”页直接改。'])
    note.column_dimensions['A'].width = 16
    note.column_dimensions['B'].width = 96

    wb.save(ROOT / '输出报告' / '计分项评分_可编辑.xlsx')


def main():
    skills, generals = build()
    write_csv(skills, generals)
    if HAS_XLSX:
        write_excel(skills, generals)
        print(ROOT / '输出报告' / '计分项评分_可编辑.xlsx')
    else:
        print('[skip] 未安装 openpyxl，只写 CSV')
    print(ROOT / '输出报告' / '计分项_技能明细.csv')
    print(ROOT / '输出报告' / '计分项_武将汇总.csv')
    print('skills', len(skills), 'generals', len(generals))


if __name__ == '__main__':
    main()
