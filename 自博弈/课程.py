# -*- coding: utf-8 -*-
"""分阶段训练课程配置：武将池、牌堆、门禁阈值。

阶段 1-4 用 4 血白板将（无技能），牌堆逐阶段加入；阶段 5 回到标包 26 将 + 160 张全牌堆。
所有阶段共用同一套规则引擎，只改变可用牌和武将技能，便于逐步验证。
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DECK = ROOT / '卡牌数据' / 'golden_2v2.json'
BLANK_MODEL_DIR = ROOT / '输出报告' / '课程' / '_白板模型'

BASE_BASIC = ['杀', '闪', '桃']
BASIC_TRICKS = ['无中生有', '过河拆桥', '顺手牵羊', '南蛮入侵', '万箭齐发', '决斗', '无懈可击']
ADVANCED_TRICKS = ['火攻', '借刀杀人', '铁索连环', '五谷丰登', '桃园结义', '乐不思蜀', '兵粮寸断', '闪电', '酒']


def _equipment_names():
    from 世界模型.card_models import rule_for
    data = json.loads(GOLDEN_DECK.read_text(encoding='utf-8'))
    names = []
    for copy in data['copies']:
        name = copy['printed_name']
        if name in names:
            continue
        try:
            category = (rule_for(name) or {}).get('category') or ''
        except KeyError:
            continue
        if any(tag in category for tag in ('武器', '防具', '坐骑')):
            names.append(name)
    return names


EQUIPMENT = _equipment_names()
BASIC_COUNTS = {'杀': 30, '闪': 12, '桃': 6}
TRICK_COUNTS = {'无中生有': 4, '过河拆桥': 3, '顺手牵羊': 3, '南蛮入侵': 3,
                '万箭齐发': 2, '决斗': 3, '无懈可击': 4}
EQUIPMENT_COUNTS = {name: 1 for name in EQUIPMENT}
ADVANCED_COUNTS = {'火攻': 3, '借刀杀人': 3, '铁索连环': 6, '五谷丰登': 2,
                   '桃园结义': 1, '乐不思蜀': 3, '兵粮寸断': 2, '闪电': 2, '酒': 5}

STAGES = {
    1: {
        'name': '阶段1 白板·基础牌',
        'generals': 'blank',
        # 只保留少量闪/桃，否则 4 血白板会陷入“杀→闪/桃→再杀”的无限循环
        'deck': {'杀': 30, '闪': 10, '桃': 4},
        'target_games': 600,
        'explore': 0.02,
        'max_steps': 1200,
        'required_per_game': {'杀': 1.0, '闪': 0.3, '桃': 0.05},
        'gate': {'finish': 0.99, 'errors': 0, 'win_min': 0.40, 'win_max': 0.60},
        'note': '验证出杀/出闪/濒死求桃与胜负判定；没有锦囊、装备、技能。',
    },
    2: {
        'name': '阶段2 白板·普通锦囊',
        'generals': 'blank',
        'deck': {**BASIC_COUNTS, **TRICK_COUNTS},
        'target_games': 800,
        'explore': 0.05,
        'max_steps': 2500,
        'required_per_game': {'过河拆桥': 0.10, '顺手牵羊': 0.10, '南蛮入侵': 0.05,
                              '万箭齐发': 0.05, '决斗': 0.05, '无中生有': 0.10},
        'gate': {'finish': 0.99, 'errors': 0, 'win_min': 0.40, 'win_max': 0.60},
        'note': '验证锦囊的目标选择、无懈链、AOE 响应；南蛮/万箭/决斗需要老师会估值，否则门禁会卡住。',
    },
    3: {
        'name': '阶段3 白板·装备',
        'generals': 'blank',
        'deck': {**BASIC_COUNTS, **TRICK_COUNTS, **EQUIPMENT_COUNTS},
        'target_games': 800,
        'explore': 0.08,
        'max_steps': 2800,
        'required_per_game': {'__装备__': 0.8},
        'gate': {'finish': 0.99, 'errors': 0, 'win_min': 0.40, 'win_max': 0.60},
        'note': '验证装备栏、攻击距离、防具和武器效果；装备使用率要求按“全部装备合计”另算软指标。',
    },
    4: {
        'name': '阶段4 白板·全部锦囊',
        'generals': 'blank',
        'deck': {**BASIC_COUNTS, **TRICK_COUNTS, **EQUIPMENT_COUNTS, **ADVANCED_COUNTS},
        'target_games': 1000,
        'explore': 0.10,
        'max_steps': 3000,
        'required_per_game': {'火攻': 0.02, '借刀杀人': 0.02, '__延时__': 0.08, '酒': 0.03},
        'gate': {'finish': 0.99, 'errors': 0, 'win_min': 0.40, 'win_max': 0.60},
        'note': '验证火攻支付、延时锦囊判定与跳过阶段、酒杀；这些牌出现率低，需要足够局数。',
    },
    5: {
        'name': '阶段5 标将·全牌堆',
        'generals': '标',
        'deck': None,
        'target_games': 1500,
        'explore': 0.06,
        'max_steps': 4000,
        'required_per_game': {},
        'gate': {'finish': 0.99, 'errors': 0, 'win_min': 0.40, 'win_max': 0.60},
        'note': '26 个标将 + 160 张全牌堆，沿用训练课程阶段 1 的验收标准。',
    },
}


def stage_config(stage):
    if stage not in STAGES:
        raise SystemExit(f'未知阶段：{stage}（可选 1-5）')
    return STAGES[stage]


def deck_names_of(stage):
    return stage_config(stage)['deck']


def deck_counter(stage):
    """该阶段牌堆的期望张数（按卡牌名统计），用于牌堆校验。"""
    names = deck_names_of(stage)
    data = json.loads(GOLDEN_DECK.read_text(encoding='utf-8'))
    counter = Counter(copy['printed_name'] for copy in data['copies'])
    if names is None:
        return counter
    if isinstance(names, dict):
        # 配比不能超过实际牌堆张数；超过时按实际张数取小
        return Counter({name: min(count, counter.get(name, 0))
                        for name, count in names.items() if counter.get(name, 0) > 0})
    wanted = set(names)
    return Counter({name: count for name, count in counter.items() if name in wanted})


def ensure_blank_models(target_dir=None):
    """生成 4 个 4 血白板将的临时模型根目录，返回 (model_root, [模板 id...])。"""
    from 世界模型.runtime_compiler import digest

    root = Path(target_dir or BLANK_MODEL_DIR)
    (root / '训练').mkdir(parents=True, exist_ok=True)
    rows = []
    ids = []
    for index in range(1, 5):
        template = {
            'schema_version': 'runtime-character/1.0',
            'template_id': f'训练/白板{index}',
            'general_id': f'training.blank{index}',
            'execution_status': 'EXECUTABLE',
            'base_state': {'initial_hp': 3, 'max_hp': 3, 'initial_armor': 0,
                           'gender': 'male', 'faction': None},
            'skills': [],
        }
        rel = f'训练/白板{index}.json'
        (root / rel.replace('/', '\\')).write_text(
            json.dumps(template, ensure_ascii=False, indent=1), encoding='utf-8')
        rows.append({'template_id': template['template_id'], 'path': rel, 'sha256': digest(template)})
        ids.append(template['template_id'])
    (root / '运行角色索引.json').write_text(
        json.dumps({'characters': rows}, ensure_ascii=False, indent=1), encoding='utf-8')
    return root, ids
