"""SDK 数据模型。

GeneralDefinition / SkillDefinition 是"描述层"：字段与现有
runtime-character/1.0 一一对应，不新增规则语义。任何需要执行的内容
都必须落在 executable_ir 里，由 StandardRuntime 解释。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from 世界模型.core import RuleError, UnsupportedRule

# 允许出现在 skill.timing[].event 的节点由 timing.py 校验，这里只做结构检查。
SKILL_REQUIRED_KEYS = ('skill_id', 'name', 'status', 'activation_type', 'timing')
EXECUTION_STATUS = ('EXECUTABLE', 'UNCOMPILED')
BASE_STATE_KEYS = ('initial_hp', 'max_hp', 'initial_armor', 'gender', 'faction')


@dataclass
class SkillDefinition:
    """一个技能的完整描述。

    program_key 指向 世界模型.standard_runtime.PROGRAMS 中已审核的程序；
    为 None 表示尚未绑定可执行程序（UNCOMPILED）。
    """

    skill_id: str
    name: str
    timing: list = field(default_factory=list)
    activation_type: str | None = None
    program_key: str | None = None
    optional: bool = False
    priority: int = 0
    notes: list = field(default_factory=list)
    source_text: str = ''
    granted_only: bool = False
    executable_ir: dict | None = None
    event_branches: list = field(default_factory=list)
    resolution_links: list = field(default_factory=list)
    status: str = 'UNCOMPILED'
    card_needs: dict | None = None

    def problems(self) -> list[str]:
        """技能层的静态问题，不执行任何规则。"""
        result = []
        if not isinstance(self.skill_id, str) or not self.skill_id:
            result.append('skill_id 缺失')
        if not isinstance(self.name, str) or not self.name:
            result.append('name 缺失')
        if self.status not in EXECUTION_STATUS:
            result.append(f'status 非法: {self.status}')
        if self.status == 'EXECUTABLE':
            if not self.executable_ir:
                result.append('EXECUTABLE 技能缺少 executable_ir')
            if not self.event_branches:
                result.append('EXECUTABLE 技能缺少 event_branches')
            if not self.timing:
                result.append('EXECUTABLE 技能缺少 timing')
            if self.activation_type is None:
                result.append('EXECUTABLE 技能缺少 activation_type')
        return result


@dataclass
class GeneralDefinition:
    """一名武将的完整描述。"""

    template_id: str
    general_id: str
    display_name: str = ''
    initial_hp: int = 4
    max_hp: int = 4
    initial_armor: int = 0
    gender: str | None = None
    faction: str | None = None
    package: str = ''
    category: str = ''
    revision: str = ''
    execution_status: str = 'UNCOMPILED'
    skills: list = field(default_factory=list)
    metadata: dict = field(default_factory=dict)

    def problems(self) -> list[str]:
        result = []
        if not self.template_id or not self.general_id:
            result.append('template_id / general_id 缺失')
        if not isinstance(self.initial_hp, int) or isinstance(self.initial_hp, bool):
            result.append('initial_hp 必须是整数')
        if not isinstance(self.max_hp, int) or isinstance(self.max_hp, bool):
            result.append('max_hp 必须是整数')
        if isinstance(self.initial_hp, int) and isinstance(self.max_hp, int) \
                and not 0 < self.initial_hp <= self.max_hp:
            result.append('initial_hp 必须为正且不超过 max_hp')
        if not isinstance(self.initial_armor, int) or self.initial_armor < 0:
            result.append('initial_armor 必须是非负整数')
        if not self.skills:
            result.append('武将没有技能')
        seen: set[str] = set()
        for skill in self.skills:
            if skill.skill_id in seen:
                result.append('技能 ID 重复: ' + skill.skill_id)
            seen.add(skill.skill_id)
            if not skill.skill_id.startswith(self.general_id + '.'):
                result.append('技能 ID 未以 general_id 为前缀: ' + skill.skill_id)
            result.extend(skill.problems())
        return result


def _program_key(skill_id: str) -> str | None:
    from 世界模型.core import UnsupportedRule
    from 世界模型.program_registry import binding_for

    try:
        return binding_for(skill_id)['program_key']
    except UnsupportedRule:
        return None


def _skill_from_runtime(skill: dict, archive_skill: dict | None = None) -> SkillDefinition:
    archive_skill = archive_skill or {}
    return SkillDefinition(
        skill_id=skill['skill_id'], name=skill['name'],
        timing=skill.get('timing') or [], activation_type=skill.get('activation_type'),
        program_key=_program_key(skill['skill_id']),
        optional=bool(skill.get('optional', False)), priority=skill.get('priority', 0),
        notes=list(skill.get('rule_notes') or []), granted_only=bool(skill.get('granted_only')),
        source_text=archive_skill.get('source_text', ''),
        executable_ir=skill.get('executable_ir'), event_branches=skill.get('event_branches') or [],
        resolution_links=skill.get('resolution_links') or [], status=skill.get('status', 'UNCOMPILED'),
        card_needs=skill.get('card_needs'))


def load_definition(model_root, template_id: str) -> GeneralDefinition:
    """从既有档案与运行模型构造 SDK 表示（只读）。"""
    from 世界模型.runtime_compiler import load_character

    root = Path(model_root)
    runtime = load_character(root, template_id)
    archive_path = next((root / (template_id + suffix)
                         for suffix in ('.source.json', '.json')
                         if (root / (template_id + suffix)).exists()), None)
    if archive_path is None:
        raise RuleError('找不到武将档案: ' + template_id)
    import json
    archive = json.loads(archive_path.read_text(encoding='utf8'))
    archive_skills = {row.get('skill_id'): row for row in archive.get('skills', [])}
    base = runtime['base_state']
    definition = GeneralDefinition(
        template_id=runtime['template_id'], general_id=runtime['general_id'],
        display_name=archive.get('display_name', ''), initial_hp=base['initial_hp'],
        max_hp=base['max_hp'], initial_armor=base.get('initial_armor', 0),
        gender=base.get('gender'), faction=base.get('faction'),
        package=archive.get('package', ''), category=archive.get('category', ''),
        revision=archive.get('revision', ''), execution_status=runtime['execution_status'],
        skills=[_skill_from_runtime(s, archive_skills.get(s['skill_id'])) for s in runtime['skills']],
        metadata={'archive_path': str(archive_path),
                  'source': archive.get('source', {}),
                  'hp_source': archive.get('hp_source', {}),
                  'rules_profile': archive.get('rules_profile'),
                  'strategy_reference': archive.get('strategy_reference', {}),
                  'skills_archive': archive.get('skills', [])})
    if definition.execution_status not in EXECUTION_STATUS:
        raise UnsupportedRule('未知执行状态: ' + str(definition.execution_status))
    return definition


def runnable_templates(model_root) -> list[str]:
    import json
    root = Path(model_root)
    index = json.loads((root / '运行角色索引.json').read_text(encoding='utf8'))
    return [row['template_id'] for row in index['characters']]


def all_templates(model_root) -> list[dict]:
    import json
    root = Path(model_root)
    index = json.loads((root / '角色索引.json').read_text(encoding='utf8'))
    return list(index['characters'])
