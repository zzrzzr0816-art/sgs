"""Phase 3 Skill IR 测试：加载/校验/编译。"""
from pathlib import Path

import pytest

from sgs_rules.skill_ir import (IR_VERSION, SkillCompiler, SkillIR, SkillIRError,
                                compile_all, load_skills)

ROOT = Path(__file__).resolve().parents[1]
IR_PATH = ROOT / '规则资产' / '技能IR.json'


def test_skill_ir_file_exists_and_loads():
    if not IR_PATH.exists():
        pytest.skip('技能 IR 尚未生成')
    skills = load_skills(IR_PATH)
    assert len(skills) >= 20
    for skill_id in ('wusheng', 'longdan', 'qingguo', 'jijiu', 'paoxiao'):
        assert skill_id in skills, f'缺少基础技能 {skill_id}'


def test_every_skill_validates_and_compiles():
    skills = load_skills(IR_PATH)
    compiled = compile_all(IR_PATH)
    assert set(compiled) == set(skills)
    for skill_id, skill in compiled.items():
        assert skill.kind in ('VIEW_AS', 'LOCKED', 'TRIGGER', 'ACTIVE')
        assert skill.ir.validate() == []


def test_view_as_skills_have_rule():
    compiled = compile_all(IR_PATH)
    wusheng = compiled['wusheng']
    assert wusheng.kind == 'VIEW_AS'
    assert wusheng.rule.get('as_card') == 'slash'
    assert wusheng.rule.get('from_cards', {}).get('suit') == 'red'


def test_invalid_view_as_skill_rejected():
    bad = SkillIR(id='bad', name_zh='坏技能', type='VIEW_AS', timings=('CardUse',),
                  view_as={'from_cards': {'zone': 'hand'}})
    errors = bad.validate()
    assert errors
    with pytest.raises(SkillIRError):
        SkillCompiler().compile(bad)


def test_unknown_timing_rejected():
    bad = SkillIR(id='bad2', name_zh='坏时机', type='LOCKED',
                  timings=('NotARealTiming',), effect={'kind': 'x'})
    assert any('未知时机' in e for e in bad.validate())


def test_ir_schema_version():
    import json
    payload = json.loads(IR_PATH.read_text(encoding='utf-8'))
    assert payload.get('schema') == IR_VERSION
