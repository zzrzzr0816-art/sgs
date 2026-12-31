"""基于**真实角色运行时**的时机期望测试（只读 武将建模 资产）。

与 `test_timing_expect.py`（合成数据）互补：这里验证模型先验确实能从真实 IR
推出“别人回合也能发动”的技能，并验证响应窗口只接受匹配的请求牌名。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sgs_core.state.timing_expect import expected_skills, skills_for  # noqa: E402

ZHOU_CHU = '限定/始/周处'      # 彰名：AFTER_DAMAGE；除害：ACTIVE + AFTER_CARD_MOVE
GUAN_YU = '限定/SP/SP关羽'     # 武圣：PLAY + RESPONSE_WINDOW_OPEN['杀']


def event(rid, actor=None):
    return {'rule_event_id': rid, 'actor': actor}


def _requires_asset(template):
    if not skills_for(template):
        pytest.skip(f'缺少角色运行时资产：{template}')


def test_real_ir_timing_events_are_canonical():
    from 世界模型.timing import EVENTS, WINDOWS, QUERIES
    for template in (ZHOU_CHU, GUAN_YU):
        _requires_asset(template)
        for skill in skills_for(template):
            entries = skill.get('timing') or ()
            if isinstance(entries, dict):
                entries = [entries]
            for entry in entries:
                assert entry.get('event') in (EVENTS | WINDOWS | QUERIES), \
                    (template, skill.get('name'), entry)


def test_after_damage_skill_is_expected_even_on_someone_elses_turn():
    _requires_asset(ZHOU_CHU)
    rows = expected_skills(
        {'actor': 'P1', 'phase': 'PLAY', 'templates': {'P2': ZHOU_CHU}},
        events=[event('AFTER_DAMAGE', actor='P1')])
    names = {row['skill']: row for row in rows}
    assert '彰名' in names
    assert names['彰名']['player'] == 'P2'
    assert names['彰名']['timing_event'] == 'AFTER_DAMAGE'
    # 别人的主动技不应因为这次事件出现在候选里
    assert '除害' not in names


def test_dead_character_loses_its_after_damage_skill():
    _requires_asset(ZHOU_CHU)
    rows = expected_skills(
        {'alive': {'P2': False}, 'templates': {'P2': ZHOU_CHU}},
        events=[event('AFTER_DAMAGE')])
    assert '彰名' not in {row['skill'] for row in rows}


def test_response_conversion_only_matches_requested_card():
    _requires_asset(GUAN_YU)
    matched = expected_skills(
        {'requested': ['杀'], 'templates': {'P2': GUAN_YU}},
        events=[event('RESPONSE_WINDOW_OPEN')])
    assert {row['skill'] for row in matched} == {'武圣'}
    assert next(row for row in matched)['reason'] == 'response_match'

    rejected = expected_skills(
        {'requested': ['桃'], 'templates': {'P2': GUAN_YU}},
        events=[event('RESPONSE_WINDOW_OPEN')])
    assert rejected == []


def test_response_without_known_request_is_not_confirmed():
    _requires_asset(GUAN_YU)
    rows = expected_skills({'templates': {'P2': GUAN_YU}},
                           events=[event('RESPONSE_WINDOW_OPEN')])
    assert [row['skill'] for row in rows] == ['武圣']
    assert rows[0]['feasible'] is None


def test_own_play_window_uses_real_active_skills():
    _requires_asset(ZHOU_CHU)
    rows = expected_skills(
        {'actor': 'P2', 'phase': 'PLAY', 'templates': {'P2': ZHOU_CHU}})
    names = {row['skill'] for row in rows}
    assert {'除害', '乡害'} <= names
    # 阶段不符时不应出现
    discard = expected_skills(
        {'actor': 'P2', 'phase': 'DISCARD', 'templates': {'P2': ZHOU_CHU}})
    assert discard == []
