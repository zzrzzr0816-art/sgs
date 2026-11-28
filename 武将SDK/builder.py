"""描述 → 既有档案格式的编译入口。

本模块不写索引、不改模型目录：落地安装继续走
``脚本/install_character.py`` 与 ``runtime_compiler.compile_all``，
保证"注册"只有一条路径。
"""
from __future__ import annotations

from copy import deepcopy

from 世界模型.core import RuleError, UnsupportedRule

from .models import GeneralDefinition


def _skill_entry(skill) -> dict:
    from 世界模型.standard_runtime import PROGRAMS
    from 世界模型.skill_branches import branches_for, resolution_links
    from 世界模型.timing import contract_for

    entry = {
        'skill_id': skill.skill_id,
        'name': skill.name,
        'source_text': skill.source_text,
        'evidence': [],
        'status': 'UNCOMPILED',
        'executable_ir': None,
        'activation_type': None,
        'timing': [],
        'optional': None,
        'priority': None,
    }
    if skill.granted_only:
        entry['granted_only'] = True
    if skill.program_key is None:
        return entry
    if skill.program_key not in PROGRAMS:
        raise UnsupportedRule('未知已审核程序: ' + skill.program_key)
    program = deepcopy(PROGRAMS[skill.program_key])
    contract = contract_for(program)
    entry.update({
        'status': 'EXECUTABLE',
        'executable_ir': program,
        'event_branches': branches_for(program),
        'resolution_links': resolution_links(program),
        'activation_type': contract['activation_type'],
        'timing': contract['timing'],
        'optional': contract['optional'],
        'priority': contract['priority'],
    })
    if skill.notes:
        from 世界模型.runtime_compiler import digest

        entry['rule_notes'] = list(skill.notes)
        entry['rule_notes_binding'] = {'program_sha256': digest(program),
                                       'notes_sha256': digest(list(skill.notes))}
    return entry


def to_source_archive(general: GeneralDefinition) -> dict:
    """生成 character-template/1.0 档案（不落盘）。"""
    source = deepcopy(general.metadata.get('source') or {})
    for key in ('path', 'sha256', 'raw_text'):
        if not source.get(key):
            raise RuleError('武将档案缺少来源字段: ' + key)
    archive = {
        'schema_version': 'character-template/1.0',
        'template_id': general.template_id,
        'general_id': general.general_id,
        'display_name': general.display_name,
        'package': general.package,
        'category': general.category,
        'rules_profile': general.metadata.get('rules_profile',
                                              'wechat_miniprogram.2v2.user_confirmed_20261005'),
        'revision': general.revision,
        'execution_status': general.execution_status,
        'base_state': {
            'initial_hp': general.initial_hp,
            'max_hp': general.max_hp,
            'initial_armor': general.initial_armor,
            'armor_rule_note': 0,
            'marks_source': '',
            'gender': general.gender,
            'gender_evidence': general.metadata.get('gender_evidence'),
            'faction': general.faction,
        },
        'hp_source': deepcopy(general.metadata.get('hp_source') or {}),
        'source': source,
        'skills': [_skill_entry(skill) for skill in general.skills],
        'plugin_contract': 'Only event primitives and scoped modifiers; '
                           'no policy scores or direct result mutation.',
        'strategy_reference': deepcopy(general.metadata.get('strategy_reference') or {}),
    }
    return archive


def compile_runtime(general: GeneralDefinition) -> dict:
    """编译为 runtime-character/1.0。

    技能必须已在 program_bindings.json 中审核绑定，否则 resolve_program
    会拒绝；这是刻意 fail-closed，不允许 SDK 绕过审核。
    """
    from 世界模型.runtime_compiler import compile_character

    archive = to_source_archive(general)
    if archive['execution_status'] != 'EXECUTABLE':
        raise UnsupportedRule('只有 EXECUTABLE 武将可以编译运行模型')
    return compile_character(archive)


def install_archive(general: GeneralDefinition, model_root, dry_run: bool = True) -> dict:
    """写开发档案并编译运行模型。

    dry_run=True 只返回内容不写盘。索引更新仍由既有脚本负责，
    避免出现第二条注册路径。
    """
    import json
    from pathlib import Path
    from 世界模型.runtime_compiler import digest

    archive = to_source_archive(general)
    runtime = compile_runtime(general)
    result = {'template_id': general.template_id,
              'archive_path': general.template_id + '.source.json',
              'runtime_path': general.template_id + '.json',
              'runtime_sha256': digest(runtime), 'dry_run': dry_run}
    if dry_run:
        result['archive'] = archive
        result['runtime'] = runtime
        return result
    root = Path(model_root)
    archive_path = root / result['archive_path']
    runtime_path = root / result['runtime_path']
    archive_path.write_text(json.dumps(archive, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    runtime_path.write_text(json.dumps(runtime, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    return result
