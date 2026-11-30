import json
from pathlib import Path

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from 屏幕桥接.action_clicker import (ActionClickRefused, execute_action_click,
                                    find_hand_card, plan_action_click)


def _card(name, suit, rank, center, **extra):
    row = {'name': name, 'suit': suit, 'rank': rank, 'status': 'RECOGNIZED',
           'center': center}
    row.update(extra)
    return row


def _frame(**overrides):
    frame = {
        'stage': 'PLAY',
        'own_seat': 1,
        'hand': [
            _card('杀', 'club', 10, [21, 729]),
            _card('闪', 'heart', 8, [84, 729]),
            _card('古锭刀', 'spade', 1, [147, 729]),
        ],
        'seat_labels': {'SELF': {'seat': 1}, 'RIGHT': {'seat': 2},
                        'TOP': {'seat': 3}, 'LEFT': {'seat': 4}},
        'board': {'SELF': {'target': [361, 673]}, 'RIGHT': {'target': [360, 375]},
                  'TOP': {'target': [218, 180]}, 'LEFT': {'target': [78, 375]}},
        'controls': [{'id': 'panel_confirm', 'label_zh': '确定', 'center': [154, 522],
                      'enabled': True},
                     {'id': 'panel_cancel', 'label_zh': '取消', 'center': [274, 522],
                      'enabled': True}],
    }
    frame.update(overrides)
    return frame


ACTION = {'kind': 'USE_CARD', 'card': {'name': '杀', 'suit': 'club', 'rank': 10},
          'targets': [2]}


def test_plan_is_card_then_target_then_confirm():
    steps = plan_action_click(_frame(), ACTION)
    assert [s.step for s in steps] == ['SELECT_CARD', 'SELECT_TARGET', 'CONFIRM']
    assert steps[0].point == (21, 729)
    assert steps[0].source['kind'] == 'CARD_BBOX'
    assert steps[1].point == (360, 375)
    assert steps[1].source['kind'] == 'SEAT_LABEL'
    assert steps[1].source['role'] == 'RIGHT'
    assert steps[2].point == (154, 522)
    assert steps[2].source['kind'] == 'CONTROL'


def test_self_target_uses_self_anchor():
    action = dict(ACTION, targets=[1])
    steps = plan_action_click(_frame(), action)
    assert steps[1].point == (361, 673)
    assert steps[1].source['role'] == 'SELF'


def test_seat_mapping_falls_back_to_own_seat_cycle():
    frame = _frame(seat_labels={})
    steps = plan_action_click(frame, ACTION)
    assert steps[1].source['kind'] == 'OWN_SEAT_CYCLE'
    assert steps[1].source['role'] == 'RIGHT'


def test_missing_card_is_refused():
    action = dict(ACTION, card={'name': '决斗', 'suit': 'club', 'rank': 1})
    with pytest.raises(ActionClickRefused) as info:
        plan_action_click(_frame(), action)
    assert info.value.code == 'CARD_NOT_FOUND'


def test_duplicate_card_without_selection_is_refused():
    frame = _frame(hand=[_card('杀', 'club', 10, [21, 729]),
                         _card('杀', 'club', 10, [84, 729])])
    with pytest.raises(ActionClickRefused) as info:
        plan_action_click(frame, ACTION)
    assert info.value.code == 'CARD_AMBIGUOUS'


def test_duplicate_card_with_one_selected_is_used():
    frame = _frame(hand=[_card('杀', 'club', 10, [21, 729]),
                         _card('杀', 'club', 10, [84, 729], selected=True)])
    card, point, source = find_hand_card(frame, ACTION['card'])
    assert point == (84, 729)


def test_suit_alias_and_rank_words_are_normalised():
    frame = _frame(hand=[_card('杀', '黑桃', '10', [21, 729])])
    action = dict(ACTION, card={'name': '杀', 'suit': 'spade', 'rank': 10})
    steps = plan_action_click(frame, action)
    assert steps[0].point == (21, 729)


def test_missing_target_anchor_is_refused():
    frame = _frame(board={'SELF': {'target': [361, 673]}})
    with pytest.raises(ActionClickRefused) as info:
        plan_action_click(frame, ACTION)
    assert info.value.code == 'TARGET_POINT_MISSING'


def test_missing_confirm_is_refused():
    frame = _frame(controls=[{'id': 'panel_cancel', 'label_zh': '取消',
                              'center': [274, 522], 'enabled': True}])
    with pytest.raises(ActionClickRefused) as info:
        plan_action_click(frame, ACTION)
    assert info.value.code == 'CONFIRM_MISSING'


def test_unsupported_kind_is_refused():
    with pytest.raises(ActionClickRefused) as info:
        plan_action_click(_frame(), {'kind': 'SOME_ACTION'})
    assert info.value.code == 'UNSUPPORTED_KIND'


def test_dry_run_records_fixed_order_without_verification():
    clicks = []

    def clicker(x, y, dry_run=False):
        clicks.append((x, y, dry_run))
        return {'client_x': x, 'client_y': y, 'dry_run': dry_run}

    result = execute_action_click(None, ACTION, frame_provider=lambda: _frame(),
                                  clicker=clicker, dry_run=True)
    assert result['ok'] and result['dry_run']
    assert clicks == [(21, 729, True), (360, 375, True), (154, 522, True)]
    assert [s['step'] for s in result['steps']] == ['SELECT_CARD', 'SELECT_TARGET', 'CONFIRM']


def test_selection_not_verified_raises():
    clicks = []

    def clicker(x, y, dry_run=False):
        clicks.append((x, y))
        return {'client_x': x, 'client_y': y}

    with pytest.raises(ActionClickRefused) as info:
        execute_action_click(None, ACTION, frame_provider=lambda: _frame(),
                             clicker=clicker, poll_interval=0.01, step_timeout=0.05)
    assert info.value.code == 'SELECT_CARD_NOT_VERIFIED'
    # 未选中时会补点一次“下移 12px”的位置（手牌有效点击区偏下）。
    assert clicks == [(21, 729), (21, 741)]


def test_execute_verifies_each_step_in_order():
    frames = []
    clicks = []

    def clicker(x, y, dry_run=False):
        clicks.append((x, y))
        if len(clicks) == 1:
            frames.append(_frame(hand=[_card('杀', 'club', 10, [21, 729], selected=True),
                                       _card('闪', 'heart', 8, [84, 729])]))
        elif len(clicks) == 2:
            frames.append(_frame(hand=[_card('杀', 'club', 10, [21, 729], selected=True)],
                                 selected_targets=[2]))
        else:
            frames.append(_frame(stage='UNKNOWN'))
        return {'client_x': x, 'client_y': y}

    feed = {'current': _frame()}

    def provider():
        if frames:
            feed['current'] = frames[-1]
        return feed['current']

    result = execute_action_click(None, ACTION, frame_provider=provider,
                                  clicker=clicker, poll_interval=0.01, step_timeout=0.2)
    assert result['ok']
    assert clicks == [(21, 729), (360, 375), (154, 522)]
    assert [step['step'] for step in result['steps']] == ['SELECT_CARD', 'SELECT_TARGET', 'CONFIRM']


def _skill_frame(**overrides):
    frame = _frame(skill_buttons=[{'skill': '裸衣', 'center': [258, 638],
                                   'bbox': [249, 631, 37, 16],
                                   'source': 'SKILL_BUTTON_OCR', 'confidence': 1.0}])
    frame.update(overrides)
    return frame


def test_skill_action_clicks_skill_button_then_confirm():
    steps = plan_action_click(_skill_frame(), {'kind': 'USE_SKILL', 'skill': '裸衣'})
    assert [s.step for s in steps] == ['SELECT_SKILL', 'CONFIRM']
    assert steps[0].point == (258, 638)
    assert steps[0].source['kind'] == 'SKILL_BUTTON'
    assert steps[1].point == (154, 522)


def test_skill_action_with_cost_card_and_target():
    action = {'kind': 'USE_SKILL', 'skill': '裸衣', 'targets': [2],
              'cost_cards': [{'name': '杀', 'suit': 'club', 'rank': 10}]}
    steps = plan_action_click(_skill_frame(), action)
    assert [s.step for s in steps] == ['SELECT_SKILL', 'SELECT_CARD', 'SELECT_TARGET', 'CONFIRM']
    assert steps[1].point == (21, 729)
    assert steps[2].point == (360, 375)


def test_missing_skill_button_is_refused_for_active_skill():
    frame = _frame(skill_buttons=[])
    with pytest.raises(ActionClickRefused) as info:
        plan_action_click(frame, {'kind': 'USE_SKILL', 'skill': '奇谋'})
    assert info.value.code in ('SKILL_BUTTON_NOT_FOUND', 'SKILL_NO_CLICK_NEEDED')


def test_skill_already_clicked_skips_skill_step():
    action = {'kind': 'USE_SKILL', 'skill': '裸衣', 'targets': [2]}
    steps = plan_action_click(_skill_frame(), action, skill_already_clicked=True)
    assert [s.step for s in steps] == ['SELECT_TARGET', 'CONFIRM']


def test_dry_run_skill_action_records_fixed_order():
    clicks = []

    def clicker(x, y, dry_run=False):
        clicks.append((x, y))
        return {'client_x': x, 'client_y': y}

    result = execute_action_click(None, {'kind': 'USE_SKILL', 'skill': '裸衣'},
                                  frame_provider=lambda: _skill_frame(),
                                  clicker=clicker, dry_run=True)
    assert result['ok']
    assert clicks == [(258, 638), (154, 522)]


from 屏幕桥接.action_clicker import classify_skill_trigger


def test_prompt_response_clicks_confirm_and_cancel():
    frame = _skill_frame(stage='SKILL_PROMPT', prompt='是否发动裸衣？',
                         ocr_extra={'prompt': '是否发动裸衣？'})
    confirm_steps = plan_action_click(frame, {'kind': 'PROMPT_RESPONSE', 'skill': '裸衣',
                                              'decision': 'CONFIRM'})
    assert [s.step for s in confirm_steps] == ['CONFIRM']
    assert confirm_steps[0].point == (154, 522)
    cancel_steps = plan_action_click(frame, {'kind': 'PROMPT_RESPONSE', 'skill': '裸衣',
                                             'decision': 'CANCEL'})
    assert cancel_steps[0].point == (274, 522)


def test_prompt_response_mismatch_is_refused():
    frame = _skill_frame(stage='SKILL_PROMPT', prompt='是否发动洛神？')
    with pytest.raises(ActionClickRefused) as info:
        plan_action_click(frame, {'kind': 'PROMPT_RESPONSE', 'skill': '裸衣'})
    assert info.value.code == 'PROMPT_MISMATCH'


def test_passive_skill_needs_no_click():
    steps = plan_action_click(_frame(), {'kind': 'PASSIVE', 'skill': '甚贤'})
    assert steps == [] or steps[0].get('click') is False


def test_passive_on_clickable_skill_is_refused():
    with pytest.raises(ActionClickRefused) as info:
        plan_action_click(_frame(), {'kind': 'PASSIVE', 'skill': '奇谋'})
    assert info.value.code == 'SKILL_NEEDS_CLICK'


def test_trigger_skill_classification_modes():
    assert classify_skill_trigger('奇谋')['mode'] == 'BUTTON'
    assert classify_skill_trigger('甚贤')['mode'] == 'NONE'
    prompt_frame = {'stage': 'SKILL_PROMPT', 'prompt': '是否发动裸衣？'}
    assert classify_skill_trigger('裸衣', prompt_frame)['mode'] == 'PROMPT'
    button_frame = {'skill_buttons': [{'skill': '裸衣', 'center': [258, 638]}]}
    assert classify_skill_trigger('裸衣', button_frame)['mode'] == 'BUTTON'
