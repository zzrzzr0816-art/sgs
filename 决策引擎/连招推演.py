# -*- coding: utf-8 -*-
"""连招/爆发推演 v0：从技能描述识别“产出/消耗/增伤/额外使用”，推断同回合连招。

只做静态推演，不代替世界模型结算；用于选将评分和后续引擎模拟的第一层。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

POOL_FILE = ROOT / '规则资产' / '小程序武将池.json'
POOL = {row['id']: row for row in json.loads(POOL_FILE.read_text(encoding='utf-8-sig'))['generals']}

TAGS = {
    'wine': ('视为使用一张【酒】', '处于【酒】', '使用一张【酒】'),
    'slash': ('视为使用一张【杀】', '使用【杀】'),
    'extra_use': ('不计入次数', '无次数限制', '额外出牌'),
    'damage_boost': ('伤害+1', '伤害值+1', '伤害基数+1', '加伤'),
    'damage': ('造成', '伤害'),
    'draw': ('摸',),
    'discard_cost': ('弃置',),
    'nullify': ('无效',),
    'aoe': ('所有其他角色', '所有角色', '全场'),
    'mark_gain': ('获得', '标记'),
    'mark_spend': ('弃', '标记'),
    'force_slash': ('令其视为使用一张【杀】', '视为使用一张【杀】'),
    'extra_target': ('额外目标', '多选择', '目标数+1'),
    'response_deny': ('不能使用【闪】', '不能使用闪', '不能使用【桃】', '不能使用桃', '无效'),
    'control': ('无效', '不能使用', '翻面', '横置', '判定'),
    'heal': ('回复', '濒死'),
    'next_turn': ('下个回合', '下回合', '直到你的下个回合'),
    'end_phase': ('结束阶段', '回合结束时'),
    'delayed': ('判定区', '延时锦囊', '乐不思蜀', '兵粮寸断', '闪电'),
}


def skill_tags(text):
    found = set()
    for tag, words in TAGS.items():
        if tag == 'mark_gain':
            if '标记' in text and ('获得' in text or '得到' in text):
                found.add(tag)
        elif tag == 'mark_spend':
            if '标记' in text and ('弃' in text or '失去' in text):
                found.add(tag)
        elif any(word in text for word in words):
            found.add(tag)
    return found


@lru_cache(maxsize=None)
def infer(gid):
    skills = []
    for skill in (POOL.get(gid) or {}).get('skills') or []:
        text = str(skill.get('description') or '')
        skills.append({'name': skill.get('name'), 'text': text, 'tags': skill_tags(text)})
    chains = []
    for source in skills:
        for target in skills:
            if source is target:
                continue
            if 'wine' in source['tags'] and 'slash' in target['tags']:
                chains.append({'name': '酒杀爆发', 'path': [source['name'], target['name']],
                               'score': 2.0, 'note': '造酒→杀，单回合伤害翻倍'})
            if 'mark_gain' in source['tags'] and 'mark_spend' in target['tags']:
                chains.append({'name': '标记连招', 'path': [source['name'], target['name']],
                               'score': 1.2, 'note': '标记生成→消耗，攒资源打爆发'})
            if 'draw' in source['tags'] and 'discard_cost' in target['tags']:
                chains.append({'name': '过牌循环', 'path': [source['name'], target['name']],
                               'score': 0.8, 'note': '摸牌补费用，维持技能循环'})
            if 'nullify' in source['tags'] and 'damage' in target['tags']:
                chains.append({'name': '控制接伤害', 'path': [source['name'], target['name']],
                               'score': 0.8, 'note': '先无效再输出'})
            if 'control' in source['tags'] and 'damage' in target['tags']:
                chains.append({'name': '控制接伤害', 'path': [source['name'], target['name']],
                               'score': 0.7, 'note': '控制后接伤害'})
            if 'draw' in source['tags'] and 'damage' in target['tags']:
                chains.append({'name': '过牌接输出', 'path': [source['name'], target['name']],
                               'score': 0.6, 'note': '先找牌再输出'})
            if 'mark_gain' in source['tags'] and ('damage' in target['tags'] or 'aoe' in target['tags']):
                chains.append({'name': '标记蓄爆', 'path': [source['name'], target['name']],
                               'score': 0.9, 'note': '攒标记后转伤害'})
            if 'discard_cost' in source['tags'] and 'damage' in target['tags']:
                chains.append({'name': '弃牌换伤害', 'path': [source['name'], target['name']],
                               'score': 0.6, 'note': '用牌换输出'})
            if 'wine' in source['tags'] and 'damage' in target['tags'] and 'slash' not in target['tags']:
                chains.append({'name': '酒伤', 'path': [source['name'], target['name']],
                               'score': 1.0, 'note': '酒增伤后转伤害'})
    for skill in skills:
        tags = skill['tags']
        if 'extra_use' in tags and ('slash' in tags or 'damage' in tags):
            chains.append({'name': '多刀爆发', 'path': [skill['name']],
                           'score': 1.5, 'note': '同一回合多次出杀/额外结算'})
        if 'damage_boost' in tags and 'damage' in tags:
            chains.append({'name': '增伤爆发', 'path': [skill['name']],
                           'score': 1.3, 'note': '单次伤害被放大'})
        if 'aoe' in tags and 'damage' in tags:
            chains.append({'name': 'AOE 爆发', 'path': [skill['name']],
                           'score': 1.2, 'note': '多目标同时掉血'})
    # 去重
    unique = []
    seen = set()
    for chain in chains:
        key = (chain['name'], tuple(chain['path']))
        if key not in seen:
            seen.add(key)
            unique.append(chain)
    unique.sort(key=lambda item: -item['score'])
    cross = []
    for source in skills:
        for target in skills:
            if source is target:
                continue
            if 'mark_gain' in source['tags'] and 'mark_spend' in target['tags']:
                cross.append({'name': '跨回合蓄爆', 'path': [source['name'], target['name']],
                              'score': 1.0, 'note': '本回合攒标记，下回合消耗'})
            if 'end_phase' in source['tags'] and ('next_turn' in target['tags'] or 'damage' in target['tags']):
                cross.append({'name': '回合末铺垫', 'path': [source['name'], target['name']],
                              'score': 0.8, 'note': '结束阶段留下下回合资源'})
            if 'delayed' in source['tags'] and ('control' in target['tags'] or 'damage' in target['tags']):
                cross.append({'name': '延时控制/伤害', 'path': [source['name'], target['name']],
                              'score': 0.8, 'note': '判定区在后续回合兑现'})
            if 'next_turn' in source['tags'] and ('damage' in target['tags'] or 'aoe' in target['tags']):
                cross.append({'name': '下回合爆发', 'path': [source['name'], target['name']],
                              'score': 0.9, 'note': '本回合铺垫，下回合兑现'})
    cross_unique = []
    seen_cross = set()
    for chain in cross:
        key = (chain['name'], tuple(chain['path']))
        if key not in seen_cross:
            seen_cross.add(key)
            cross_unique.append(chain)
    cross_unique.sort(key=lambda item: -item['score'])
    all_tags = set().union(*(skill['tags'] for skill in skills)) if skills else set()
    if unique:
        plan = unique[0]['name']
    elif 'damage' in all_tags or 'aoe' in all_tags:
        plan = '输出压制'
    elif 'draw' in all_tags or 'discard_cost' in all_tags:
        plan = '过牌找牌'
    elif 'control' in all_tags or 'nullify' in all_tags:
        plan = '控制'
    elif 'heal' in all_tags:
        plan = '回复/防守'
    else:
        plan = '待定'
    has = lambda tag: any(tag in skill['tags'] for skill in skills)
    force_slash = sum(1 for skill in skills if 'force_slash' in skill['tags'])
    slash_count = 1 + force_slash + (1 if has('extra_use') else 0)
    wine_bonus = 1 if has('wine') else 0
    boost = sum(1 for skill in skills if 'damage_boost' in skill['tags'])
    targets = 2 if (has('extra_target') or has('aoe')) else 1
    burst_damage = slash_count * (1 + wine_bonus + boost) * targets
    lethal_pressure = min(1.0, burst_damage / 4 + (0.2 if has('response_deny') else 0))
    if slash_count >= 3 and wine_bonus:
        unique.insert(0, {'name': '三刀酒杀', 'path': ['多刀', '酒'], 'score': 3.0,
                          'note': f'约 {slash_count} 刀带酒，需对手 {slash_count} 张闪'})
    return {'general': (POOL.get(gid) or {}).get('name') or gid,
            'skills': [{'name': skill['name'], 'tags': sorted(skill['tags'])} for skill in skills],
            'chains': unique, 'plan': plan,
            'cross_turn': cross_unique,
            'cross_score': round(sum(chain['score'] for chain in cross_unique), 2),
            'burst': round(sum(chain['score'] for chain in unique), 2),
            'lethal': {'slash_count': slash_count, 'wine': wine_bonus,
                       'damage_boost': boost, 'targets': targets,
                       'burst_damage': burst_damage,
                       'required_dodges': slash_count,
                       'response_deny': has('response_deny'),
                       'lethal_pressure': round(lethal_pressure, 2)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--general', required=True)
    args = ap.parse_args()
    gid = args.general
    if gid not in POOL:
        gid = next((key for key, row in POOL.items() if row.get('name') == args.general), None)
    if not gid:
        raise SystemExit(f'找不到武将：{args.general}')
    print(json.dumps(infer(gid), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
