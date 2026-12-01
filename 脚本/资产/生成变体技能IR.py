"""把覆盖率报表中 VARIANT（近似别名）的技能升级为独立 Skill IR。

做法：沿用基础技能的 type/effect/frequency，触发时机取变体技能在资产里的实际
事件集合（映射到标准时机 ID）；无法映射时回退基础技能时机。生成后这些技能
成为 EXACT IR（`variant_of` 标记来源），覆盖率报表中不再计入变体别名。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(r"D:\sgs")
ASSETS = ROOT / '规则资产'
IR = ASSETS / '技能IR.json'

EVENT_MAP = {
    'Damaged': 'Damaged', 'Damage': 'Damaged', 'DamageInflicted': 'DamageInflicted',
    'DamageCaused': 'DamageInflicted', 'DetermineDamageCaused': 'DamageInflicted',
    'CardUsing': 'CardUse', 'CardUse': 'CardUse', 'PreCardUse': 'CardUse',
    'TargetSpecifying': 'CardUse', 'TargetSpecified': 'CardUse',
    'TargetConfirming': 'CardUse', 'CardEffecting': 'CardEffect',
    'CardEffectCancelledOut': 'CardRespond', 'CardResponding': 'CardRespond',
    'AskForCardUse': 'CardRespond', 'AskForCardResponse': 'CardRespond',
    'EventPhaseStart': 'PhaseStart', 'PhaseStart': 'PhaseStart',
    'EventPhaseEnd': 'PhaseEnd', 'EventPhaseChanging': 'PhaseEnd',
    'TurnStart': 'TurnStart', 'TurnEnd': 'TurnEnd',
    'DrawNCards': 'DrawNCards', 'AfterCardsMove': 'CardsMove',
    'CardsMove': 'CardsMove', 'AfterDying': 'Death', 'Deathed': 'Death',
    'EnterDying': 'Death', 'PreHpRecover': 'HpChanged', 'HpRecover': 'HpChanged',
    'AskForRetrial': 'Retrial', 'FinishJudge': 'JudgeFinish',
    'GameStart': 'GameStart',
}


def main() -> int:
    skills_asset = json.loads((ASSETS / 'skills.json').read_text(encoding='utf-8'))['items']
    report = json.loads((ASSETS / '武将覆盖报表.json').read_text(encoding='utf-8'))
    data = json.loads(IR.read_text(encoding='utf-8'))
    ir_by_id = {row['id']: row for row in data['skills']}

    variants = []
    for general in report.get('generals') or []:
        for entry in general.get('skills') or []:
            if entry.get('alias_kind') == 'VARIANT' and entry.get('alias_of'):
                variants.append((entry['skill'], entry['alias_of']))

    added = 0
    skipped = []
    for variant_id, base_id in variants:
        if variant_id in ir_by_id:
            continue
        base = ir_by_id.get(base_id)
        row = skills_asset.get(variant_id) or {}
        if base is None:
            skipped.append(variant_id)
            continue
        timings = []
        for event in row.get('events') or ():
            mapped = EVENT_MAP.get(event)
            if mapped and mapped not in timings:
                timings.append(mapped)
        if not timings:
            timings = list(base.get('timings') or [])
        new_row = {
            'id': variant_id,
            'name_zh': row.get('name_zh') or base.get('name_zh'),
            'type': base['type'],
            'timings': timings,
            'frequency': base.get('frequency') or 'NONE',
            'description_zh': (row.get('name_zh') or variant_id)
                              + f'（{base.get("name_zh")}的扩展版本）',
            'variant_of': base_id,
            'source': 'freekill-variant',
            'schema': 'skill-ir/1',
        }
        if base.get('view_as'):
            new_row['view_as'] = base['view_as']
        if base.get('effect'):
            new_row['effect'] = base['effect']
        data['skills'].append(new_row)
        ir_by_id[variant_id] = new_row
        added += 1

    IR.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'新增变体 IR {added}，跳过 {skipped}，总计 {len(data["skills"])}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
