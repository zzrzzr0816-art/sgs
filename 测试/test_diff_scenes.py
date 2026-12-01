"""FreeKill 脚本场景差分测试（Phase 2 门禁）。

用 golden 数据（FreeKill 真实前后状态）对比自研引擎：每个场景都必须零差异。
"""
import json
from pathlib import Path

import pytest

from sgs_rules.scenes import compare_deltas

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / '规则资产' / '差分场景.json'


def _load_scenes():
    if not GOLDEN.exists():
        pytest.skip('差分场景尚未生成（运行 脚本/规则/生成差分场景.py）')
    data = json.loads(GOLDEN.read_text(encoding='utf-8'))
    return data.get('scenes') or []


def test_freekill_scenes_all_match():
    scenes = [scene for scene in _load_scenes() if scene.get('freekill', {}).get('ok')]
    assert scenes, '没有可用的差分场景'
    failures = []
    for scene in scenes:
        assert scene.get('hand_synced') is True, f'{scene["name"]}: 起手牌未精确同步'
        diffs = compare_deltas(scene)
        if diffs:
            failures.append(f'{scene["name"]}: {diffs}')
    assert not failures, '\n'.join(failures)


def test_scene_names_unique():
    names = [scene.get('name') for scene in _load_scenes()]
    assert len(names) == len(set(names))
