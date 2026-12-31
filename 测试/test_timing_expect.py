"""`timing_expect` 的纯函数测试：模型先验 + 闭集证据匹配。

不读画面、不读真实角色资产（skills_by_player 注入），可在任何机器上跑。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sgs_core.state.timing_expect import expected_skills, match_evidence  # noqa: E402


def skill(name, timing, *, kind='TRIGGERED_OPTIONAL', status='EXECUTABLE', skill_id=None):
    return {'skill_id': skill_id or f'x.{name}', 'name': name, 'status': status,
            'activation_type': kind, 'timing': timing}


def event(rid, actor=None):
    return {'rule_event_id': rid, 'actor': actor}


def test_own_active_skill_is_a_candidate_on_own_phase():
    board = {'P2': [skill('制衡', [{'event': 'PHASE_ACTIVE_WINDOW', 'phase': 'PLAY'}],
                           kind='ACTIVE')],
             'P1': [skill('仁德', [{'event': 'PHASE_ACTIVE_WINDOW', 'phase': 'PLAY'}],
                          kind='ACTIVE')]}
    rows = expected_skills({'actor': 'P2', 'phase': 'PLAY'},
                           skills_by_player=board)
    assert [row['skill'] for row in rows] == ['制衡']
    assert rows[0]['feasible'] is True


def test_active_skill_is_not_offered_outside_its_phase():
    board = {'P2': [skill('制衡', [{'event': 'PHASE_ACTIVE_WINDOW', 'phase': 'PLAY'}],
                           kind='ACTIVE')]}
    rows = expected_skills({'actor': 'P2', 'phase': 'DISCARD'},
                           skills_by_player=board)
    assert rows == []


def test_event_trigger_applies_regardless_of_whose_turn_it_is():
    # 别人回合受伤也要能用“受伤后”技能——这正是原实现漏掉的场景。
    board = {'P2': [skill('反馈', [{'event': 'AFTER_DAMAGE'}])],
             'P1': [skill('仁德', [{'event': 'PHASE_ACTIVE_WINDOW', 'phase': 'PLAY'}],
                          kind='ACTIVE')]}
    rows = expected_skills({'actor': 'P1', 'phase': 'PLAY'},
                           events=[event('AFTER_DAMAGE', actor='P2')],
                           skills_by_player=board)
    names = [row['skill'] for row in rows]
    assert '反馈' in names           # 事件触发：与“当前是谁的回合”无关
    assert '仁德' in names           # 同时 P1 的主动技仍在自己的窗口内
    assert next(row for row in rows if row['skill'] == '反馈')['player'] == 'P2'


def test_dead_player_gets_no_candidates():
    board = {'P2': [skill('反馈', [{'event': 'AFTER_DAMAGE'}])]}
    rows = expected_skills({'alive': {'P2': False}},
                           events=[event('AFTER_DAMAGE')],
                           skills_by_player=board)
    assert rows == []


def test_response_timing_matches_requested_card():
    board = {'P2': [skill('龙胆', [{'event': 'RESPONSE_WINDOW_OPEN',
                                    'responses': ['杀', '闪']}],
                           kind='TRANSFORMATION')]}
    rows = expected_skills({'requested': ['闪']},
                           events=[event('RESPONSE_WINDOW_OPEN')],
                           skills_by_player=board)
    assert [row['skill'] for row in rows] == ['龙胆']
    assert rows[0]['feasible'] is True and rows[0]['reason'] == 'response_match'


def test_response_timing_rejects_a_different_requested_card():
    board = {'P2': [skill('龙胆', [{'event': 'RESPONSE_WINDOW_OPEN',
                                    'responses': ['杀', '闪']}])]}
    rows = expected_skills({'requested': ['桃']},
                           events=[event('RESPONSE_WINDOW_OPEN')],
                           skills_by_player=board)
    assert rows == []


def test_response_without_a_readable_request_is_unconfirmed_not_offered():
    board = {'P2': [skill('龙胆', [{'event': 'RESPONSE_WINDOW_OPEN',
                                    'responses': ['杀', '闪']}])]}
    rows = expected_skills({}, events=[event('RESPONSE_WINDOW_OPEN')],
                           skills_by_player=board)
    assert len(rows) == 1
    assert rows[0]['feasible'] is None and rows[0]['reason'] == 'requested_unknown'


def test_non_executable_skill_is_skipped():
    board = {'P2': [skill('反馈', [{'event': 'AFTER_DAMAGE'}], status='UNCOMPILED')]}
    assert expected_skills({'alive': {'P2': True}},
                           events=[event('AFTER_DAMAGE')],
                           skills_by_player=board) == []


def test_timing_alias_is_canonicalised():
    board = {'P2': [skill('遗计', [{'event': 'AFTER_CARD_MOVE'}])]}
    rows = expected_skills({}, events=[event('CARD_MOVE_AFTER')],
                           skills_by_player=board)
    assert [row['skill'] for row in rows] == ['遗计']


def test_match_evidence_is_closed_set():
    expected = [{'skill': '反馈'}, {'skill': '奸雄'}]
    result = match_evidence(expected, ['反馈', '天妒'])
    assert [row['skill'] for row in result['matched']] == ['反馈']
    assert [row['skill'] for row in result['absent']] == ['奸雄']
    assert result['unexpected'] == ['天妒']


def test_match_evidence_with_no_observed_names_is_all_absent():
    result = match_evidence([{'skill': '反馈'}], [])
    assert result['matched'] == []
    assert result['absent'] == [{'skill': '反馈'}]
    assert result['unexpected'] == []
