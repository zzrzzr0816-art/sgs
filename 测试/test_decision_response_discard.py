# -*- coding: utf-8 -*-
"""点击决策侧修复：响应不误取消、弃牌按应弃张数、目标验证放宽。

覆盖真实录制会话 对局记录/实机识屏_20261128_195009（响应帧 5251/5539/5572、
残血弃牌帧 5306/5307）与合成序列。
"""
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from 屏幕桥接 import live_runner as live_runner_module
from 屏幕桥接.live_capture import LockedWindow
from 屏幕桥接.live_runner import LiveRunner, TARGET_STEP_TIMEOUT
from 屏幕桥接.ui_policy import UiPilot

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / '对局记录' / '实机识屏_20261128_195009'


# ---- frame builders -------------------------------------------------------

def card(name='杀', suit='spade', rank=9, center=(68, 729), **extra):
    row = {'name': name, 'suit': suit, 'rank': rank, 'status': 'RECOGNIZED',
           'center': list(center), 'left': center[0] - 10, 'top': center[1] - 65,
           'selected': False, 'visible_width': 86}
    row.update(extra)
    return row


def board(hp=2):
    return {'TOP': {'hp': 3, 'relationship': 'ENEMY', 'target': [218, 180]},
            'LEFT': {'hp': 4, 'relationship': 'ENEMY', 'target': [78, 375]},
            'SELF': {'hp': hp, 'relationship': 'SELF', 'target': [361, 673]},
            'RIGHT': {'hp': 4, 'relationship': 'ALLY', 'target': [360, 375]}}


SEATS = {'TOP': {'seat': 4}, 'LEFT': {'seat': 1},
         'RIGHT': {'seat': 3}, 'SELF': {'seat': None}}


def response_frame(**changes):
    frame = {
        'stage': 'PROMPT_PANEL', 'source_sha256': 'resp-sha',
        'prompt': '请出1张闪',
        'prompt_observation': {'prompt_text': '请出1张闪',
                               'prompt_class': 'RESPONSE_CARD'},
        'requested_response': ['闪'], 'hand_complete': True,
        'controls': [{'id': 'panel_confirm', 'label_zh': '确定',
                      'center': [154, 522], 'enabled': True},
                     {'id': 'panel_cancel', 'label_zh': '取消',
                      'center': [274, 522]}],
        'hand': [card('过河拆桥', 'club', 3, (21, 729)),
                 card('桃', 'heart', 3, (80, 729))],
        'board': board(hp=4), 'seat_labels': SEATS, 'own_seat': 2,
    }
    frame.update(changes)
    return frame


def discard_frame(**changes):
    frame = {
        'stage': 'DISCARD_SELECTION', 'source_sha256': 'disc-sha',
        'prompt': '请弃牌3张', 'discard_count': 3, 'hand_complete': True,
        'controls': [{'id': 'panel_confirm', 'label_zh': '确定',
                      'center': [154, 522], 'enabled': True},
                     {'id': 'panel_cancel', 'label_zh': '取消',
                      'center': [274, 522]}],
        'hand': [card('铁索连环', 'club', 3, (21, 729)),
                 card('桃', 'heart', 3, (68, 729)),
                 card('火杀', 'heart', 4, (116, 729)),
                 card('杀', 'spade', 9, (164, 729)),
                 card('无中生有', 'heart', 7, (211, 729))],
        'board': board(hp=2), 'seat_labels': SEATS, 'own_seat': 2,
    }
    frame.update(changes)
    return frame


# ---- 1. response window: no blind cancel -------------------------------

def test_response_missing_card_without_trust_waits_with_evidence():
    plan = UiPilot().plan(response_frame())
    assert plan['kind'] == 'WAIT'
    assert plan['blocked_by'] == ['response_evidence']
    evidence = plan['response_evidence']
    assert evidence['hand_complete'] is True
    assert evidence['hand_readable'] is True
    assert evidence['recognized'] == 0
    assert evidence['required'] == 1
    assert evidence['requested'] == ['闪']
    assert [name for name, _status in evidence['hand']] == ['过河拆桥', '桃']


def test_response_hand_complete_false_always_waits():
    frame = response_frame(hand_complete=False)
    for card_row in frame['hand']:
        card_row['status'] = 'UNKNOWN'
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'WAIT'
    assert 'hand_incomplete' in plan['blocked_by']


def test_response_requires_enough_recognized_cards():
    one = response_frame(prompt='请出2张杀', requested_response=['杀', '火杀', '雷杀'],
                         prompt_observation={'prompt_text': '请出2张杀',
                                             'prompt_class': 'RESPONSE_CARD'},
                         hand=[card('杀', 'spade', 7, (21, 729)),
                               card('闪', 'heart', 2, (80, 729))])
    plan = UiPilot().plan(one)
    assert plan['kind'] == 'WAIT'  # 识别到 1 张 < 2 张
    assert plan['response_evidence']['recognized'] == 1
    assert plan['response_evidence']['required'] == 2

    two = json.loads(json.dumps(one))
    two['hand'].append(card('火杀', 'heart', 4, (140, 729)))
    plan = UiPilot().plan(two)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['action_kind'] == 'RESPOND'


def test_response_cancel_only_with_trusted_complete_marker():
    trusted = response_frame(hand_complete_trusted=True)
    plan = UiPilot().plan(trusted)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'PASS'
    assert plan['point'] == [274, 522]
    assert plan['response_evidence']['hand_readable'] is True

    prompt_request = response_frame(prompt_request={
        'cards': ['闪'], 'count': 1, 'trusted': True})
    plan = UiPilot().plan(prompt_request)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'PASS'
    # 没有 trusted 的 prompt_request 仍不能取消
    untrusted = response_frame(prompt_request={'cards': ['闪'], 'count': 1})
    assert UiPilot().plan(untrusted)['kind'] == 'WAIT'


def test_response_with_matching_card_still_selects_then_confirms():
    frame = response_frame(hand=[card('闪', 'diamond', 6, (80, 729))])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['action_kind'] == 'RESPOND' and plan['point'] == [80, 729]
    selected = response_frame(hand=[card('闪', 'diamond', 6, (80, 729),
                                         selected=True)])
    plan = UiPilot().plan(selected)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'


# ---- 2. discard: select exactly the required count ---------------------

def test_low_hp_discard_selects_required_count_before_confirm():
    frame = discard_frame(discard_count=None,
                          prompt='点击确定弃牌',
                          discard_mode='CONFIRM_EXISTING')
    frame['hand'][0]['selected'] = True  # 客户端只自动选了 1 张，应弃 3 张
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['action_kind'] == 'DISCARD'
    assert '还需选 2 张' in plan['reason_zh']
    assert plan['discard_evidence']['required'] == 3
    assert plan['discard_evidence']['selected'] == 1
    assert plan['discard_evidence']['own_hp'] == 2


def test_discard_confirms_only_when_selected_equals_required():
    frame = discard_frame()
    for index in range(3):
        frame['hand'][index]['selected'] = True
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['point'] == [154, 522]
    assert plan['discard_evidence']['required'] == 3
    assert plan['discard_evidence']['selected'] == 3


def test_discard_from_prompt_count_overrides_hand_minus_hp():
    frame = discard_frame(prompt='请弃牌2张', discard_count=2,
                          board=board(hp=1))
    for index in range(2):
        frame['hand'][index]['selected'] = True
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['discard_evidence']['required'] == 2


def test_discard_zero_and_unknown_requirements():
    zero = discard_frame(prompt='请弃牌0张', discard_count=0)
    plan = UiPilot().plan(zero)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'

    unknown = discard_frame(prompt='', discard_count=None, board={})
    plan = UiPilot().plan(unknown)
    assert plan['kind'] == 'WAIT'


def test_discard_with_unrecognized_hand_slot_still_selects_known_cards():
    # 弃牌不需要牌面身份：有未知槽位时，仍可按应弃张数从已识别/已知位置的牌里选。
    frame = discard_frame()
    frame['hand'].append(card(None, None, None, (260, 729), status='UNKNOWN'))
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan.get('card')


def test_discard_waits_when_not_enough_selectable_slots():
    frame = discard_frame()
    frame['hand'] = [c for c in frame['hand'] if not c.get('center')]
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'WAIT'


# ---- 3. target verification widened to 4s + extra evidence -------------

class _Receipt:
    def __init__(self, x, y, dry_run=False):
        self.x, self.y, self.dry_run = x, y, dry_run

    def to_dict(self):
        return {'client_x': self.x, 'client_y': self.y, 'dry_run': self.dry_run}


class _FakePilot:
    pending = None
    proposed_pending = None

    def input_sent(self):
        pass


class _FakeCapture:
    def __init__(self, frames):
        self.frames = list(frames)
        self.index = 0

    def capture(self):
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        self.index += 1
        return SimpleNamespace(image=np.zeros((788, 431, 3), np.uint8),
                               monotonic_ns=time.monotonic_ns(), path=None)


class _FakeWorker:
    def __init__(self, capture):
        self.capture = capture
        self.last_frame = capture.frames[0]
        self.pilot = _FakePilot()

    def analyze(self, image, monotonic_ns=None, window_id=None):
        index = max(0, self.capture.index - 1)
        self.last_frame = self.capture.frames[min(index, len(self.capture.frames) - 1)]
        return {'ok': True}


class _FakeWindow:
    label = '三国杀 | 431x788 | pid 1'
    hwnd = 123456


def make_runner(tmp_path, frames, step_timeout=TARGET_STEP_TIMEOUT):
    runner = LiveRunner.__new__(LiveRunner)
    runner.output = Path(tmp_path)
    runner.frames_dir = runner.output / 'frames'
    runner.frames_dir.mkdir(parents=True, exist_ok=True)
    runner.window = _FakeWindow()
    runner.capture = _FakeCapture(frames)
    runner.worker = _FakeWorker(runner.capture)
    runner.sequence = 1
    runner.clicks = 0
    runner.auto = True
    runner.single_requested = False
    runner.hand_only = False
    runner.draft_only = False
    runner.dry_run = False
    runner.pending_effect = None
    runner.last_error = None
    runner.last_click = None
    runner.max_clicks = 10
    runner.max_frame_age = 30.0
    runner._latest = None
    runner._latest_lock = threading.RLock()
    runner._stop = threading.Event()
    runner._consecutive_errors = 0
    runner._error_count = 0
    runner._error_reason_counts = {}
    runner._refusals = {}
    runner._not_observed_streak = 0
    runner._action_attempts = {}
    runner._unverified_actions = {}
    runner._blocked_actions = set()
    runner._guard_logged = set()
    runner._structured_blocked = set()
    runner._structured_logged = set()
    runner._structured_cooldown = {}
    runner._structured_action_count = 0
    runner._structured_refused_count = 0
    runner.structured_step_timeout = step_timeout
    runner._save_evidence = lambda packet: None
    return runner


def _action_frame(**changes):
    frame = {
        'stage': 'PLAY', 'source_sha256': 'target-sha',
        'prompt': '当前应当你出牌了', 'hand_complete': True,
        'own_seat': 2, 'own_max_hp': 4,
        'controls': [{'id': 'panel_confirm', 'label_zh': '确定',
                      'center': [154, 522], 'enabled': True}],
        'hand': [card('杀', 'spade', 9, (68, 729))],
        'board': board(hp=4), 'seat_labels': SEATS,
    }
    frame.update(changes)
    return frame


def _use_card_frames(target_frame_builder):
    initial = _action_frame()
    selected = _action_frame()
    selected['hand'][0]['selected'] = True
    target = target_frame_builder(selected)
    done = json.loads(json.dumps(target))
    done['stage'] = 'PLAY'
    # 出牌成功后：手牌减少、选中/目标证据清空（与真实客户端一致）
    if done.get('hand'):
        done['hand'] = done['hand'][1:]
        if done['hand']:
            done['hand'][0]['selected'] = False
    done['selected_targets'] = None
    done['target_lines'] = []
    return [initial, selected, selected, target, target, done] + [done] * 6


def _plan_use_card():
    return {'kind': 'CLICK', 'action_id': 'target-action',
            'step': 'SELECT_CARD', 'point': [68, 729],
            'expect': 'CARD_SELECTED',
            'structured_action': {'kind': 'USE_CARD',
                                  'card': {'name': '杀', 'suit': 'spade', 'rank': 9},
                                  'targets': [4]}}


def _packet(plan):
    return {'analysis': {'ok': True, 'plan': plan},
            'image': np.zeros((788, 431, 3), np.uint8),
            'monotonic_ns': time.monotonic_ns(),
            'frame': {'stage': 'PLAY', 'source_sha256': 'sha'},
            'sequence': 2}


def _fake_click(monkeypatch):
    calls = []

    def fake(window, x, y, **kwargs):
        calls.append((int(x), int(y)))
        return _Receipt(int(x), int(y), kwargs.get('dry_run', False))

    monkeypatch.setattr(live_runner_module, 'click_client', fake)
    return calls


def test_target_step_timeout_default_is_2s(tmp_path):
    # 帧率/响应优化后，目标/确认步骤超时从 4s 收紧到 2s
    assert TARGET_STEP_TIMEOUT == 2.0
    runner = make_runner(tmp_path, [_action_frame()])
    assert runner.structured_step_timeout == 2.0


def test_select_target_accepts_target_line_evidence(tmp_path, monkeypatch):
    calls = _fake_click(monkeypatch)

    def target_evidence(selected):
        frame = json.loads(json.dumps(selected))
        frame['selected_targets'] = None
        frame['target_lines'] = [{'from': [80, 700], 'to': [215, 185],
                                  'length': 520.0}]
        return frame

    runner = make_runner(tmp_path, _use_card_frames(target_evidence))
    runner._maybe_click(_packet(_plan_use_card()))
    assert runner.clicks == 3  # 手牌/目标/确定全部完成，未误拒
    assert len(calls) == 3
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    assert not any(row['kind'] == 'structured_action_refused' for row in log)


def test_select_target_accepts_controls_change_evidence(tmp_path, monkeypatch):
    calls = _fake_click(monkeypatch)

    def target_evidence(selected):
        frame = json.loads(json.dumps(selected))
        frame['selected_targets'] = None
        frame['controls'] = list(frame['controls']) + [
            {'id': 'cancel', 'label_zh': '取消', 'center': [274, 522]}]
        return frame

    runner = make_runner(tmp_path, _use_card_frames(target_evidence))
    runner._maybe_click(_packet(_plan_use_card()))
    assert runner.clicks == 3
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    assert not any(row['kind'] == 'structured_action_refused' for row in log)


def test_select_target_without_any_evidence_still_refused(tmp_path, monkeypatch):
    _fake_click(monkeypatch)

    def no_evidence(selected):
        frame = json.loads(json.dumps(selected))
        frame['selected_targets'] = None
        frame['target_lines'] = []
        frame['controls'] = []
        return frame

    runner = make_runner(tmp_path, _use_card_frames(no_evidence),
                         step_timeout=0.2)
    runner._maybe_click(_packet(_plan_use_card()))
    assert runner.clicks == 2  # 手牌+目标已点，验证失败后不再点确定
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    refused = [row for row in log if row['kind'] == 'structured_action_refused']
    assert refused and refused[-1]['reason_code'] == 'SELECT_TARGET_NOT_VERIFIED'


# ---- 5. conversion response (龙胆: 杀当闪) ------------------------------

def conversion_frame(**changes):
    frame = response_frame(
        hand=[card('杀', 'club', 9, (68, 729))],
        response_suggestion={'card': {'name': '杀', 'suit': 'club', 'rank': 9},
                             'as_card': '闪', 'skill': '龙胆'})
    frame.update(changes)
    return frame


def test_conversion_suggestion_selects_material_card_first():
    plan = UiPilot().plan(conversion_frame())
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['action_kind'] == 'RESPOND'
    assert plan['point'] == [68, 729]
    structured = plan['structured_action']
    assert structured == {'kind': 'RESPOND',
                          'card': {'name': '杀', 'suit': 'club', 'rank': 9},
                          'as_card': '闪', 'skill': '龙胆'}
    assert plan['response_evidence']['suggestion']['as_card'] == '闪'


def test_conversion_skill_prompt_confirms_activation():
    frame = conversion_frame(stage='SKILL_PROMPT', prompt='是否发动龙胆',
                             prompt_observation={'prompt_text': '是否发动龙胆',
                                                 'prompt_class': 'ITEM_DESCRIPTION'},
                             skill_window={'skill': '龙胆', 'actor': 'SELF',
                                           'status': 'CONFIRMED',
                                           'phase': 'PROMPT'},
                             skill_prompt={'name': '龙胆', 'actor': 'SELF'})
    frame['hand'][0]['selected'] = True
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'CONFIRM'
    assert plan['action_kind'] == 'SKILL'
    assert plan['structured_action'] == {'kind': 'PROMPT_RESPONSE',
                                         'skill': '龙胆',
                                         'decision': 'CONFIRM'}


def test_conversion_without_recognized_material_waits_not_cancels():
    frame = conversion_frame(hand=[card('桃', 'heart', 3, (21, 729))])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'WAIT'
    assert plan['blocked_by'] == ['response_evidence']


def _conversion_plan():
    return {'kind': 'CLICK', 'action_id': 'conversion-action',
            'step': 'SELECT_CARD', 'point': [68, 729],
            'expect': 'CARD_SELECTED',
            'structured_action': {'kind': 'RESPOND',
                                  'card': {'name': '杀', 'suit': 'club', 'rank': 9},
                                  'as_card': '闪', 'skill': '龙胆'}}


def _conversion_frames():
    initial = conversion_frame()
    selected = conversion_frame(hand=[card('杀', 'club', 9, (68, 729),
                                           selected=True)])
    skill = conversion_frame(
        stage='SKILL_PROMPT', prompt='是否发动龙胆',
        hand=[card('杀', 'club', 9, (68, 729), selected=True)],
        controls=[{'id': 'panel_confirm', 'label_zh': '确定',
                   'center': [154, 522], 'enabled': True},
                  {'id': 'panel_cancel', 'label_zh': '取消',
                   'center': [274, 522]}])
    final = conversion_frame(prompt='请出1张闪',
                             hand=[card('杀', 'club', 9, (68, 729), selected=True)])
    done = json.loads(json.dumps(final))
    done['stage'] = 'PLAY'
    return [initial, selected, skill, final, done]


def test_conversion_respond_clicks_card_skill_confirm_then_final_confirm(
        tmp_path, monkeypatch):
    calls = _fake_click(monkeypatch)
    runner = make_runner(tmp_path, _conversion_frames())
    runner._maybe_click(_packet(_conversion_plan()))
    assert calls == [(68, 729), (154, 522), (154, 522)]
    assert runner.clicks == 3
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    action = [row for row in log if row['kind'] == 'STRUCTURED_ACTION']
    assert action
    steps = [step['step'] for step in action[-1]['steps']]
    assert steps == ['SELECT_CARD', 'SKILL_CONFIRM', 'CONFIRM']
    assert not any(row['kind'] == 'structured_action_refused' for row in log)


def test_conversion_respond_without_skill_prompt_skips_activation(
        tmp_path, monkeypatch):
    calls = _fake_click(monkeypatch)

    def frames_without_skill():
        initial = conversion_frame()
        selected = conversion_frame(hand=[card('杀', 'club', 9, (68, 729),
                                               selected=True)])
        final = conversion_frame(prompt='请出1张闪',
                                 hand=[card('杀', 'club', 9, (68, 729),
                                            selected=True)])
        done = json.loads(json.dumps(final))
        done['stage'] = 'PLAY'
        # 技能提示轮询窗口内持续返回普通响应帧，超过 2s 后走最终确定；
        # 用很短的 step_timeout 让测试快速通过。
        return [initial, selected, final, final, final, final, final, done]

    runner = make_runner(tmp_path, frames_without_skill(), step_timeout=0.2)
    runner._maybe_click(_packet(_conversion_plan()))
    assert calls == [(68, 729), (154, 522)]
    assert runner.clicks == 2


# ---- 4. real recorded frames (195009) -----------------------------------

def _scan_run():
    path = RUN / 'observations.jsonl'
    if not path.exists():
        return ()
    frames = []
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            if '"stage"' not in line:
                continue
            try:
                frame = json.loads(line)
            except json.JSONDecodeError:
                continue
            frames.append(frame)
    return tuple(frames)


@pytest.mark.skipif(not RUN.exists(), reason='缺少 195009 实机录制')
def test_recorded_response_frames_no_longer_pass():
    frames = _scan_run()
    assert frames
    target = {5251, 5539, 5572}
    seen = set()
    old_pass = 0
    new_pass = 0
    for frame in frames:
        if frame.get('stage') not in ('PROMPT_PANEL', 'SKILL_PROMPT'):
            continue
        if not (frame.get('requested_response')
                or (frame.get('prompt_observation') or {}).get('prompt_class')
                in ('RESPONSE_CARD', 'NULLIFICATION')):
            continue
        if (frame.get('plan') or {}).get('step') == 'PASS':
            old_pass += 1
        plan = UiPilot().plan(frame)
        if plan.get('step') == 'PASS':
            new_pass += 1
        if frame.get('number') in target:
            seen.add(frame['number'])
            assert plan['kind'] == 'WAIT', (frame['number'], plan)
            assert plan['blocked_by'] == ['response_evidence']
            assert plan['response_evidence']['recognized'] == 0
    assert seen == target
    assert old_pass == 5
    assert new_pass == 0


@pytest.mark.skipif(not RUN.exists(), reason='缺少 195009 实机录制')
def test_recorded_low_hp_discard_requires_required_count():
    frames = _scan_run()
    assert frames
    discard = [frame for frame in frames
               if frame.get('stage') == 'DISCARD_SELECTION']
    assert discard
    old_confirm = 0
    changed = []
    for frame in discard:
        old_plan = frame.get('plan') or {}
        plan = UiPilot().plan(frame)
        if old_plan.get('step') == 'CONFIRM':
            old_confirm += 1
            if plan.get('step') != 'CONFIRM':
                changed.append(frame.get('number'))
        if plan.get('step') == 'CONFIRM':
            evidence = plan.get('discard_evidence') or {}
            assert evidence.get('selected') == evidence.get('required'), (
                frame.get('number'), evidence)
    assert old_confirm >= 1
    assert 5306 in changed  # 旧计划“客户端已自动选好弃牌”，实际只选了 1/3 张
