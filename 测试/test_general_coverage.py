"""武将覆盖率报表测试（Phase 3 覆盖验收）。"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / '规则资产' / '武将覆盖报表.json'

STANDARD_GENERALS = [
    'guanyu', 'zhangfei', 'caocao', 'simayi', 'guojia', 'zhaoyun',
    'zhouyu', 'luxun', 'sunquan', 'huatuo', 'lvbu', 'xiahoudun',
    'xuchu', 'zhangliao', 'huanggai', 'ganning', 'lvmeng', 'machao',
]


def _report():
    if not REPORT.exists():
        proc = subprocess.run([sys.executable, '-X', 'utf8',
                               str(ROOT / '脚本' / '资产' / '生成覆盖报表.py')],
                              cwd=str(ROOT), capture_output=True, timeout=120,
                              text=True, encoding='utf-8', errors='ignore')
        assert proc.returncode == 0, (proc.stdout or '')[-500:] + (proc.stderr or '')[-300:]
    return json.loads(REPORT.read_text(encoding='utf-8'))


def test_report_schema_and_stats():
    report = _report()
    assert report.get('schema') == 'general-coverage/1'
    stats = report['stats']
    assert stats['generals'] >= 1500
    assert (stats['full_ir'] + stats.get('full_ir_variant', 0)
            + stats['partial_ir'] + stats['no_ir']) == stats['generals']
    assert stats['full_ir'] >= 350
    assert stats['full_ir'] + stats.get('full_ir_variant', 0) >= 65


def test_standard_generals_fully_ir_covered():
    report = _report()
    by_id = {row['id']: row for row in report['generals']}
    missing = [gid for gid in STANDARD_GENERALS
               if by_id.get(gid, {}).get('state') != 'FULL_IR']
    assert not missing, f'这些标准武将技能尚未全部 IR 化: {missing}'


def test_ir_skill_count():
    report = _report()
    assert report.get('ir_skills', 0) >= 400


def test_alias_resolution():
    report = _report()
    by_id = {row['id']: row for row in report['generals']}
    # 包前缀变体且事件集一致 -> 解析到基础技能
    ex = None
    for row in report['generals']:
        for entry in row['skills']:
            if entry['skill'] == 'ex__jianxiong':
                ex = entry
                break
        if ex:
            break
    assert ex is not None, '资产里没有 ex__jianxiong'
    assert ex.get('alias_of') == 'jianxiong'
    # 事件集不一致（mini__jianxiong 的 Damage vs 基础 Damaged）不能误判
    mini = None
    for row in report['generals']:
        for entry in row['skills']:
            if entry['skill'] == 'mini__jianxiong':
                mini = entry
                break
        if mini:
            break
    if mini is not None:
        assert mini.get('alias_of') is None
    assert report['stats'].get('alias_resolved', 0) >= 30


def test_variant_skill_upgraded_to_exact_ir():
    report = _report()
    # 变体技能已生成独立 IR：覆盖率报表里应直接命中 ir，而不是别名
    found = None
    for row in report['generals']:
        for entry in row['skills']:
            if entry['skill'] == 'ol_ex__hujia':
                found = entry
                break
        if found:
            break
    assert found is not None, '资产里没有 ol_ex__hujia'
    assert found.get('ir') is True
    assert found.get('alias_of') is None
    assert report['stats'].get('full_ir_variant', 0) == 0


def test_variant_ir_marks_origin():
    from sgs_rules.skill_ir import load_skills
    skills = load_skills()
    assert 'ol_ex__hujia' in skills
    assert skills['ol_ex__hujia'].variant_of == 'hujia'


def test_playable_pool_fully_covered():
    report = _report()
    pool = report.get('playable_pool') or {}
    assert pool.get('generals', 0) >= 150
    assert pool.get('in_assets', 0) >= 140
    assert not pool.get('missing'), f"可玩池未覆盖: {pool.get('missing')}"
