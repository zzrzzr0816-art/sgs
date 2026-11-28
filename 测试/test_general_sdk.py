"""通用武将模型 SDK 的验收测试。

只验证 SDK 自身的描述/编译/校验能力，不改动世界模型规则。
"""
from pathlib import Path

import json

import pytest

from 武将SDK.builder import compile_runtime, to_source_archive
from 武将SDK.context import MatchSkillContext
from 武将SDK.models import load_definition
from 武将SDK.validate import op_registries, validate_all, validate_general
from 世界模型 import GameWorld
from 世界模型.runtime_compiler import digest, load_character

ROOT = Path(__file__).resolve().parents[1]
MODEL_ROOT = ROOT / '武将建模'
TEMPLATES = ['标/主/曹操', '极/武/极张飞', '神话/火/卧龙诸葛']


def test_op_registries_include_core_primitives():
    registries = op_registries()
    for name in ('DAMAGE', 'LOSE_HP', 'RECOVER', 'DRAW', 'GAIN_SELECTED'):
        assert name in registries['effects']
    for name in ('HP', 'HAND_COUNT', 'AND', 'GE'):
        assert name in registries['expressions']


def test_definition_identity_and_skill_prefix():
    definition = load_definition(MODEL_ROOT, '标/主/曹操')
    assert definition.general_id == 'standard.cao_cao'
    assert definition.problems() == []
    assert all(skill.skill_id.startswith('standard.cao_cao.') for skill in definition.skills)


def test_builder_roundtrip_reproduces_runtime_model():
    """描述层编译结果必须与既有运行模型逐字节一致。"""
    for template_id in TEMPLATES:
        definition = load_definition(MODEL_ROOT, template_id)
        rebuilt = compile_runtime(definition)
        assert digest(rebuilt) == digest(load_character(MODEL_ROOT, template_id)), template_id


def test_builder_rejects_archive_without_source_evidence():
    definition = load_definition(MODEL_ROOT, '标/主/曹操')
    definition.metadata['source'] = {'path': 'x'}
    with pytest.raises(Exception):
        to_source_archive(definition)


def test_validate_general_passes_model_and_skill_levels():
    registries = op_registries()
    result = validate_general(MODEL_ROOT, '标/主/曹操', registries, 'ABCD')
    assert result['levels']['A']['status'] == 'COMPLETE'
    assert result['levels']['CD']['status'] == 'COMPLETE'
    assert all(skill['B']['status'] == 'COMPLETE' for skill in result['skills'])
    # E 级未运行，整体只能是 PARTIAL。
    assert result['status'] == 'PARTIAL'


def test_validate_all_covers_executable_and_uncompiled():
    report = validate_all(MODEL_ROOT, 'AB')
    index = json.loads((MODEL_ROOT / '运行角色索引.json').read_text(encoding='utf8'))
    rows = index['characters']
    expected_skills = sum(len(load_character(MODEL_ROOT, row['template_id'])['skills'])
                          for row in rows)
    assert report['executable_characters'] == len(rows)
    assert report['executable_skills'] == expected_skills
    assert report['executable_characters'] + report['uncompiled_characters'] == 351
    assert set(report['summary']) <= {'COMPLETE', 'PARTIAL', 'BLOCKED', 'INVALID', 'NOT_TESTED'}


def test_match_skill_context_reads_installed_skills():
    world = GameWorld(['标/主/曹操'] * 4, seed=3, strict=True, card_rules=True)
    world.command('start_match')
    context = MatchSkillContext(world)
    skills = context.active_skills('P1')
    assert [row['skill_id'] for row in skills] == ['standard.cao_cao.skill_1']
    assert skills[0]['source'] == 'CHARACTER'
    assert skills[0]['enabled'] is True
    assert context.is_enabled('P1', 'standard.cao_cao.skill_1') is True
