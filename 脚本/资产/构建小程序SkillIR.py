"""按「微信小游戏」武将原文构建小程序 Skill IR（规则资产/小程序SkillIR.json）。

- 目标范围：小程序武将池（351 将 / 706 技能段）；
- 每个技能按名称生成条目；同名但描述不同的版本差异技能生成独立变体条目
  （id = 技能名#pack），保证「不同版本技能不一样」可追溯；
- 触发时机/类型/频率从原文关键词确定性推断（锁定技/出牌阶段/当你/视为…）；
- 若 FreeKill 已有同名技能 IR，则继承其 effect/view_as 作为基础语义（variant_of 标记），
  否则生成占位效果（kind=mini_<skill>），运行时未实现者保持 IR_ONLY。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / '规则资产'

TIMING_KEYWORDS = [
    ('准备阶段', 'PhaseStart'), ('判定阶段', 'JudgeFinish'),
    ('摸牌阶段', 'DrawNCards'), ('出牌阶段', 'CardUse'),
    ('弃牌阶段', 'PhaseEnd'), ('结束阶段', 'PhaseEnd'),
    ('回合开始时', 'TurnStart'), ('回合结束时', 'TurnEnd'),
    ('受到伤害', 'Damaged'), ('造成伤害', 'DamageInflicted'),
    ('使用【杀】', 'CardUse'), ('使用杀', 'CardUse'),
    ('打出【闪】', 'CardRespond'), ('成为【杀】的目标', 'CardRespond'),
    ('判定牌', 'JudgeFinish'), ('失去装备', 'CardsMove'),
    ('失去最后', 'CardLost'), ('死亡', 'Death'), ('濒死', 'Death'),
    ('游戏开始时', 'GameStart'), ('出牌阶段限一次', 'CardUse'),
]
LOCKED_HINTS = ('锁定技',)
ACTIVE_HINTS = ('出牌阶段', '限一次', '你可以')
VIEW_AS_RE = re.compile(r'(?:将|把)(.{0,30}?)当(?:作|成)?[【]?([^】\s，。]+)[】]?(?:使用|打出)')


def infer_type(description: str) -> str:
    if any(hint in description for hint in LOCKED_HINTS):
        return 'LOCKED'
    if VIEW_AS_RE.search(description):
        return 'VIEW_AS'
    if ('你可' in description or '你可以' in description) and not (
            '当你' in description or '每当' in description):
        return 'ACTIVE'
    if '出牌阶段' in description and ('可以' in description or '你可' in description):
        return 'ACTIVE'
    if '当你' in description or '每当' in description or '后，你' in description:
        return 'TRIGGER'
    if '出牌阶段' in description:
        return 'ACTIVE'
    return 'TRIGGER'


def infer_timings(description: str) -> list[str]:
    timings = []
    for keyword, timing in TIMING_KEYWORDS:
        if keyword in description and timing not in timings:
            timings.append(timing)
    if not timings:
        timings = ['CardUse']
    return timings


def infer_frequency(description: str) -> str:
    if '锁定技' in description:
        return 'COMPULSORY'
    if '每回合限一次' in description or '每回合一次' in description:
        return 'ONCE_PER_TURN'
    if '每阶段限一次' in description or '出牌阶段限一次' in description:
        return 'ONCE_PER_TURN'
    return 'NONE'


def main() -> int:
    pool = json.loads((ASSETS / '小程序武将池.json').read_text(encoding='utf-8'))
    fk_ir = json.loads((ASSETS / '技能IR.json').read_text(encoding='utf-8'))['skills']
    fk_by_name: dict[str, dict] = {}
    for row in fk_ir:
        name = row.get('name_zh')
        if name and name not in fk_by_name:
            fk_by_name[name] = row

    # 统计同名技能的描述版本，决定是否需要变体 id
    variants: dict[str, set[str]] = {}
    for general in pool.get('generals') or []:
        for skill in general.get('skills') or []:
            name = skill.get('name')
            if name:
                variants.setdefault(name, set()).add(
                    (skill.get('description') or '').strip())

    rows: dict[str, dict] = {}
    stats = {'generals': 0, 'skill_segments': 0, 'entries': 0,
             'inherited_from_freekill': 0, 'inferred_only': 0,
             'variant_entries': 0}
    for general in pool.get('generals') or []:
        stats['generals'] += 1
        for skill in general.get('skills') or []:
            name = skill.get('name')
            if not name:
                continue
            stats['skill_segments'] += 1
            description = (skill.get('description') or '').strip()
            has_variance = len(variants.get(name, set())) > 1
            entry_id = f'{name}#{general["pack"]}' if has_variance else name
            if entry_id in rows:
                continue
            base = fk_by_name.get(name)
            skill_type = infer_type(description)
            row = {
                'id': entry_id,
                'name_zh': name,
                'type': skill_type,
                'timings': infer_timings(description),
                'frequency': infer_frequency(description),
                'description_zh': description,
                'source': 'mini-program-source',
                'mini_pack': general['pack'],
                'mini_general': general['name'],
            }
            if base is not None:
                for key in ('effect', 'view_as'):
                    if base.get(key):
                        row[key] = base[key]
                row['variant_of'] = base.get('id')
                if has_variance or base.get('id') != entry_id:
                    row['variant_of'] = base.get('id')
                stats['inherited_from_freekill'] += 1
            else:
                row['effect'] = {'kind': f'mini_{re.sub(r"[^a-z0-9_]", "_", name.lower())}'}
                stats['inferred_only'] += 1
            if has_variance:
                stats['variant_entries'] += 1
            rows[entry_id] = row
    stats['entries'] = len(rows)
    payload = {
        'schema': 'mini-skill-ir/1',
        'source': '武将原始信息（微信小游戏武将原文）',
        'stats': stats,
        'skills': sorted(rows.values(), key=lambda row: row['id']),
    }
    out = ASSETS / '小程序SkillIR.json'
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=False))
    print('-> 规则资产/小程序SkillIR.json')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
