"""小程序「武将建模」执行层测试（自有世界模型资产）。"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / '规则资产'
MODELS = ROOT / '武将建模'


def _coverage():
    path = ASSETS / '小程序建模覆盖.json'
    if not path.exists():
        subprocess.run([sys.executable, '-X', 'utf8',
                        str(ROOT / '脚本' / '资产' / '小程序建模覆盖.py')],
                       cwd=str(ROOT), check=True, capture_output=True,
                       timeout=300)
    return json.loads(path.read_text(encoding='utf-8'))


def _model(template_id):
    for path in MODELS.rglob('*.json'):
        if path.name.endswith('.source.json'):
            continue
        try:
            row = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if (isinstance(row, dict)
                and row.get('schema_version') == 'runtime-character/1.0'
                and row.get('template_id') == template_id):
            return row
    return None


def test_model_coverage_baseline():
    data = _coverage()
    generals = data['generals']
    skills = data['skills']
    assert generals['pool'] == 351
    assert generals['modeled'] >= 290
    assert data['coverage_pct'] >= 80
    assert skills['total'] >= 570
    uncompiled = (skills.get('status_breakdown') or {}).get('UNCOMPILED', 0)
    assert skills['executable'] == skills['total']
    assert uncompiled == 0
    assert not (data.get('pending_rebuild') or [])
    assert generals['missing'] <= 60


def test_standard_liubei_has_no_jijiang():
    model = _model('标/主/刘备')
    assert model is not None
    names = [skill.get('name') for skill in model.get('skills') or []]
    assert names == ['仁德'], f'小程序标刘备应只有仁德: {names}'


def test_standard_guanyu_has_qinglong():
    model = _model('标/虎/关羽')
    assert model is not None
    names = {skill.get('name') for skill in model.get('skills') or []}
    assert {'武圣', '青龙'} <= names


def test_executable_models_have_ir():
    checked = 0
    for path in MODELS.rglob('*.json'):
        if path.name.endswith('.source.json'):
            continue
        try:
            row = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(row, dict):
            continue
        if row.get('schema_version') != 'runtime-character/1.0':
            continue
        checked += 1
        if checked > 30:
            break
        for skill in row.get('skills') or []:
            if skill.get('status') == 'EXECUTABLE':
                assert skill.get('executable_ir'), (
                    f"{row.get('template_id')} {skill.get('name')} 缺少 executable_ir")
    assert checked >= 20
