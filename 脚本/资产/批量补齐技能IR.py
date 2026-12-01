"""批量补齐缺失技能 IR（无基础 IR 的变体/专有技能）。

策略：从资产读取技能的事件集合，映射到标准时机 ID；
- 有事件 → TRIGGER（effect.kind 标记为 auto_<id>，运行时未实现，IR_ONLY）；
- 无事件 → ACTIVE（effect.kind=auto_active_<id>，IR_ONLY）；
- 全部标记 source=auto-generated，待人工校核后升级。
"""
from __future__ import annotations

import json
import re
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
    'AskForSkillInvoke': 'CardRespond',
    'EventPhaseStart': 'PhaseStart', 'PhaseStart': 'PhaseStart',
    'EventPhaseEnd': 'PhaseEnd', 'EventPhaseChanging': 'PhaseEnd',
    'TurnStart': 'TurnStart', 'TurnEnd': 'TurnEnd',
    'DrawNCards': 'DrawNCards', 'AfterCardsMove': 'CardsMove',
    'CardsMove': 'CardsMove', 'AfterDying': 'Death', 'Deathed': 'Death',
    'EnterDying': 'Death', 'PreHpRecover': 'HpChanged', 'HpRecover': 'HpChanged',
    'AskForRetrial': 'Retrial', 'FinishJudge': 'JudgeFinish',
    'GameStart': 'GameStart', 'AfterDamage': 'Damaged',
}


def safe_id(skill_id: str) -> str:
    return re.sub(r'[^a-z0-9_]+', '_', skill_id.lower())


def main() -> int:
    skills_asset = json.loads((ASSETS / 'skills.json').read_text(encoding='utf-8'))['items']
    report = json.loads((ASSETS / '武将覆盖报表.json').read_text(encoding='utf-8'))
    data = json.loads(IR.read_text(encoding='utf-8'))
    ir_ids = {row['id'] for row in data['skills']}

    missing: list[str] = []
    for general in report.get('generals') or []:
        if general.get('state') != 'PARTIAL_IR':
            continue
        for entry in general.get('skills') or []:
            if not entry.get('ir') and entry['skill'] not in ir_ids:
                missing.append(entry['skill'])
    # 可玩武将池优先：实机对局会遇到的武将技能必须全部 IR 化
    pool_path = ASSETS / '可玩武将池.json'
    if pool_path.exists():
        pool = json.loads(pool_path.read_text(encoding='utf-8')).get('generals') or []
        generals_asset = json.loads(
            (ASSETS / 'generals.json').read_text(encoding='utf-8')).get('items') or {}
        for gid in pool:
            row = generals_asset.get(gid) or {}
            for skill in row.get('skills') or ():
                base = str(skill).rstrip('&')
                if base and base not in ir_ids and base not in missing:
                    missing.append(base)
            # 引用存在但资产缺失的技能名（如动态生成技能）也补 IR 占位
            for skill in row.get('skills') or ():
                base = str(skill).rstrip('&')
                if base and base not in skills_asset and base not in missing:
                    missing.append(base)
            # 引用存在但资产缺失的技能名（如动态生成技能）也补 IR 占位
            for skill in row.get('skills') or ():
                base = str(skill).rstrip('&')
                if base and base not in skills_asset and base not in missing:
                    missing.append(base)
    missing = sorted(set(missing))

    added = 0
    for skill_id in missing:
        row = skills_asset.get(skill_id) or {}
        events = []
        for event in row.get('events') or ():
            mapped = EVENT_MAP.get(event)
            if mapped and mapped not in events:
                events.append(mapped)
        name_zh = row.get('name_zh') or skill_id
        if events:
            new_row = {
                'id': skill_id, 'name_zh': name_zh, 'type': 'TRIGGER',
                'timings': events, 'frequency': 'NONE',
                'effect': {'kind': f'auto_{safe_id(skill_id)}'},
                'description_zh': f'{name_zh}（自动生成 IR，待人工校核）',
                'source': 'auto-generated', 'schema': 'skill-ir/1',
            }
        else:
            new_row = {
                'id': skill_id, 'name_zh': name_zh, 'type': 'ACTIVE',
                'timings': ['CardUse'], 'frequency': 'ONCE_PER_TURN',
                'effect': {'kind': f'auto_active_{safe_id(skill_id)}'},
                'description_zh': f'{name_zh}（自动生成 IR，待人工校核）',
                'source': 'auto-generated', 'schema': 'skill-ir/1',
            }
        data['skills'].append(new_row)
        ir_ids.add(skill_id)
        added += 1

    IR.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'自动补齐 IR {added}，总计 {len(data["skills"])}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
