# -*- coding: utf-8 -*-
"""技能结构化 IR：把技能描述拆成触发/费用/目标/效果/持续/频率。

只做通用文本解析，不写武将名。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POOL_FILE = ROOT / '规则资产' / '小程序武将池.json'
SUPP_FILE = ROOT / '规则资产' / '补充武将.json'
OUT_FILE = ROOT / '输出报告' / '技能IR_353.json'
CURATED_GLOB = 'IR校对_*.json'

CN_NUM = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5,
          '六': 6, '七': 7, '八': 8, '九': 9}

EVENTS = [
    ('game_start', r'游戏开始时'),
    ('prepare', r'准备阶段'),
    ('judge', r'判定阶段'),
    ('draw_phase', r'摸牌阶段'),
    ('play_phase', r'出牌阶段'),
    ('discard_phase', r'弃牌阶段'),
    ('end_phase', r'结束阶段'),
    ('damaged', r'受到[^。]{0,12}伤害(?:后|时)'),
    ('damage_dealt', r'造成[^。]{0,12}伤害(?:后|时)'),
    ('use_card', r'(?:使用|打出)[^。]{0,12}牌(?:后|时)'),
    ('targeted', r'(?:成为|指定)[^。]{0,12}目标(?:后|时)'),
    ('judge_result', r'判定(?:牌|结果)'),
    ('dying', r'濒死'),
    ('death', r'死亡后'),
    ('phase_end', r'阶段结束时'),
]

COSTS = [
    ('discard', r'弃置\s*([一二两三四五六七八九十\d]+)\s*张'),
    ('hp', r'失去\s*([一二两三四五六七八九十\d]+)\s*点体力'),
    ('card', r'交给[^。]{0,8}一张'),
    ('strategy', r'消耗\s*([一二两三四五六七八九十\d]+)\s*点谋略值'),
]

EFFECTS = [
    ('damage', r'造成\s*([一二两三四五六七八九十\d]+)\s*点(?:火焰|雷电|雷|火)?伤害'),
    ('hp_loss', r'(?:令[^。]{0,8})?失去\s*([一二两三四五六七八九十\d]+)\s*点体力'),
    ('draw', r'摸\s*([一二两三四五六七八九十\d]+)\s*张'),
    ('heal', r'回复\s*([一二两三四五六七八九十\d]+)\s*点体力'),
    ('discard', r'弃置[^。]{0,8}([一二两三四五六七八九十\d]+)\s*张'),
    ('steal', r'获得[^。]{0,12}([一二两三四五六七八九十\d]+)\s*张'),
    ('control', r'非锁定技失效|不能使用|不能打出|无法使用|令之无效|无效'),
    ('conversion', r'当做|当作|视为[^。]{0,3}使用|当【'),
    ('force_hit', r'需两张【闪】|两张【闪】才能抵消|需打出两张【杀】'),
    ('skill_gain', r'获得以下一个技能|获得技能'),
    ('recast', r'重铸'),
    ('move_card', r'移动[^。]{0,10}牌'),
    ('gain_card', r'获得[^。]{0,12}张牌'),
    ('top_control', r'观看牌堆顶'),
    ('mark', r'标记|“([^”]+)”'),
    ('phase', r'额外出牌阶段|额外回合|跳过[^。]{0,12}阶段'),
    ('seat_swap', r'交换座次|交换位置'),
    ('judge', r'判定'),
    ('resource', r'谋略值'),
    ('multi_target', r'额外指定|至多\s*([一二两三四五六七八九十\d]+)\s*名|所有其他角色'),
    ('protect', r'防止[^。]{0,8}伤害|抵消'),
    ('defense', r'不能成为[^。]{0,12}目标|不能使用或打出'),
]

FREQUENCY = [
    ('limited', r'限定技'),
    ('mission', r'使命技'),
    ('awakening', r'觉醒技'),
    ('once_turn', r'每回合限一次|每回合一次'),
    ('once_phase', r'出牌阶段限一次|出牌阶段各限一次'),
    ('once_round', r'每轮限一次|每轮每名角色限一次'),
    ('per_damage', r'受到[^。]{0,8}伤害后'),
    ('passive', r'锁定技'),
]


def amount(token) -> int:
    if not token:
        return 1
    token = str(token).strip()
    if token.isdigit():
        return int(token)
    return CN_NUM.get(token, 1)


def _load_supplement():
    if not SUPP_FILE.exists():
        return []
    try:
        data = json.loads(SUPP_FILE.read_text(encoding='utf-8-sig'))
    except Exception:
        return []
    return data if isinstance(data, list) else data.get('generals', [])


@lru_cache(maxsize=1)
def load_pool():
    raw = json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))
    rows = raw['generals'] if isinstance(raw, dict) else raw
    pool = {row['id']: row for row in rows}
    for row in _load_supplement():
        pool[row['id']] = row
    return pool


def skill_text(skill) -> str:
    return str(skill.get('description') or '')


def parse_skill(skill) -> dict:
    text = skill_text(skill)
    trigger = [name for name, pattern in EVENTS if re.search(pattern, text)]
    cost = []
    for name, pattern in COSTS:
        match = re.search(pattern, text)
        if match:
            value = amount(match.group(1)) if match.groups() else 1
            cost.append({'type': name, 'amount': value})
    effects = []
    for name, pattern in EFFECTS:
        if name in ('mark', 'multi_target'):
            continue
        for match in re.finditer(pattern, text):
            value = 1
            if match.groups():
                value = amount(match.group(1))
            effects.append({'type': name, 'amount': value})
    if re.search(r'伤害值\+1|伤害\+1', text):
        effects.append({'type': 'damage_bonus', 'amount': 1})
    if re.search(r'摸X张|摸等量|摸至|补至', text):
        effects.append({'type': 'draw', 'amount': 2})
    if re.search(r'回复X点', text):
        effects.append({'type': 'heal', 'amount': 2})
    marks = sorted(set(re.findall(r'“([^”]+)”标记', text)))
    if '标记' in text:
        effects.append({'type': 'mark', 'amount': max(1, len(marks))})
    multi = (re.search(r'额外指定\s*([一二两三四五六七八九十\d]+)\s*个目标', text) or
             re.search(r'至多\s*([一二两三四五六七八九十\d]+)\s*名其他角色', text))
    extra_target = re.search(r'多选择一个目标|额外指定\\s*[一二两三四五六七八九十\\d]+\\s*个目标', text)
    if extra_target and not multi:
        effects.append({'type': 'multi_target', 'amount': 1})
    if multi:
        effects.append({'type': 'multi_target', 'amount': amount(multi.group(1))})
    if re.search(r'非锁定技失效|不能使用或打出|不能使用【闪】', text):
        if not any(item['type'] == 'control' for item in effects):
            effects.append({'type': 'control', 'amount': 1})
    unique = []
    seen_effects = set()
    for effect in effects:
        key = (effect['type'], effect['amount'])
        if key not in seen_effects:
            seen_effects.add(key)
            unique.append(effect)
    effects = unique
    if not effects:
        fallback = [('draw', ('摸', '获得')), ('damage', ('伤害',)),
                    ('discard', ('弃置',)), ('heal', ('回复',)),
                    ('defense', ('不能成为', '无效', '防止')),
                    ('distance', ('距离',)), ('mark', ('标记', '记录'))]
        for kind, words in fallback:
            if any(word in text for word in words):
                effects = [{'type': kind, 'amount': 1}]
                break
        if not effects:
            effects = [{'type': 'utility', 'amount': 1}]
    frequency = next((name for name, pattern in FREQUENCY if re.search(pattern, text)), 'active')
    duration = 'turn' if '本回合' in text else ('until_damage' if '直到' in text else 'instant')
    targets = []
    if '所有其他角色' in text or '所有角色' in text:
        targets.append('all')
    if '一名其他角色' in text or '目标角色' in text:
        targets.append('other')
    if '你' in text:
        targets.append('self')
    return {'name': skill.get('name'), 'description': text,
            'trigger': trigger, 'cost': cost, 'effects': effects,
            'frequency': frequency, 'duration': duration, 'targets': targets}


def load_curated():
    rows = []
    for path in sorted((ROOT / '规则资产').glob(CURATED_GLOB)):
        try:
            data = json.loads(path.read_text(encoding='utf-8-sig'))
        except Exception:
            continue
        if isinstance(data, list):
            rows.extend(data)
    return {row['id']: row for row in rows if row.get('id')}


def load_ir():
    return {row['id']: row for row in json.loads(OUT_FILE.read_text(encoding='utf-8'))}


def _enrich_curated(gid, row):
    pool = load_pool()[gid]
    originals = {skill.get('name'): skill for skill in (pool.get('skills') or [])}
    for skill in row.get('skills') or []:
        original = originals.get(skill.get('name'))
        if not original:
            continue
        auto = parse_skill(original)
        existing = {(item.get('type'), item.get('amount')) for item in skill.get('effects') or []}
        for effect in auto.get('effects') or []:
            key = (effect.get('type'), effect.get('amount'))
            if key not in existing:
                skill.setdefault('effects', []).append(effect)
                existing.add(key)
    return row


def parse_general(gid) -> dict:
    curated = load_curated()
    if gid in curated:
        return _enrich_curated(gid, curated[gid])
    row = load_pool()[gid]
    skills = []
    seen = set()
    for skill in row.get('skills') or []:
        if skill.get('name') and skill.get('description') and skill['name'] not in seen:
            seen.add(skill['name'])
            skills.append(parse_skill(skill))
    return {'id': gid, 'name': row.get('name'), 'hp': row.get('hp') or 4,
            'skills': skills}


def build_all():
    pool = load_pool()
    data = [parse_general(gid) for gid in pool]
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    return data


if __name__ == '__main__':
    rows = build_all()
    print(json.dumps({'out': str(OUT_FILE), 'generals': len(rows),
                      'skills': sum(len(row['skills']) for row in rows)}, ensure_ascii=False))
    for row in rows[:3]:
        print(json.dumps(row, ensure_ascii=False)[:600])
