"""生成全量武将建模进度台账。

台账只反映可核验的事实：档案技能状态、审核绑定、运行模型、A–E 验收结果。
不把“有文件”当成“已完成”。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / '武将建模'
OUT = MODEL / '世界' / '武将建模进度.json'
REPORT = MODEL / '世界' / '武将模型SDK校验报告.json'


def _load(path):
    return json.loads(path.read_text(encoding='utf8'))


def build():
    index = _load(MODEL / '角色索引.json')
    runtime_rows = {row['template_id'] for row in _load(MODEL / '运行角色索引.json')['characters']}
    bindings = {row['skill_id']: row for row in _load(ROOT / '世界模型' / 'program_bindings.json')['bindings']}
    report = _load(REPORT) if REPORT.exists() else {'characters': []}
    validated = {row['template_id']: row for row in report.get('characters', [])}

    rows = []
    for entry in index['characters']:
        source = _load(MODEL / entry['path'])
        skills = source.get('skills', [])
        bound = [s for s in skills if s['skill_id'] in bindings]
        executable = [s for s in skills if s.get('status') == 'EXECUTABLE']
        validation = validated.get(entry['template_id'], {})
        levels = {key: value.get('status') for key, value in validation.get('levels', {}).items()}
        gaps = []
        if len(bound) < len(skills):
            gaps.append('skills_without_binding=%d' % (len(skills) - len(bound)))
        if len(executable) < len(skills):
            gaps.append('skills_uncompiled=%d' % (len(skills) - len(executable)))
        if entry['template_id'] not in runtime_rows:
            gaps.append('no_runtime_model')
        for level in ('A', 'CD', 'E'):
            if levels.get(level) not in (None, 'COMPLETE'):
                gaps.append('validation_%s=%s' % (level, levels[level]))
        if not levels:
            gaps.append('no_validation_record')

        if not skills:
            status = 'NOT_STARTED'
        elif len(executable) == len(skills) and levels.get('E') == 'COMPLETE':
            status = 'COMPLETE'
        elif executable or bound:
            status = 'PARTIAL'
        else:
            status = 'NOT_STARTED'
        if levels.get('A') in ('INVALID',) or levels.get('E') == 'BLOCKED':
            status = 'BLOCKED'

        profile = source.get('phase_profile')
        rows.append({
            'template_id': entry['template_id'],
            'name': entry.get('name'),
            'series': entry['path'].split('/')[0],
            'path': entry['path'],
            'model_status': status,
            'source_execution_status': entry['execution_status'],
            'runtime_installed': entry['template_id'] in runtime_rows,
            'phase_profile': {
                'declared': profile is not None,
                'phases': (profile or {}).get('phases'),
                'declared_by_skill': (profile or {}).get('declared_by_skill'),
            },
            'skills': [{
                'skill_id': skill['skill_id'],
                'name': skill['name'],
                'status': skill.get('status'),
                'binding': bindings.get(skill['skill_id'], {}).get('program_key'),
            } for skill in skills],
            'validation': levels,
            'gaps': gaps,
            'uncertainties': [],
        })

    summary = {}
    for row in rows:
        summary[row['model_status']] = summary.get(row['model_status'], 0) + 1
    by_series = {}
    for row in rows:
        bucket = by_series.setdefault(row['series'], {'total': 0, 'COMPLETE': 0, 'PARTIAL': 0,
                                                      'BLOCKED': 0, 'NOT_STARTED': 0})
        bucket['total'] += 1
        bucket[row['model_status']] += 1
    return {
        'schema_version': 'general-modeling-progress/1.0',
        'standard': '文档资料/武将建模标准_20261113.md',
        'uncertainty_list': '文档资料/武将建模不确定清单_20261113.md',
        'total_characters': len(rows),
        'total_skills': sum(len(row['skills']) for row in rows),
        'bound_skills': sum(1 for row in rows for skill in row['skills'] if skill['binding']),
        'summary': summary,
        'by_series': by_series,
        'characters': rows,
    }


def main():
    ledger = build()
    OUT.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print(json.dumps({'total_characters': ledger['total_characters'],
                      'total_skills': ledger['total_skills'],
                      'bound_skills': ledger['bound_skills'],
                      'summary': ledger['summary'],
                      'by_series': ledger['by_series']},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
