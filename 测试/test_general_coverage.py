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
    assert stats['full_ir'] + stats['partial_ir'] + stats['no_ir'] == stats['generals']
    assert stats['full_ir'] >= 18


def test_standard_generals_fully_ir_covered():
    report = _report()
    by_id = {row['id']: row for row in report['generals']}
    missing = [gid for gid in STANDARD_GENERALS
               if by_id.get(gid, {}).get('state') != 'FULL_IR']
    assert not missing, f'这些标准武将技能尚未全部 IR 化: {missing}'


def test_ir_skill_count():
    report = _report()
    assert report.get('ir_skills', 0) >= 30
