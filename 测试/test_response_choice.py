"""`response_choice` 决策入口的门控测试（纯函数，不打开窗口）。

覆盖设计文档 §3 的七条门控：候选只来自已确认手牌、没有提交按钮不决策、
多张候选没有价值函数不取舍、价值并列不决策、弃牌张数推算值不当屏幕事实。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sgs_core.decision.response_choice import (  # noqa: E402
    build_discard_choice, build_response_choice)


def card(name, status='RECOGNIZED', left=10, top=700, **extra):
    row = {'name': name, 'status': status, 'left': left, 'top': top,
           'center': [left + 25, top + 30], 'selected': False}
    row.update(extra)
    return row


def button(label='确定', enabled=True):
    return {'id': f'control_{label}', 'label_zh': label, 'center': [215, 522],
            'enabled': enabled}


def both_buttons():
    """响应窗口的两颗按钮：确定 + 取消。"""
    return [button('确定'), button('取消')]


def frame(hand=(), controls=None, requested=(), **extra):
    data = {
        'number': 10,
        'hand': list(hand),
        'controls': both_buttons() if controls is None else list(controls),
        'requested_response': list(requested),
        'turn_context': {'requested_cards': list(requested),
                         'response_actor': 'P3',
                         'visible_event_hint': 'RESPONSE_WINDOW_OPEN' if requested else None},
    }
    data.update(extra)
    return data


# ---- 响应窗口 ---------------------------------------------------------

def test_no_requested_card_waits():
    result = build_response_choice(frame(hand=[card('杀')]))
    assert result['status'] == 'WAIT'
    assert '响应请求' in result['reason']


def test_single_confirmed_candidate_is_chosen():
    result = build_response_choice(frame(hand=[card('闪')], requested=['闪']))
    assert result['status'] == 'RESPONSE_CHOICE'
    action = result['canonical_action']
    assert action['type'] == 'RESPOND'
    assert action['parameters']['name'] == '闪'


def test_unconfirmed_card_is_not_a_candidate():
    result = build_response_choice(
        frame(hand=[card('闪', status='UNKNOWN')], requested=['闪']))
    assert result['status'] == 'WAIT'
    assert '没有可响应的牌' in result['reason']


def test_non_matching_card_is_not_a_candidate():
    result = build_response_choice(frame(hand=[card('杀')], requested=['闪']))
    assert result['status'] == 'WAIT'


def test_missing_commit_button_waits():
    result = build_response_choice(
        frame(hand=[card('闪')], requested=['闪'], controls=[]))
    assert result['status'] == 'WAIT'
    assert '确定' in result['reason']


def test_disabled_commit_button_waits():
    result = build_response_choice(
        frame(hand=[card('闪')], requested=['闪'],
              controls=[button('确定', enabled=False)]))
    assert result['status'] == 'WAIT'


def test_commit_without_decline_button_waits():
    """只有“确定/出牌”没有“取消/不发动”：更像自己的出牌阶段，不当作响应窗口。"""
    result = build_response_choice(
        frame(hand=[card('闪')], requested=['闪'], controls=[button('确定')]))
    assert result['status'] == 'WAIT'
    assert '放弃' in result['reason'] or '取消' in result['reason']


def test_multiple_candidates_without_value_function_wait():
    result = build_response_choice(
        frame(hand=[card('闪', left=10), card('闪', left=80)], requested=['闪']))
    assert result['status'] == 'WAIT'
    assert '不做取舍' in result['reason']


def test_multiple_candidates_with_value_function_picks_cheapest():
    result = build_response_choice(
        frame(hand=[card('闪', left=10), card('闪', left=80)], requested=['闪']),
        value_fn=lambda row: 9.0 if row['left'] == 10 else 2.0)
    assert result['status'] == 'RESPONSE_CHOICE'
    assert result['canonical_action']['parameters']['name'] == '闪'
    assert result['card']['left'] == 80


def test_equal_values_do_not_guess():
    result = build_response_choice(
        frame(hand=[card('闪', left=10), card('闪', left=80)], requested=['闪']),
        value_fn=lambda row: 3.0)
    assert result['status'] == 'WAIT'
    assert '无法区分' in result['reason']


def test_other_subrequest_kind_waits():
    result = build_response_choice(
        frame(hand=[card('闪')], requested=['闪']),
        subrequest={'kind': 'SELECT_TARGET'})
    assert result['status'] == 'WAIT'


# ---- 弃牌窗口 ---------------------------------------------------------

def discard_frame(hand, required, source=None, **extra):
    data = frame(hand=hand, controls=[button('确定')])
    data['discard_count'] = required
    if source:
        data['discard_count_source'] = source
    data.update(extra)
    return data


def test_derived_discard_count_waits():
    result = build_discard_choice(
        discard_frame([card('杀'), card('闪')], 1, source='HAND_MINUS_SELF_HP'))
    assert result['status'] == 'WAIT'
    assert '推算' in result['reason']


def test_missing_discard_count_waits():
    result = build_discard_choice(frame(hand=[card('杀')]))
    assert result['status'] == 'WAIT'


def test_discard_everything_is_unambiguous():
    result = build_discard_choice(
        discard_frame([card('杀'), card('闪')], 2))
    assert result['status'] == 'DISCARD_CHOICE'
    assert len(result['cards']) == 2
    assert result['canonical_action']['type'] == 'DISCARD'


def test_discard_partial_without_value_function_waits():
    result = build_discard_choice(
        discard_frame([card('杀'), card('闪'), card('桃')], 1))
    assert result['status'] == 'WAIT'


def test_discard_partial_with_value_function_picks_cheapest():
    result = build_discard_choice(
        discard_frame([card('杀'), card('闪'), card('桃')], 1),
        value_fn=lambda row: {'杀': 1.0, '闪': 4.0, '桃': 9.0}[row['name']])
    assert result['status'] == 'DISCARD_CHOICE'
    assert [row['name'] for row in result['cards']] == ['杀']


def test_discard_more_than_hand_waits():
    result = build_discard_choice(discard_frame([card('杀')], 2))
    assert result['status'] == 'WAIT'
