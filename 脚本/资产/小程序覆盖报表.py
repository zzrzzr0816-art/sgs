"""小程序武将池 vs 自有资产/IR 覆盖报表。

以 规则资产/小程序武将池.json（351 将，小程序原文）为准，核对：
- 技能名是否已有 Skill IR（按中文名）；
- 同名技能在不同版本（标/界/极/神/SP…）的描述是否不同（版本差异清单）；
- 小程序武将在 FreeKill 资产中的匹配情况（仅作参照，不作为目标）。
输出：规则资产/小程序覆盖报表.json
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / '规则资产'


def _official_adjustments_section() -> dict:
    adj_path = ASSETS / '官方技能调整.json'
    app_path = ASSETS / '官方调整应用报告.json'
    con_path = ASSETS / '建模一致性报告.json'
    if not adj_path.exists():
        return {}
    payload = json.loads(adj_path.read_text(encoding='utf-8'))
    items = payload.get('adjustments') or []
    applied = []
    if app_path.exists():
        applied = json.loads(app_path.read_text(encoding='utf-8')).get('applied') or []
    stale = []
    if con_path.exists():
        stale = json.loads(con_path.read_text(encoding='utf-8')).get('stale') or []
    return {
        'total': len(items),
        'pending': sum(1 for row in items if row.get('status') == 'pending'),
        'already_applied': sum(1 for row in items
                               if row.get('status') == 'already_applied'),
        'applied_now': len(applied),
        'stale_models': [row.get('template_id') for row in stale],
    }


def _execution_section() -> dict:
    path = ASSETS / '小程序建模覆盖.json'
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    return {'coverage_pct': data.get('coverage_pct'),
            'generals': data.get('generals'),
            'skills': data.get('skills')}


def main() -> int:
    pool = json.loads((ASSETS / '小程序武将池.json').read_text(encoding='utf-8'))
    ir = json.loads((ASSETS / '技能IR.json').read_text(encoding='utf-8'))['skills']
    generals = json.loads((ASSETS / 'generals.json').read_text(encoding='utf-8'))['items']

    ir_by_name: dict[str, dict] = {}
    for row in ir:
        name = row.get('name_zh')
        if name and name not in ir_by_name:
            ir_by_name[name] = row

    fk_names = {row.get('name_zh') for row in generals.values() if row.get('name_zh')}

    skill_variants: dict[str, list[dict]] = {}
    covered: set[str] = set()
    missing: dict[str, list[str]] = {}
    total_skills = 0
    for general in pool.get('generals') or []:
        for skill in general.get('skills') or []:
            name = skill.get('name')
            if not name:
                continue
            total_skills += 1
            skill_variants.setdefault(name, []).append({
                'general': general['id'],
                'description': skill.get('description'),
            })
            if name in ir_by_name:
                covered.add(name)
            else:
                missing.setdefault(name, []).append(general['id'])

    variance = {}
    for name, rows in skill_variants.items():
        descriptions = {row['description'] for row in rows}
        if len(descriptions) > 1:
            variance[name] = {'variants': len(descriptions),
                              'generals': [row['general'] for row in rows]}

    general_names = {row['name'] for row in pool.get('generals') or []}
    matched_generals = sorted(name for name in general_names if name in fk_names)
    unmatched_generals = sorted(name for name in general_names
                                if name not in fk_names)

    # 小程序 Skill IR 覆盖（变体感知：同名不同版本按 #pack 独立条目）
    mini_ir_path = ASSETS / '小程序SkillIR.json'
    mini_ir_payload = (json.loads(mini_ir_path.read_text(encoding='utf-8'))
                       if mini_ir_path.exists() else {})
    mini_ir = {row['id']: row for row in mini_ir_payload.get('skills') or []}
    mini_ir_by_name: dict[str, list[dict]] = {}
    for row in mini_ir.values():
        mini_ir_by_name.setdefault(row['name_zh'], []).append(row)
    entry_total = 0
    entry_ir = 0
    executable = 0
    for general in pool.get('generals') or []:
        for skill in general.get('skills') or []:
            name = skill.get('name')
            if not name:
                continue
            entry_total += 1
            if name in mini_ir_by_name:
                entry_ir += 1
                # 粗估可执行：有继承的 FreeKill effect 且类型非占位
                for row in mini_ir_by_name[name]:
                    effect = row.get('effect') or {}
                    if effect.get('kind') and not str(effect['kind']).startswith('mini_'):
                        executable += 1
                        break
    report = {
        'schema': 'mini-program-coverage/1',
        'source': '规则资产/小程序武将池.json（微信小游戏武将原文）',
        'pool': {
            'generals': len(pool.get('generals') or []),
            'skill_segments': total_skills,
            'unique_skill_names': len(skill_variants),
        },
        'ir_coverage': {
            'covered_unique_skills': len(covered),
            'missing_unique_skills': len(missing),
            'coverage_pct': round(100.0 * len(covered) /
                                  max(1, len(skill_variants)), 1),
            'missing_skill_names': sorted(missing),
        },
        'variance': {
            'count': len(variance),
            'skills': variance,
        },
        'mini_skill_ir': {
            'entries': len(mini_ir),
            'skill_segments': entry_total,
            'covered_segments': entry_ir,
            'entry_coverage_pct': round(100.0 * entry_ir / max(1, entry_total), 1),
            'executable_estimate': executable,
            'inherited_from_freekill': (mini_ir_payload.get('stats') or {})
            .get('inherited_from_freekill'),
            'inferred_only': (mini_ir_payload.get('stats') or {})
            .get('inferred_only'),
        },
        'model_execution': _execution_section(),
        'official_adjustments': _official_adjustments_section(),
        'freekill_match': {
            'matched_generals': len(matched_generals),
            'unmatched_generals': len(unmatched_generals),
            'matched_sample': matched_generals[:30],
            'unmatched_sample': unmatched_generals[:40],
        },
    }
    out = ASSETS / '小程序覆盖报表.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('pool',)}, ensure_ascii=False))
    print('FreeKill IR 名称覆盖:', report['ir_coverage']['covered_unique_skills'],
          '/', report['pool']['unique_skill_names'],
          f"({report['ir_coverage']['coverage_pct']}%)")
    print('小程序 SkillIR 覆盖:', report['mini_skill_ir']['covered_segments'],
          '/', report['mini_skill_ir']['skill_segments'],
          f"({report['mini_skill_ir']['entry_coverage_pct']}%)",
          '| 可执行估算:', report['mini_skill_ir']['executable_estimate'],
          '| 版本差异技能:', len(variance),
          '| FreeKill 匹配武将:', len(matched_generals))
    print('-> 规则资产/小程序覆盖报表.json')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
