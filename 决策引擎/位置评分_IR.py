# -*- coding: utf-8 -*-
"""基于技能 IR 的四位置评分。

效果先换算成“牌值”，再按位置系数加权：
P1 压制/爆发；P2 抗压/卖血/防御；P3 支援/控制；P4 收尾/资源。
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

IR_FILE = ROOT / '输出报告' / '技能IR_353.json'

# 1 血 = 2 牌；其余按牌值
EFFECT_VALUE = {
    'damage': 2.0,
    'hp_loss': 2.0,
    'draw': 1.0,
    'heal': 2.0,
    'discard': 1.0,
    'steal': 1.0,
    'control': 2.0,
    'mark': 1.0,
    'phase': 2.0,
    'seat_swap': 2.0,
    'judge': 1.0,
    'resource': 1.0,
    'multi_target': 1.0,
    'protect': 2.0,
    'defense': 2.0,
    'conversion': 1.5,
    'force_hit': 2.0,
    'skill_gain': 1.0,
    'recast': 1.0,
    'move_card': 1.0,
    'gain_card': 1.0,
    'distance': 1.0,
    'utility': 0.5,
    'top_control': 1.5,
}

COST_VALUE = {'discard': 1.0, 'hp': 2.0, 'card': 1.0, 'strategy': 1.0}

TRIGGER_PROB = {
    'game_start': 0.9, 'prepare': 0.8, 'judge': 0.5, 'draw_phase': 0.7,
    'play_phase': 0.9, 'discard_phase': 0.7, 'end_phase': 0.8,
    'damaged': 0.5, 'damage_dealt': 0.5, 'use_card': 0.8, 'targeted': 0.7,
    'judge_result': 0.5, 'dying': 0.2, 'death': 0.1, 'phase_end': 0.6,
}

FREQ = {'limited': 0.25, 'mission': 0.5, 'awakening': 0.5, 'once_turn': 0.8,
        'once_phase': 0.8, 'once_round': 0.6, 'per_damage': 0.5,
        'passive': 0.8, 'active': 0.7}

POSITION = {
    'P1': {'damage': 1.3, 'hp_loss': 1.2, 'control': 1.2, 'draw': 0.8,
           'heal': 0.5, 'discard': 0.9, 'steal': 0.9, 'mark': 0.8,
           'phase': 1.1, 'seat_swap': 0.8, 'judge': 0.7, 'resource': 0.8,
           'multi_target': 1.2, 'protect': 0.7, 'defense': 0.7, 'damaged': 0.4},
    'P2': {'damage': 0.8, 'hp_loss': 0.8, 'control': 0.9, 'draw': 0.9,
           'heal': 1.3, 'discard': 1.0, 'steal': 1.0, 'mark': 1.1,
           'phase': 1.0, 'seat_swap': 0.7, 'judge': 1.0, 'resource': 0.9,
           'multi_target': 0.8, 'protect': 1.5, 'defense': 1.6, 'damaged': 1.6},
    'P3': {'damage': 0.7, 'hp_loss': 0.8, 'control': 1.3, 'draw': 1.1,
           'heal': 1.2, 'discard': 1.2, 'steal': 1.2, 'mark': 1.2,
           'phase': 1.3, 'seat_swap': 1.0, 'judge': 1.1, 'resource': 1.2,
           'multi_target': 1.0, 'protect': 1.1, 'defense': 1.0, 'damaged': 0.9},
    'P4': {'damage': 1.2, 'hp_loss': 1.2, 'control': 1.0, 'draw': 0.9,
           'heal': 0.7, 'discard': 1.0, 'steal': 1.0, 'mark': 1.0,
           'phase': 1.0, 'seat_swap': 0.9, 'judge': 0.8, 'resource': 1.0,
           'multi_target': 1.1, 'protect': 0.8, 'defense': 0.8, 'damaged': 0.7},
}


@lru_cache(maxsize=1)
def load_ir():
    return {row['id']: row for row in json.loads(IR_FILE.read_text(encoding='utf-8'))}


def trigger_probability(skill):
    events = skill.get('trigger') or []
    if not events:
        return 0.6
    return max(TRIGGER_PROB.get(event, 0.6) for event in events)


def skill_value(skill, seat):
    coeff = POSITION[seat]
    prob = trigger_probability(skill)
    frequency = FREQ.get(skill.get('frequency'), 0.7)
    duration = {'turn': 1.0, 'until_damage': 0.8}.get(skill.get('duration'), 1.0)
    sell_blood = 1.0
    if 'damaged' in (skill.get('trigger') or []):
        sell_blood = coeff['damaged']
    value = 0.0
    for effect in skill.get('effects') or []:
        kind = effect.get('type')
        value += EFFECT_VALUE.get(kind, 0) * effect.get('amount', 1) * coeff.get(kind, 1.0)
    for cost in skill.get('cost') or []:
        value -= COST_VALUE.get(cost.get('type'), 1.0) * cost.get('amount', 1)
    return value * prob * frequency * duration * sell_blood


def score_general(gid, seat):
    row = load_ir().get(gid)
    if not row:
        return 0.0
    value = row.get('hp', 4) * 1.5
    for skill in row.get('skills') or []:
        value += skill_value(skill, seat)
    return round(max(0.0, value), 2)


def all_scores(gid):
    return {seat: score_general(gid, seat) for seat in ('P1', 'P2', 'P3', 'P4')}


if __name__ == '__main__':
    rows = load_ir()
    print(json.dumps({'generals': len(rows), 'skills': sum(len(r['skills']) for r in rows.values())},
                     ensure_ascii=False))
    for name in ('谋张飞', '谋高顺', '极貂蝉', '郭嘉', '神太史慈'):
        gid = next((g for g, row in rows.items() if row.get('name') == name), None)
        if gid:
            print(name, all_scores(gid))
