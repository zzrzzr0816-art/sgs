from 屏幕桥接.live_runner import _effect_observed
from 屏幕桥接.ui_policy import UiPilot


def test_card_selection_requires_change_at_clicked_slot():
    old = {'stage': 'PLAY', 'hand': [{'center': [26, 729], 'selected': False},
                                     {'center': [55, 729], 'selected': False}]}
    pending = {'expect': 'CARD_SELECTED', 'before': old, 'plan': {'point': [26, 729]}}
    unrelated = dict(old, prompt='new OCR text', hand=[old['hand'][0],
                      {'center': [55, 729], 'selected': True}])
    assert not _effect_observed(pending, unrelated)
    selected = dict(old, hand=[{'center': [26, 713], 'selected': True}, old['hand'][1]])
    assert _effect_observed(pending, selected)


def test_discard_selection_accepts_client_confirm_window():
    before = {'stage': 'DISCARD_SELECTION'}
    pending = {'expect': 'CARD_SELECTED', 'before': before,
               'plan': {'point': [26, 729], 'action_kind': 'DISCARD'}}
    assert _effect_observed(pending, dict(before, discard_mode='CONFIRM_EXISTING'))


def test_live_pilot_does_not_advance_before_dispatch():
    pilot = UiPilot(input_driven=True)
    frame = {'stage': 'PLAY', 'source_sha256': 'fixture',
             'controls': [{'id': 'end', 'label_zh': '结束出牌', 'center': [272, 522]}],
             'hand': [{'name': '无中生有', 'status': 'RECOGNIZED', 'center': [26, 729]}]}
    assert pilot.plan(frame)['step'] == 'SELECT_CARD'
    assert pilot.pending is None
    assert pilot.plan(frame)['step'] == 'SELECT_CARD'
    pilot.input_sent()
    assert pilot.pending['step'] == 'CONFIRM'
    assert pilot.plan(frame)['kind'] == 'WAIT'


def test_draft_confirms_only_the_dispatched_candidate():
    from time import monotonic

    pilot = UiPilot(input_driven=True)
    pilot.general_seen_at = monotonic() - 1
    candidate = {'name': '黄盖', 'slot': 'SELF_1', 'template_id': '标/猛/黄盖',
                 'center': [135, 482]}
    draft = {'seat': 1, 'candidates': [candidate], 'recommendation': candidate}
    frame = {'stage': 'SELECT_GENERAL', 'source_sha256': 'fixture', 'controls': [],
             'draft': draft}
    assert pilot.plan(dict(frame, draft={}))['kind'] == 'WAIT'
    plan = pilot.plan(frame)
    assert plan['step'] == 'SELECT_GENERAL_CARD'
    assert plan['point'] == [135, 482]
    assert pilot.draft_slot is None
    pilot.input_sent()

    wrong = dict(frame, selected_general=True, draft=dict(draft, selected_slot='SELF_0'))
    assert pilot.plan(wrong)['kind'] == 'WAIT'
    selected = dict(wrong, draft=dict(draft, selected_slot='SELF_1'))
    pending = {'expect': plan['expect'], 'before': frame, 'plan': plan}
    assert not _effect_observed(pending, wrong)
    assert _effect_observed(pending, selected)
    unread = dict(candidate, template_id=None, name=None)
    selected = dict(selected, draft=dict(selected['draft'], candidates=[unread]))
    assert _effect_observed(pending, selected)
    assert pilot.plan(selected)['kind'] == 'WAIT'
    pilot.verified_draft_slot = (plan['slot'], plan['template_id'])
    assert pilot.plan(wrong)['kind'] == 'WAIT'
    confirm = pilot.plan(selected)
    assert confirm['step'] == 'CONFIRM_GENERAL'
    entered = {'expect': confirm['expect'], 'before': selected, 'plan': confirm}
    assert not _effect_observed(entered, {'stage': 'UNKNOWN'})
    assert _effect_observed(entered, {'stage': 'MULLIGAN'})


# ---- traceable in-match click plans -------------------------------------

import json
from functools import lru_cache
from pathlib import Path
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE_KINDS = {'CARD_BBOX', 'PUBLIC_CARD', 'TARGET_ANCHOR', 'CONTROL',
                'DRAFT_SLOT', 'CALIBRATED_FIXED'}


def _card(name='杀', suit='spade', rank=7, center=(58, 729), **extra):
    card = {'name': name, 'suit': suit, 'rank': rank, 'status': 'RECOGNIZED',
            'center': list(center), 'left': center[0] - 10, 'top': center[1] - 65,
            'selected': False, 'visible_width': 86}
    card.update(extra)
    return card


def _play_frame(**changes):
    frame = {
        'stage': 'PLAY', 'source_sha256': 'fixture-sha', 'prompt': '',
        'own_max_hp': 4,
        'controls': [
            {'id': 'end', 'label_zh': '结束出牌', 'center': [272, 522],
             'source': 'LOCAL_OCR_FALLBACK', 'enabled': True},
            {'id': 'confirm', 'label_zh': '确定', 'center': [156, 522],
             'source': 'TEMPLATE', 'enabled': True},
        ],
        'hand': [_card()],
        'board': {
            'TOP': {'hp': 4, 'relationship': 'ALLY', 'target': [218, 180]},
            'LEFT': {'hp': 3, 'relationship': 'ENEMY', 'target': [78, 375]},
            'SELF': {'hp': 4, 'relationship': 'SELF', 'target': [361, 673]},
            'RIGHT': {'hp': 4, 'relationship': 'ENEMY', 'target': [360, 375]},
        },
    }
    frame.update(changes)
    return frame


def _world(targets=('P2',), label='杀', action_type='USE_CARD'):
    return {
        'status': 'WORLD_ACTION',
        'canonical_action': {
            'actor': 'P1', 'type': action_type, 'operation': 'use_card',
            'parameters': {'player': 'P1', 'uid': 'golden.card_06.copy_01',
                           'targets': list(targets)},
            'revision': 8, 'action_id': 'fixture-action',
        },
        'action_label': label, 'candidate_count': 2,
        'source': 'GAME_WORLD_LEGAL_ACTIONS', 'actor': 'P1',
    }


def _seat_map():
    return {'seat_map': {'P1': 'P1', 'P2': 'P2', 'P3': 'P3', 'P4': 'P4'}}


def _assert_traceable(frame, plan):
    assert plan['kind'] == 'CLICK'
    assert plan['expect'] in ('CARD_SELECTED', 'TARGET_SELECTED', 'HAND_OR_STAGE_CHANGED',
                              'STAGE_CHANGED', 'TURN_ENDED', 'GENERAL_SELECTED',
                              'GENERAL_ENTERED')
    source = plan.get('point_source') or {}
    assert source.get('kind') in SOURCE_KINDS, plan
    assert source.get('frame_sha256') == frame.get('source_sha256')
    x, y = plan['point']
    assert type(x) is int and type(y) is int
    assert 0 <= x < 431 and 0 <= y < 788
    if source['kind'] == 'CARD_BBOX' and source.get('bbox'):
        x1, y1, x2, y2 = source['bbox']
        assert x1 <= x <= x2 and y1 <= y <= y2
    if source['kind'] == 'TARGET_ANCHOR':
        assert source['role'] in ('TOP', 'LEFT', 'RIGHT')
        row = (frame.get('board') or {}).get(source['role']) or {}
        assert row.get('relationship') == 'ENEMY'
        assert list(row.get('target')) == [x, y]
    if source['kind'] == 'CONTROL':
        assert source.get('control_id')
    assert plan.get('object_id')
    assert plan.get('action_id')


def test_play_select_target_confirm_sequence_has_traceable_points():
    pilot = UiPilot(input_driven=True)
    frame = _play_frame()
    plan = pilot.plan(frame)
    assert plan['step'] == 'SELECT_CARD' and plan['point'] == [58, 729]
    _assert_traceable(frame, plan)
    assert plan['point_source']['name'] == '杀'
    pilot.input_sent()

    selected = _play_frame()
    selected['hand'][0]['selected'] = True
    plan = pilot.plan(selected)
    assert plan['step'] == 'SELECT_TARGET' and plan['point'] == [78, 375]
    _assert_traceable(selected, plan)
    assert plan['point_source']['kind'] == 'TARGET_ANCHOR'
    pilot.input_sent()

    plan = pilot.plan(selected)
    assert plan['step'] == 'CONFIRM' and plan['point'] == [156, 522]
    _assert_traceable(selected, plan)
    assert plan['point_source']['kind'] == 'CONTROL'
    assert plan['point_source']['control_id'] == 'confirm'
    pilot.input_sent()

    after = _play_frame(hand=[])
    after['hand_complete'] = True
    plan = pilot.plan(after)
    assert pilot.pending is None
    assert plan['step'] == 'END_PHASE' and plan['point'] == [272, 522]
    _assert_traceable(after, plan)


def test_target_click_records_target_line_evidence():
    pilot = UiPilot(input_driven=True)
    frame = _play_frame(target_lines=[{'from': [60, 700], 'to': [80, 380], 'length': 320.0}])
    pilot.plan(frame)
    pilot.input_sent()
    selected = _play_frame(target_lines=[{'from': [60, 700], 'to': [80, 380], 'length': 320.0}])
    selected['hand'][0]['selected'] = True
    plan = pilot.plan(selected)
    assert plan['step'] == 'SELECT_TARGET'
    line = plan['point_source'].get('line')
    assert line and line['to'] == [80, 380]
    assert plan['point_source']['role'] == 'LEFT'


def test_card_pick_only_uses_confirmed_public_card_bbox():
    frame = {'stage': 'CARD_PICK', 'source_sha256': 'pick-sha', 'controls': [], 'hand': [],
             'public_cards': [
                 {'name': '杀', 'suit': 'spade', 'rank': 7, 'center': [143, 355],
                  'bbox': [100, 300, 186, 410]},
                 {'name': '闪', 'suit': 'heart', 'rank': 2, 'center': [243, 355],
                  'bbox': [200, 300, 286, 410]},
             ]}
    pilot = UiPilot()
    pilot.card_pick_at = time.monotonic() - 2
    plan = pilot.plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'PICK_CARD'
    assert plan['point'] == [243, 355]
    assert plan['point_source']['kind'] == 'PUBLIC_CARD'
    _assert_traceable(frame, plan)

    empty = UiPilot()
    empty.card_pick_at = time.monotonic() - 2
    plan = empty.plan(dict(frame, public_cards=[]))
    assert plan['kind'] == 'WAIT' and 'public_cards' in plan['blocked_by']


def test_mulligan_waits_without_keep_button_and_clicks_recognized_control():
    frame = {'stage': 'MULLIGAN', 'source_sha256': 'mull-sha', 'controls': [], 'hand': []}
    assert UiPilot().plan(frame)['kind'] == 'WAIT'
    frame = dict(frame, controls=[
        {'id': 'keep_hand', 'label_zh': '保留手牌', 'center': [272, 517],
         'source': 'LOCAL_OCR_FALLBACK'}])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['point'] == [272, 517]
    assert plan['point_source']['control_id'] == 'keep_hand'
    _assert_traceable(frame, plan)


def test_discard_clicks_only_confirmed_cards_and_confirm_button():
    frame = _play_frame(stage='DISCARD_SELECTION', discard_count=1, hand_complete=True,
                        controls=[{'id': 'confirm', 'label_zh': '确定',
                                   'center': [156, 522], 'enabled': True}],
                        hand=[_card('桃', 'heart', 3, (58, 729)),
                              _card('杀', 'spade', 9, (135, 729))])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    _assert_traceable(frame, plan)
    selected = dict(frame, hand=[dict(frame['hand'][0]), dict(frame['hand'][1], selected=True)])
    plan = UiPilot().plan(selected)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['point'] == [156, 522]
    _assert_traceable(selected, plan)


def test_response_only_selects_card_requested_by_the_frame():
    frame = _play_frame(stage='PLAY', requested_response=['闪'], controls=[
        {'id': 'cancel', 'label_zh': '取消', 'center': [157, 517], 'enabled': True}],
        hand=[_card('杀', 'spade', 7, (58, 729)), _card('闪', 'heart', 2, (135, 729))])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['action_kind'] == 'RESPOND'
    assert plan['point'] == [135, 729]
    assert plan['point_source']['name'] == '闪'


def test_world_action_maps_use_card_target_confirm_sequence():
    pilot = UiPilot(input_driven=True)
    frame = _play_frame(world_session=_seat_map())
    plan = pilot.plan_world_action(frame, _world())
    assert plan and plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['point'] == [58, 729]
    _assert_traceable(frame, plan)
    pilot.input_sent()

    selected = _play_frame(world_session=_seat_map())
    selected['hand'][0]['selected'] = True
    plan = pilot.plan_world_action(selected, _world())
    assert plan and plan['step'] == 'SELECT_TARGET' and plan['point'] == [78, 375]
    assert plan['target'] == 'LEFT'
    _assert_traceable(selected, plan)
    pilot.input_sent()

    plan = pilot.plan_world_action(selected, _world())
    assert plan and plan['step'] == 'CONFIRM' and plan['point'] == [156, 522]
    _assert_traceable(selected, plan)
    pilot.input_sent()

    after = _play_frame(world_session=_seat_map(), hand=[])
    after['hand_complete'] = True
    assert pilot.plan_world_action(after, _world()) is None
    assert pilot.pending is None


def test_world_action_returns_none_instead_of_guessing():
    pilot = UiPilot()
    frame = _play_frame()
    # unknown action type
    assert pilot.plan_world_action(frame, {'canonical_action': {'type': 'USE_SKILL'}}) is None
    # card name not among confirmed hand
    assert pilot.plan_world_action(frame, _world(label='闪')) is None
    # target resolves to an ally (never click allies)
    ally = _play_frame(world_session={'seat_map': {'P1': 'P1', 'TOP': 'P1'}})
    assert pilot.plan_world_action(ally, _world(targets=('P1',))) is None
    # two confirmed enemies and no seat map -> ambiguous target
    assert pilot.plan_world_action(_play_frame(), _world(targets=('P2',))) is None
    # END_PHASE without a recognized end button
    no_end = _play_frame(controls=[{'id': 'confirm', 'label_zh': '确定',
                                    'center': [156, 522], 'enabled': True}])
    assert pilot.plan_world_action(no_end, {'canonical_action': {'type': 'END_PHASE'}}) is None
    # selected card but no recognized confirm button
    selected = _play_frame(controls=[])
    selected['hand'][0]['selected'] = True
    assert pilot.plan_world_action(selected, _world(targets=())) is None


def test_world_action_end_and_pass_use_recognized_controls():
    pilot = UiPilot()
    frame = _play_frame()
    plan = pilot.plan_world_action(frame, {'canonical_action': {'type': 'END_PHASE'}})
    assert plan and plan['point'] == [272, 522]
    _assert_traceable(frame, plan)
    cancel_frame = _play_frame(controls=[
        {'id': 'cancel', 'label_zh': '取消', 'center': [157, 517], 'enabled': True}])
    plan = pilot.plan_world_action(cancel_frame, {'canonical_action': {'type': 'PASS'}})
    assert plan and plan['step'] == 'PASS' and plan['point'] == [157, 517]
    _assert_traceable(cancel_frame, plan)


@lru_cache(maxsize=1)
def _real_frames(run='实机识屏_20261127_080508', limit=900):
    """Read-only recognition frames from a recorded 11-27 run."""
    path = ROOT / '对局记录' / run / 'observations.jsonl'
    if not path.exists():
        return ()
    rows = []
    with path.open(encoding='utf-8') as stream:
        for index, line in enumerate(stream):
            if index >= limit:
                break
            if '"stage"' not in line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return tuple(rows)


def test_real_play_frame_plan_point_is_inside_confirmed_region():
    frames = _real_frames()
    if not frames:
        pytest.skip('缺少 对局记录/实机识屏_20261127_080508 真实帧')
    found = None
    for frame in frames:
        if frame.get('stage') != 'PLAY':
            continue
        pilot = UiPilot()
        plan = pilot.plan(frame)  # must not raise on recorded real frames
        if plan.get('kind') != 'CLICK':
            continue
        _assert_traceable(frame, plan)
        found = (frame, plan)
        break
    assert found is not None, '真实 PLAY 帧中未生成可追溯的点击计划'


def test_real_mulligan_frame_clicks_only_recognized_keep_button():
    frames = _real_frames()
    if not frames:
        pytest.skip('缺少 对局记录/实机识屏_20261127_080508 真实帧')
    for frame in frames:
        if frame.get('stage') != 'MULLIGAN':
            continue
        plan = UiPilot().plan(frame)
        if plan['kind'] == 'WAIT':
            assert 'keep_hand' in str(plan.get('blocked_by'))
            return
        assert plan['point_source']['control_id'] == 'keep_hand'
        control = next(c for c in frame['controls'] if c['id'] == 'keep_hand')
        assert plan['point'] == [int(round(control['center'][0])),
                                 int(round(control['center'][1]))]
        _assert_traceable(frame, plan)
        return
    pytest.skip('真实数据中没有 MULLIGAN 帧')


def test_every_generated_click_plan_is_bounded_and_traceable():
    plans, frames = [], []
    frame = _play_frame()
    pilot = UiPilot(input_driven=True)
    plan = pilot.plan(frame)
    plans.append(plan)
    frames.append(frame)
    pilot.input_sent()
    selected = _play_frame()
    selected['hand'][0]['selected'] = True
    plans.append(pilot.plan(selected))
    frames.append(selected)
    pilot.input_sent()
    plans.append(pilot.plan(selected))
    frames.append(selected)
    pick = {'stage': 'CARD_PICK', 'source_sha256': 'p', 'controls': [], 'hand': [],
            'public_cards': [{'name': '杀', 'suit': 'spade', 'rank': 7,
                              'center': [120, 300], 'bbox': [80, 240, 160, 350]}]}
    picker = UiPilot()
    picker.card_pick_at = time.monotonic() - 2
    plans.append(picker.plan(pick))
    frames.append(pick)
    for frame, plan in zip(frames, plans):
        _assert_traceable(frame, plan)
