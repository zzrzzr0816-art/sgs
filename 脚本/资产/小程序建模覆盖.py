"""小程序「武将建模」执行覆盖统计（自有世界模型资产，权威执行层）。

来源：武将建模/**.json（runtime-character/1.0 运行模型，由 脚本/build_世界模型s.py 生成）
输出：规则资产/小程序建模覆盖.json
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / '武将建模'
ASSETS = ROOT / '规则资产'


def main() -> int:
    models = []
    for path in sorted(BASE.rglob('*.json')):
        if path.name.endswith('.source.json'):
            continue
        try:
            row = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(row, dict) and str(row.get('schema_version', '')).startswith(
                'runtime-character'):
            models.append(row)

    pool = json.loads((ASSETS / '小程序武将池.json').read_text(encoding='utf-8'))
    pool_ids = {row['id'] for row in pool.get('generals') or []}
    modeled_ids = {row.get('template_id') for row in models}

    general_status: dict[str, int] = {}
    skill_status: dict[str, int] = {}
    skill_total = 0
    for row in models:
        status = str(row.get('execution_status'))
        general_status[status] = general_status.get(status, 0) + 1
        for skill in row.get('skills') or []:
            skill_total += 1
            st = str(skill.get('status'))
            skill_status[st] = skill_status.get(st, 0) + 1

    missing = sorted(pool_ids - modeled_ids)
    rebuild_path = ASSETS / '建模待重建.json'
    rebuild = []
    if rebuild_path.exists():
        rebuild = [row.get('template_id') for row in
                   json.loads(rebuild_path.read_text(encoding='utf-8'))
                   .get('models') or []]
    extra = sorted(modeled_ids - pool_ids)
    payload = {
        'schema': 'mini-model-coverage/1',
        'source': '武将建模/*.json（runtime-character/1.0）',
        'generals': {'pool': len(pool_ids), 'modeled': len(models),
                     'executable': general_status.get('EXECUTABLE', 0),
                     'missing': len(missing), 'missing_sample': missing[:40],
                     'extra': extra[:20]},
        'skills': {'total': skill_total,
                   'executable': skill_status.get('EXECUTABLE', 0),
                   'status_breakdown': skill_status},
        'coverage_pct': round(100.0 * len(modeled_ids & pool_ids)
                              / max(1, len(pool_ids)), 1),
        'pending_rebuild': rebuild,
        'missing_models': missing,
    }
    out = ASSETS / '小程序建模覆盖.json'
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(json.dumps({k: payload[k] for k in ('coverage_pct', 'generals',
                                             'skills')}, ensure_ascii=False))
    print('-> 规则资产/小程序建模覆盖.json')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
