"""我方技能目录与分类（主动/触发/锁定/转化），供决策层“会不会用技能”。"""
from __future__ import annotations

from collections.abc import Mapping

import json
from functools import lru_cache
from pathlib import Path

from sgs_core.decision.conversions import CONVERSION_RULES
from sgs_core.vision.skill_prompts import (catalog_skill, character_skill_data,
                                           parse_conversion_relations)

# 数据缺失时的兜底：常见“出牌阶段主动技”。
FALLBACK_ACTIVE = {
    '制衡', '反间', '突袭', '强袭', '离间', '缔盟', '奇袭', '乱击', '双雄',
    '驱虎', '奋音', '国色', '青囊', '过论', '结姻', '流离', '天香', '业炎',
}

LOCK_HINTS = ('锁定技', '锁定')
TRIGGER_HINTS = ('当你', '当一名', '当你受到', '受到伤害', '成为', '使用【',
                 '打出【', '判定', '摸牌阶段', '弃牌阶段', '结束阶段', '回合开始',
                 '回合结束', '一名角色', '每当')


IR_TYPE_MAP = {'VIEW_AS': 'CONVERT', 'LOCKED': 'LOCKED',
              'ACTIVE': 'ACTIVE_PLAY', 'TRIGGER': 'TRIGGER'}


@lru_cache(maxsize=1)
def ir_skill_types() -> dict:
    """从 规则资产/技能IR.json 读取技能中文名 -> 分类（资产优先）。"""
    path = Path(__file__).resolve().parents[2] / '规则资产' / '技能IR.json'
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    out = {}
    for row in payload.get('skills') or []:
        name = row.get('name_zh')
        kind = IR_TYPE_MAP.get(str(row.get('type') or ''))
        if name and kind:
            out[name] = kind
    return out


def classify_entry(entry):
    text = str(entry.get('source_text') or '')
    skill_class = str(entry.get('skill_class') or '')
    activation = str(entry.get('activation_type') or '').upper()
    if '锁定' in text or '锁定' in skill_class or 'LOCK' in activation:
        return 'LOCKED'
    if parse_conversion_relations(text):
        return 'CONVERT'
    if '出牌阶段' in text:
        return 'ACTIVE_PLAY'
    if any(hint in text for hint in TRIGGER_HINTS):
        return 'TRIGGER'
    return 'UNKNOWN'


def skill_catalog(frame):
    """frame → [{'name','type','source'}]（我方技能；去重、保持顺序）。"""
    frame = frame if isinstance(frame, Mapping) else {}
    board = frame.get('board') or {}
    general = board.get('SELF') or {}
    template_id = general.get('general_id')
    entries = {}
    for item in character_skill_data(template_id) or ():
        name = item.get('name')
        if name and name not in entries:
            entries[name] = classify_entry(item)
        if name:
            # 资产优先：技能 IR 给出的类型覆盖文本启发式
            entries[name] = ir_skill_types().get(name, entries[name])
    banner = frame.get('skill_banner') or {}
    names = []
    if isinstance(banner, Mapping):
        for row in banner.get('skills') or ():
            if isinstance(row, Mapping) and row.get('name'):
                names.append(str(row['name']))
    names.extend(str(name) for name in (frame.get('known_skill_names') or ()))
    ir_types = ir_skill_types()
    for name in names:
        if name in entries:
            continue
        item = catalog_skill(name) or {}
        if item:
            entries[name] = classify_entry({'source_text': item.get('description') or '',
                                            'skill_class': item.get('skill_class') or '',
                                            'activation_type': item.get('activation_type') or ''})
        if name in ir_skill_types():
            entries[name] = ir_skill_types()[name]
        elif name in CONVERSION_RULES:
            entries[name] = 'CONVERT'
        elif name in FALLBACK_ACTIVE:
            entries[name] = 'ACTIVE_PLAY'
        else:
            entries[name] = 'UNKNOWN'
    return [{'name': name, 'type': type_}
            for name, type_ in entries.items() if name]
