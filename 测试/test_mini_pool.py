"""小程序武将池 / 小程序 Skill IR 测试（数据来源：武将原始信息）。"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / '规则资产'


def _load(name):
    path = ASSETS / name
    if not path.exists():
        script = {
            '小程序武将池.json': '构建小程序武将池.py',
            '小程序SkillIR.json': '构建小程序SkillIR.py',
            '小程序覆盖报表.json': '小程序覆盖报表.py',
        }[name]
        subprocess.run([sys.executable, '-X', 'utf8',
                        str(ROOT / '脚本' / '资产' / script)],
                       cwd=str(ROOT), check=True, capture_output=True,
                       timeout=300)
    return json.loads(path.read_text(encoding='utf-8'))


def test_pool_counts():
    pool = _load('小程序武将池.json')
    assert pool['count'] == 351
    assert len(pool['generals']) == 351
    segments = sum(len(row['skills']) for row in pool['generals'])
    assert segments >= 700


def test_mini_version_skills_differ_from_freekill():
    pool = _load('小程序武将池.json')
    by_name = {}
    for row in pool['generals']:
        by_name.setdefault(row['name'], []).append(row)
    # 标刘备没有激将（用户指出的小程序版差异）
    biao_liubei = next(row for row in by_name['刘备']
                       if row['pack'].startswith('标/'))
    assert [s['name'] for s in biao_liubei['skills']] == ['仁德']
    # 标关羽有青龙（FreeKill 标准关羽只有武圣）
    biao_guanyu = next(row for row in by_name['关羽']
                       if row['pack'].startswith('标/'))
    assert '青龙' in [s['name'] for s in biao_guanyu['skills']]


def test_mini_skill_ir_variant_entries():
    ir = _load('小程序SkillIR.json')
    rows = {row['id']: row for row in ir['skills']}
    assert ir['stats']['generals'] == 351
    assert len(rows) >= 600
    biao = rows.get('仁德#标/主')
    jie = rows.get('仁德#界限/标界')
    assert biao and jie, '同名不同版本应生成独立条目'
    assert biao['description_zh'] != jie['description_zh']
    assert biao.get('variant_of') == 'rende'


def test_mini_coverage_report_full_mapping():
    report = _load('小程序覆盖报表.json')
    assert report['schema'] == 'mini-program-coverage/1'
    mini = report['mini_skill_ir']
    assert mini['covered_segments'] == mini['skill_segments']
    assert mini['entry_coverage_pct'] == 100.0
    assert report['variance']['count'] >= 50
    assert mini['executable_estimate'] > 0
