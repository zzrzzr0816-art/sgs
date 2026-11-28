# -*- coding: utf-8 -*-
"""固定点击程序接入：ui_policy structured_action + live_runner 固定三步执行。"""
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from 屏幕桥接 import live_runner as live_runner_module
from 屏幕桥接.action_clicker import execute_action_click
from 屏幕桥接.live_capture import LockedWindow
from 屏幕桥接.live_input import ClickRefused
from 屏幕桥接.live_runner import LiveRunner
from 屏幕桥接.ui_policy import UiPilot

ROOT = Path(__file__).resolve().parents[1]
RUN_191126 = ROOT / '对局记录' / '实机识屏_20261128_191126'


# ---- frame builders -------------------------------------------------------

def card(name='杀', suit='spade', rank=9, center=(68, 729), **extra):
    row = {'name': name, 'suit': suit, 'rank': rank, 'status': 'RECOGNIZED',
           'center': list(center), 'left': center[0] - 10, 'top': center[1] - 65,
           'selected': False, 'visible_width': 86}
    row.update(extra)
    return row


def board():
    return {'TOP': {'hp': 3, 'relationship': 'ENEMY', 'target': [218, 180]},
            'LEFT': {'hp': 4, 'relationship': 'ENEMY', 'target': [78, 375]},
            'SELF': {'hp': 4, 'relationship': 'SELF', 'target': [361, 673]},
            'RIGHT': {'hp': 4, 'relationship': 'ALLY', 'target': [360, 375]}}


def seat_labels():
    return {'TOP': {'seat': 4}, 'LEFT': {'seat': 1},
            'RIGHT': {'seat': 3}, 'SELF': {'seat': None}}


def play_frame(**changes):
    frame = {
        'stage': 'PLAY', 'source_sha256': 'fixture-sha', 'prompt': '当前应当你出牌了',
        'own_seat': 2, 'own_max_hp': 4, 'hand_complete': True,
        'controls': [{'id': 'panel_confirm', 'label_zh': '确定', 'center': [154, 522],
                      'enabled': True},
                     {'id': 'play_right_button', 'label_zh': '结束出牌',
                      'center': [273, 522], 'enabled': True}],
        'hand': [card('杀', 'spade', 9, (68, 729)),
                 card('闪', 'diamond', 6, (116, 729))],
        'board': board(), 'seat_labels': seat_labels(),
        'prompt_observation': {'prompt_text': '当前应当你出牌了',
                               'prompt_class': None},
    }
    frame.update(changes)
    return frame


def nullification_frame(**changes):
    frame = {
        'stage': 'PROMPT_PANEL', 'source_sha256': 'null-sha',
        'prompt': '决斗对黄月英即将生效 是否使用无懈可击？',
        'prompt_observation': {'prompt_text': '决斗对黄月英即将生效 是否使用无懈可击？',
                               'prompt_class': 'NULLIFICATION'},
        'controls': [{'id': 'panel_confirm', 'label_zh': '确定', 'center': [154, 522],
                      'enabled': True},
                     {'id': 'panel_cancel', 'label_zh': '取消', 'center': [274, 522]}],
        'hand': [card('杀', 'spade', 9, (21, 729)),
                 card('无懈可击', 'heart', 13, (200, 729))],
        'board': board(), 'seat_labels': seat_labels(), 'own_seat': 2,
        'hand_complete': True,
    }
    frame.update(changes)
    return frame


# ---- 1. ui_policy structured actions -------------------------------------

def test_play_plan_carries_use_card_structured_action():
    frame = play_frame()
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['action_kind'] == 'USE_CARD'
    structured = plan['structured_action']
    assert structured['kind'] == 'USE_CARD'
    assert structured['card'] == {'name': '杀', 'suit': 'spade', 'rank': 9}
    assert structured['targets'] == [4]  # TOP = 4 号位（来自 seat_labels）


def test_seat_unmapped_means_no_structured_action():
    frame = play_frame(seat_labels={}, own_seat=None)
    plan = UiPilot().plan(frame)
    # 计划仍然存在（单步点击仍带 point_source），但没有可执行的结构化动作。
    assert plan['kind'] == 'CLICK'
    assert 'structured_action' not in plan


def test_nullification_plan_carries_respond_structured_action():
    plan = UiPilot().plan(nullification_frame())
    structured = plan['structured_action']
    assert structured['kind'] == 'RESPOND'
    assert structured['card'] == {'name': '无懈可击', 'suit': 'heart', 'rank': 13}
    # 同名手牌消歧：响应动作可带 card_center（来自当前帧牌位），不改变语义
    assert structured.get('card_center') in (None, [80, 729], [200, 729])


def test_skill_prompt_plan_carries_prompt_response():
    frame = {
        'stage': 'PROMPT_PANEL', 'source_sha256': 'skill-sha',
        'prompt': '是否放弃，拿其中牌、武器牌和（决斗]，然后你强化伤害',
        'prompt_observation': {'prompt_text': '是否放弃，拿其中牌',
                               'prompt_class': 'ITEM_DESCRIPTION'},
        'controls': [{'id': 'panel_confirm', 'label_zh': '确定', 'center': [154, 522],
                      'enabled': True},
                     {'id': 'panel_cancel', 'label_zh': '取消', 'center': [274, 522]}],
        'hand': [card('过河拆桥', 'club', 3, (21, 729))],
        'board': board(), 'seat_labels': seat_labels(), 'own_seat': 2,
        'skill_window': {'skill': '裸衣', 'actor': 'SELF', 'status': 'CONFIRMED',
                         'phase': 'PROMPT'},
        'skill_prompt': {'name': '裸衣', 'actor': 'SELF', 'status': 'CANDIDATE'},
    }
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['action_kind'] == 'SKILL'
    assert plan['structured_action'] == {'kind': 'PROMPT_RESPONSE',
                                         'skill': '裸衣', 'decision': 'CONFIRM'}


def test_passive_skill_yields_passive_and_no_click_plan():
    frame = {
        'stage': 'PROMPT_PANEL', 'source_sha256': 'passive-sha',
        'prompt': '请选择', 'prompt_observation': {'prompt_text': '请选择',
                                                  'prompt_class': None},
        'controls': [{'id': 'panel_confirm', 'label_zh': '确定', 'center': [154, 522],
                      'enabled': True},
                     {'id': 'panel_cancel', 'label_zh': '取消', 'center': [274, 522]}],
        'hand': [], 'board': board(), 'seat_labels': seat_labels(), 'own_seat': 2,
        'skill_window': {'skill': '裸衣', 'actor': 'SELF', 'status': 'CONFIRMED',
                         'phase': 'PROMPT'},
    }
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'WAIT'
    assert plan['structured_action'] == {'kind': 'PASSIVE', 'skill': '裸衣'}


# ---- 2. live_runner fixed-step execution ---------------------------------

class _Receipt:
    def __init__(self, x, y, dry_run=False):
        self.x, self.y, self.dry_run = x, y, dry_run

    def to_dict(self):
        return {'client_x': self.x, 'client_y': self.y, 'dry_run': self.dry_run,
                'method': 'DRY_RUN' if self.dry_run else 'SEND_INPUT'}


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


def make_runner(tmp_path, frames, *, auto=True, max_clicks=10, dry_run=False):
    runner = LiveRunner.__new__(LiveRunner)
    runner.output = Path(tmp_path)
    runner.frames_dir = runner.output / 'frames'
    runner.frames_dir.mkdir(parents=True, exist_ok=True)
    runner.window = _FakeWindow()
    runner.capture = _FakeCapture(frames)
    runner.worker = _FakeWorker(runner.capture)
    runner.sequence = 1
    runner.clicks = 0
    runner.auto = auto
    runner.single_requested = False
    runner.hand_only = False
    runner.draft_only = False
    runner.dry_run = dry_run
    runner.pending_effect = None
    runner.last_error = None
    runner.last_click = None
    runner.max_clicks = max_clicks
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
    runner._save_evidence = lambda packet: None
    return runner


def _plan(action, action_id='structured-action'):
    return {'kind': 'CLICK', 'action_id': action_id, 'step': 'SELECT_CARD',
            'point': [10, 10], 'expect': 'CARD_SELECTED',
            'structured_action': action}


def _packet(plan):
    return {'analysis': {'ok': True, 'plan': plan},
            'image': np.zeros((788, 431, 3), np.uint8),
            'monotonic_ns': time.monotonic_ns(),
            'frame': {'stage': 'PLAY', 'source_sha256': 'sha'},
            'sequence': 2}


def _use_card_steps_frames(base=None):
    base = base or play_frame()
    initial = json.loads(json.dumps(base))
    selected = json.loads(json.dumps(base))
    selected['hand'][0]['selected'] = True
    target_selected = json.loads(json.dumps(selected))
    target_selected['selected_targets'] = ['TOP']
    done = json.loads(json.dumps(target_selected))
    done['stage'] = 'PLAY'
    # 出牌成功后：手牌减少、选中与目标清空（与真实客户端一致）
    done['hand'] = done['hand'][1:]
    done['hand'][0]['selected'] = False
    done['selected_targets'] = []
    return ([initial, selected, selected, target_selected, target_selected, done]
            + [done] * 6)


def _use_card_action():
    return {'kind': 'USE_CARD', 'card': {'name': '杀', 'suit': 'spade', 'rank': 9},
            'targets': [4]}


def test_use_card_executes_three_fixed_steps_and_counts_budget(tmp_path, monkeypatch):
    clicks = []

    def fake_click(window, x, y, **kwargs):
        clicks.append((int(x), int(y), kwargs.get('dry_run', False)))
        return _Receipt(int(x), int(y), kwargs.get('dry_run', False))

    monkeypatch.setattr(live_runner_module, 'click_client', fake_click)
    runner = make_runner(tmp_path, _use_card_steps_frames(), max_clicks=10)
    runner._maybe_click(_packet(_plan(_use_card_action())))
    assert clicks == [(68, 729, False), (218, 180, False), (154, 522, False)]
    assert runner.clicks == 3  # 每步 clicks += 1，预算递减
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    assert any(row['kind'] == 'STRUCTURED_ACTION' for row in log)
    assert not any(row['kind'] == 'structured_action_refused' for row in log)


def test_budget_refusal_stops_fixed_steps_and_records_code(tmp_path, monkeypatch):
    clicks = []

    def fake_click(window, x, y, **kwargs):
        clicks.append((int(x), int(y)))
        return _Receipt(int(x), int(y))

    monkeypatch.setattr(live_runner_module, 'click_client', fake_click)
    runner = make_runner(tmp_path, _use_card_steps_frames(), max_clicks=1)
    runner._maybe_click(_packet(_plan(_use_card_action(), action_id='budget-action')))
    assert len(clicks) == 1  # 只完成第一步，预算用尽
    assert runner.clicks == 1
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    refused = [row for row in log if row['kind'] == 'structured_action_refused']
    assert refused and refused[-1]['reason_code'] == 'BUDGET_REACHED'
    assert 'budget-action' in runner._structured_blocked


def test_refused_structured_action_is_not_retried(tmp_path, monkeypatch):
    calls = []

    def fake_click(window, x, y, **kwargs):
        calls.append((x, y))
        raise ClickRefused('MINIMIZED', '目标窗口已最小化，请先恢复')

    monkeypatch.setattr(live_runner_module, 'click_client', fake_click)
    runner = make_runner(tmp_path, _use_card_steps_frames())
    plan = _plan(_use_card_action(), action_id='minimized-action')
    runner._maybe_click(_packet(plan))
    assert runner.clicks == 0
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    refused = [row for row in log if row['kind'] == 'structured_action_refused']
    assert refused and refused[-1]['reason_code'] == 'MINIMIZED'
    # 同一 action 再来一帧：不再执行、只记一次跳过。
    runner.auto = True
    runner._maybe_click(_packet(plan))
    runner.auto = True
    runner._maybe_click(_packet(plan))
    assert len(calls) == 1
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    skipped = [row for row in log
               if row['kind'] == 'CLICK_REFUSED'
               and row['reason_code'] == 'STRUCTURED_REFUSED']
    assert len(skipped) == 1


def test_prompt_response_confirms_with_one_click(tmp_path, monkeypatch):
    calls = []

    def fake_click(window, x, y, **kwargs):
        calls.append((int(x), int(y)))
        return _Receipt(int(x), int(y))

    monkeypatch.setattr(live_runner_module, 'click_client', fake_click)
    prompt_frame = nullification_frame()
    prompt_frame['prompt'] = '是否发动裸衣'
    prompt_frame['prompt_observation'] = {'prompt_text': '是否发动裸衣',
                                          'prompt_class': 'ITEM_DESCRIPTION'}
    prompt_frame['skill_window'] = {'skill': '裸衣', 'actor': 'SELF',
                                    'status': 'CONFIRMED', 'phase': 'PROMPT'}
    prompt_frame['skill_prompt'] = {'name': '裸衣', 'actor': 'SELF'}
    done = json.loads(json.dumps(prompt_frame))
    done['stage'] = 'PLAY'
    runner = make_runner(tmp_path, [prompt_frame, done])
    action = {'kind': 'PROMPT_RESPONSE', 'skill': '裸衣', 'decision': 'CONFIRM'}
    runner._maybe_click(_packet(_plan(action, action_id='prompt-action')))
    assert calls == [(154, 522)]
    assert runner.clicks == 1


def test_passive_structured_action_never_clicks(tmp_path, monkeypatch):
    calls = []

    def fake_click(window, x, y, **kwargs):
        calls.append((x, y))
        return _Receipt(int(x), int(y))

    monkeypatch.setattr(live_runner_module, 'click_client', fake_click)
    runner = make_runner(tmp_path, [play_frame()])
    plan = {'kind': 'WAIT', 'reason_zh': '被动/锁定技自动发动',
            'structured_action': {'kind': 'PASSIVE', 'skill': '裸衣'}}
    runner._maybe_click(_packet(plan))
    assert calls == []
    assert runner.clicks == 0
    assert not (runner.output / 'inputs.jsonl').exists()


def test_successful_structured_action_is_cooldown_guarded(tmp_path, monkeypatch):
    calls = []

    def fake_click(window, x, y, **kwargs):
        calls.append((int(x), int(y)))
        return _Receipt(int(x), int(y))

    monkeypatch.setattr(live_runner_module, 'click_client', fake_click)
    runner = make_runner(tmp_path, _use_card_steps_frames())
    plan = _plan(_use_card_action(), action_id='cooldown-action')
    runner._maybe_click(_packet(plan))
    assert len(calls) == 3
    # 同一帧残留：冷却期内不重复执行同一结构化动作。
    runner.auto = True
    runner._maybe_click(_packet(plan))
    assert len(calls) == 3


def test_dry_run_does_not_send_input_or_consume_budget(tmp_path, monkeypatch):
    calls = []

    def fake_click(window, x, y, **kwargs):
        calls.append((int(x), int(y), bool(kwargs.get('dry_run'))))
        return _Receipt(int(x), int(y), kwargs.get('dry_run', False))

    monkeypatch.setattr(live_runner_module, 'click_client', fake_click)
    runner = make_runner(tmp_path, [play_frame()], dry_run=True)
    runner._maybe_click(_packet(_plan(_use_card_action(), action_id='dry-action')))
    assert calls == [(68, 729, True), (218, 180, True), (154, 522, True)]
    assert all(dry for _, _, dry in calls)
    assert runner.clicks == 0


# ---- 3. offline demo on real recorded frames -----------------------------

def _real_frame(number, run=RUN_191126):
    path = run / 'observations.jsonl'
    if not path.exists():
        return None
    needle = f'"number": {number},'
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            if needle not in line:
                continue
            try:
                frame = json.loads(line)
            except json.JSONDecodeError:
                continue
            if frame.get('number') == number:
                return frame
    return None


@pytest.mark.skipif(not RUN_191126.exists(), reason='缺少 191126 实机录制')
def test_recorded_2445_use_card_three_step_coordinates():
    frame = _real_frame(2445)
    if frame is None:
        pytest.skip('缺少 frame 2445')
    plan = UiPilot().plan(frame)
    structured = plan.get('structured_action')
    assert structured and structured['kind'] == 'USE_CARD'
    assert structured['card']['name'] == '杀'
    recorded = []

    def dry_clicker(x, y, **kwargs):
        recorded.append((int(x), int(y)))
        return {'client_x': int(x), 'client_y': int(y), 'dry_run': True}

    result = execute_action_click(None, structured,
                                  frame_provider=lambda: frame,
                                  clicker=dry_clicker, dry_run=True)
    assert result['ok'] and result['dry_run'] is True
    assert recorded == [(68, 729), (218, 180), (154, 522)]
    assert [step['step'] for step in result['steps']] == [
        'SELECT_CARD', 'SELECT_TARGET', 'CONFIRM']


@pytest.mark.skipif(not RUN_191126.exists(), reason='缺少 191126 实机录制')
def test_recorded_2766_respond_two_step_coordinates():
    frame = _real_frame(2766)
    if frame is None:
        pytest.skip('缺少 frame 2766')
    plan = UiPilot().plan(frame)
    structured = plan.get('structured_action')
    assert structured and structured['kind'] == 'RESPOND'
    recorded = []

    def dry_clicker(x, y, **kwargs):
        recorded.append((int(x), int(y)))
        return {'client_x': int(x), 'client_y': int(y), 'dry_run': True}

    result = execute_action_click(None, structured,
                                  frame_provider=lambda: frame,
                                  clicker=dry_clicker, dry_run=True)
    assert result['ok']
    assert recorded == [(200, 729), (154, 522)]
    assert [step['step'] for step in result['steps']] == [
        'SELECT_CARD', 'CONFIRM']
