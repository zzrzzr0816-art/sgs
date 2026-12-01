"""FreeKill 脚本场景差分测试（Phase 2）。

只有“响应窗口可完全驱动”的场景才纳入门禁；其余（杀→闪 分支）标记 xfail 原因，
等影子 subrequest 驱动接入后再收紧。
"""
import json
from pathlib import Path

import pytest

from sgs_rules.scenes import compare_deltas

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / '规则资产' / '差分场景.json'

# 已验证可完全驱动的场景（FreeKill 对照通过）
GATED = {'peach_heals_one'}


def _load_scenes():
    if not GOLDEN.exists():
        pytest.skip('差分场景尚未生成（运行 脚本/规则/生成差分场景.py）')
    data = json.loads(GOLDEN.read_text(encoding='utf-8'))
    return data.get('scenes') or []


def test_peach_scene_matches_freekill():
    for scene in _load_scenes():
        if scene.get('name') not in GATED:
            continue
        assert scene.get('hand_synced') is True, '起手牌未精确同步'
        assert scene.get('freekill', {}).get('ok') is True
        diffs = compare_deltas(scene)
        assert diffs == [], f'{scene["name"]} 与 FreeKill 不一致: {diffs}'


@pytest.mark.xfail(reason='杀→闪 响应窗口需要影子 subrequest 驱动，尚未接入')
def test_slash_scene_matches_freekill():
    for scene in _load_scenes():
        if scene.get('name') == 'slash_hits_no_jink':
            assert compare_deltas(scene) == []
