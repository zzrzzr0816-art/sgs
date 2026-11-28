# -*- coding: utf-8 -*-
"""task-36：AI 建议 → 固定点击；以及 task-33 新识别字段消费（prompt_request /
conversion_map / 可信 hand_complete / 金色选中框目标验证）。"""
import inspect
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from 屏幕桥接 import live_runner as live_runner_module
from 屏幕桥接.live_runner import LiveRunner, TARGET_STEP_TIMEOUT
from 屏幕桥接.ui_policy import UiPilot, build_suggestion_plan

ROOT = Path(__file__).resolve().parents[1]
# 固定帧时间：建议写入时间与它比较（本地时间戳 vs 帧 UTC 时间）。
BASE_FRAME_UTC = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
BASE_WRITTEN_LOCAL = (BASE_FRAME_UTC.astimezone()
                      .replace(tzinfo=None).isoformat(timespec='seconds'))


# ---- shared frames -------------------------------------------------------

def card(name='杀', suit='club', rank=9, center=(68, 729), **extra):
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


def play_frame(**changes):
    frame = {
        'stage': 'PLAY', 'source_sha256': 'ai-sha', 'prompt': '当前应当你出牌了',
        'hand_complete': True, 'own_seat': 2, 'own_max_hp': 4,
        'controls': [{'id': 'panel_confirm', 'label_zh': '确定',
                      'center': [154, 522], 'enabled': True}],
        'hand': [card('杀', 'club', 9, (68, 729))],
        'board': board(hp=4), 'seat_labels': SEATS,
    }
    frame.update(changes)
    return frame


def suggestion_row(action, *, seq=1, evidence_frame=1, stage='PLAY', window=None,
                   written_at=None):
    row = {'seq': seq, 'evidence_frame': evidence_frame, 'stage': stage,
           'written_at': written_at or BASE_WRITTEN_LOCAL, 'action': action}
    if window is not None:
        row['window'] = window
    return row


def seconds_ago_written(seconds):
    return (BASE_FRAME_UTC - timedelta(seconds=seconds)).astimezone() \
        .replace(tzinfo=None).isoformat(timespec='seconds')


def use_card_action():
    return {'kind': 'USE_CARD', 'card': {'name': '杀', 'suit': 'club', 'rank': 9},
            'targets': [4]}


# ---- 1. build_suggestion_plan ------------------------------------------

def test_build_use_card_suggestion_requires_hand_evidence():
    frame = play_frame()
    plan = build_suggestion_plan(frame, use_card_action())
    assert plan and plan['kind'] == 'CLICK'
    assert plan['structured_action'] == use_card_action()
    assert plan['point'] == [68, 729]
    assert plan['point_source']['kind'] == 'CARD_BBOX'
    # 建议的牌不在已确认手牌里 → 证据不足，不给计划
    bad = dict(use_card_action(), card={'name': '闪', 'suit': 'heart', 'rank': 2})
    assert build_suggestion_plan(frame, bad) is None
    # 目标座位非法
    assert build_suggestion_plan(
        frame, dict(use_card_action(), targets=[9])) is None


def test_build_passive_and_prompt_response_suggestions():
    passive = build_suggestion_plan(play_frame(), {'kind': 'PASSIVE',
                                                   'skill': '奇才'})
    assert passive['kind'] == 'WAIT'
    assert passive['structured_action'] == {'kind': 'PASSIVE', 'skill': '奇才'}
    frame = play_frame(stage='PROMPT_PANEL', prompt='是否发动龙胆')
    confirm = build_suggestion_plan(
        frame, {'kind': 'PROMPT_RESPONSE', 'skill': '龙胆',
                'decision': 'CONFIRM'})
    assert confirm['kind'] == 'CLICK'
    assert confirm['structured_action'] == {'kind': 'PROMPT_RESPONSE',
                                            'skill': '龙胆',
                                            'decision': 'CONFIRM'}


def test_build_discard_suggestion_needs_discard_stage():
    action = {'kind': 'DISCARD', 'cards': [{'name': '杀'}], 'count': 1}
    assert build_suggestion_plan(play_frame(), action) is None
    frame = play_frame(stage='DISCARD_SELECTION', discard_count=1)
    plan = build_suggestion_plan(frame, action)
    assert plan and plan['structured_action']['kind'] == 'DISCARD'


# ---- 2. prompt_request / conversion_map consumption --------------------

def response_prompt_frame(**changes):
    frame = play_frame(
        stage='PROMPT_PANEL', prompt='请出1张闪',
        prompt_observation={'prompt_text': '请出1张闪',
                            'prompt_class': 'RESPONSE_CARD'},
        requested_response=['闪'],
        controls=[{'id': 'panel_confirm', 'label_zh': '确定',
                   'center': [154, 522], 'enabled': True},
                  {'id': 'panel_cancel', 'label_zh': '取消',
                   'center': [274, 522]}],
        prompt_request={'kind': 'RESPONSE_CARD',
                        'need': {'name': '闪', 'count': 1},
                        'cards_needed': 1, 'card_names': ['闪'],
                        'acceptable': [{'name': '闪'},
                                       {'name': '杀', 'via': '龙胆'}],
                        'conversion_skills': ['龙胆']},
        conversion_map={'龙胆': [{'materials': ['杀'], 'as': '闪'}]},
        hand=[card('杀', 'club', 9, (68, 729))],
    )
    frame.update(changes)
    return frame


def test_prompt_request_conversion_suggestion_selects_material():
    plan = UiPilot().plan(response_prompt_frame())
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['structured_action'] == {
        'kind': 'RESPOND', 'card': {'name': '杀'},
        'as_card': '闪', 'skill': '龙胆'}
    assert plan['response_evidence']['suggestion']['as_card'] == '闪'


def test_prompt_request_card_names_and_counts():
    frame = response_prompt_frame(
        prompt_request={'kind': 'RESPONSE_CARD',
                        'need': {'name': '闪', 'count': 2},
                        'cards_needed': 2, 'card_names': ['闪'],
                        'acceptable': [{'name': '闪'}]},
        conversion_map={},
        hand=[card('闪', 'heart', 2, (68, 729))])
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'WAIT'
    assert plan['response_evidence']['required'] == 2
    assert plan['response_evidence']['recognized'] == 1


def test_trusted_hand_complete_reason_allows_cancel():
    # task-33：hand_complete=True 且 hand_complete_reason=None 才是可信完整
    trusted = response_prompt_frame(
        hand_complete=True, hand_complete_reason=None,
        hand=[card('铁索连环', 'club', 3, (21, 729))],
        conversion_map={})
    plan = UiPilot().plan(trusted)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'PASS'
    # 旧帧没有 reason 字段（完整性未经验证）→ 仍然 WAIT，不取消
    legacy = response_prompt_frame(
        hand_complete=True,
        hand=[card('铁索连环', 'club', 3, (21, 729))],
        conversion_map={})
    assert UiPilot().plan(legacy)['kind'] == 'WAIT'
    # 显式不完整原因 → WAIT
    incomplete = response_prompt_frame(
        hand_complete=True, hand_complete_reason='REQUESTED_CARD_MISSING',
        hand=[card('铁索连环', 'club', 3, (21, 729))],
        conversion_map={})
    assert UiPilot().plan(incomplete)['kind'] == 'WAIT'


def test_discard_prompt_request_cards_needed():
    frame = play_frame(stage='DISCARD_SELECTION', discard_count=None, board=board(hp=2),
                       hand=[card('铁索连环', 'club', 3, (21, 729)),
                             card('桃', 'heart', 3, (68, 729)),
                             card('火杀', 'heart', 4, (116, 729)),
                             card('杀', 'spade', 9, (164, 729)),
                             card('无中生有', 'heart', 7, (211, 729))],
                       prompt_request={'kind': 'DISCARD',
                                       'need': {'name': None, 'count': 3},
                                       'cards_needed': 3})
    frame['hand'][0]['selected'] = True
    plan = UiPilot().plan(frame)
    assert plan['kind'] == 'CLICK' and plan['step'] == 'SELECT_CARD'
    assert plan['discard_evidence']['required'] == 3
    assert plan['discard_evidence']['selected'] == 1


# ---- 3. AI suggestion adoption in live_runner -------------------------

class _Receipt:
    def __init__(self, x, y):
        self.x, self.y = x, y

    def to_dict(self):
        return {'client_x': self.x, 'client_y': self.y}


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


def make_runner(tmp_path, frames, *, suggestion_rows=None, max_clicks=10,
                step_timeout=TARGET_STEP_TIMEOUT):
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
    runner.structured_step_timeout = step_timeout
    runner._save_evidence = lambda packet: None
    if suggestion_rows is not None:
        path = runner.output / 'AI建议.jsonl'
        path.write_text('\n'.join(json.dumps(row, ensure_ascii=False)
                                  for row in suggestion_rows) + '\n',
                        encoding='utf-8')
        runner.ai_suggestions_path = path
    else:
        runner.ai_suggestions_path = runner.output / 'AI建议.jsonl'
    runner._ai_cache = {'mtime': None, 'size': None, 'row': None}
    runner._ai_consumed = set()
    runner._ai_ignored = set()
    runner._ai_adopted_count = 0
    runner._ai_ignored_count = 0
    return runner


def _click_frames():
    initial = play_frame()
    selected = play_frame()
    selected['hand'][0]['selected'] = True
    target = json.loads(json.dumps(selected))
    target['selected_targets'] = ['TOP']
    done = json.loads(json.dumps(target))
    done['stage'] = 'PLAY'
    return [initial, selected, selected, target, target, done]


def _packet(plan, frame_number=1):
    frame = play_frame(number=frame_number)
    frame['source_sha256'] = 'sha'
    frame['observed_at'] = BASE_FRAME_UTC.isoformat()
    return {'analysis': {'ok': True, 'plan': plan},
            'image': np.zeros((788, 431, 3), np.uint8),
            'monotonic_ns': time.monotonic_ns(),
            'frame': frame,
            'sequence': frame_number}


def _fake_click(monkeypatch):
    calls = []

    def fake(window, x, y, **kwargs):
        calls.append((int(x), int(y)))
        return _Receipt(int(x), int(y))

    monkeypatch.setattr(live_runner_module, 'click_client', fake)
    return calls


def test_fresh_ai_suggestion_is_adopted_and_executed(tmp_path, monkeypatch):
    calls = _fake_click(monkeypatch)
    rows = [suggestion_row(use_card_action(), seq=11, evidence_frame=8)]
    runner = make_runner(tmp_path, _click_frames(), suggestion_rows=rows)
    runner._maybe_click(_packet({'kind': 'WAIT'}, frame_number=10))
    assert calls == [(68, 729), (218, 180), (154, 522)]
    assert runner._ai_adopted_count == 1
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    assert any(row['kind'] == 'AI_SUGGESTION_ADOPTED' for row in log)
    assert any(row['kind'] == 'STRUCTURED_ACTION' for row in log)


def test_stale_ai_suggestion_is_ignored_and_falls_back(tmp_path, monkeypatch):
    calls = _fake_click(monkeypatch)
    rows = [suggestion_row(use_card_action(), seq=12, evidence_frame=1,
                           written_at=seconds_ago_written(10))]
    runner = make_runner(tmp_path, _click_frames(), suggestion_rows=rows)
    runner._maybe_click(_packet({'kind': 'WAIT'}, frame_number=40))
    assert calls == []
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    ignored = [row for row in log if row['kind'] == 'AI_SUGGESTION_IGNORED']
    assert ignored and ignored[-1]['reason_code'] == 'stale_by_time'
    assert runner._ai_ignored_count == 1
    assert runner._ai_adopted_count == 0


def test_stage_mismatch_ai_suggestion_is_ignored(tmp_path, monkeypatch):
    calls = _fake_click(monkeypatch)
    rows = [suggestion_row(use_card_action(), seq=13, evidence_frame=1,
                           stage='PROMPT_PANEL')]
    runner = make_runner(tmp_path, _click_frames(), suggestion_rows=rows)
    runner._maybe_click(_packet({'kind': 'WAIT'}, frame_number=2))
    assert calls == []
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    ignored = [row for row in log if row['kind'] == 'AI_SUGGESTION_IGNORED']
    assert ignored and ignored[-1]['reason_code'] == 'stage_mismatch'


def test_ai_suggestion_budget_exhausted_does_not_click(tmp_path, monkeypatch):
    calls = _fake_click(monkeypatch)
    rows = [suggestion_row(use_card_action(), seq=14, evidence_frame=1)]
    runner = make_runner(tmp_path, _click_frames(), suggestion_rows=rows,
                         max_clicks=1)
    runner.clicks = 1
    runner._maybe_click(_packet({'kind': 'WAIT'}, frame_number=2))
    assert calls == []
    assert runner._ai_adopted_count == 0
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    assert any(row['kind'] == 'CLICK_BUDGET_REACHED' for row in log)


def test_passive_ai_suggestion_never_clicks(tmp_path, monkeypatch):
    calls = _fake_click(monkeypatch)
    rows = [suggestion_row({'kind': 'PASSIVE', 'skill': '奇才'},
                           seq=15, evidence_frame=1)]
    runner = make_runner(tmp_path, [play_frame()], suggestion_rows=rows)
    runner._maybe_click(_packet({'kind': 'WAIT'}, frame_number=2))
    assert calls == []
    assert runner.clicks == 0


# ---- 4. gold-frame target evaluation hook -----------------------------

def test_target_selection_uses_recognizer_gold_frame(tmp_path, monkeypatch):
    calls = _fake_click(monkeypatch)
    evaluated = []

    def fake_evaluate(image, expected_seat=None, anchors=None):
        evaluated.append((expected_seat, anchors))
        return {'verified': True, 'seat': expected_seat, 'kind': 'GOLD_BORDER',
                'reason': 'VERIFIED', 'evidence': []}

    monkeypatch.setattr(live_runner_module, 'evaluate_target_selection',
                        fake_evaluate)

    def frames():
        initial = play_frame()
        selected = play_frame()
        selected['hand'][0]['selected'] = True
        target = json.loads(json.dumps(selected))
        target['selected_targets'] = None  # 只用金色框证据
        target['target_lines'] = []
        done = json.loads(json.dumps(target))
        done['stage'] = 'PLAY'
        return [initial, selected, selected, target, target, done]

    runner = make_runner(tmp_path, frames())
    plan = build_suggestion_plan(play_frame(), use_card_action())
    assert plan['structured_action']['kind'] == 'USE_CARD'
    runner._maybe_click(_packet(plan, frame_number=2))
    assert runner.clicks == 3  # 金色框出现即视为目标已选中，不误拒
    assert evaluated and evaluated[0][0] == 'TOP'  # 期望座位映射成屏幕角色
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    assert not any(row['kind'] == 'structured_action_refused' for row in log)


def test_target_selection_without_gold_frame_still_refused(tmp_path, monkeypatch):
    _fake_click(monkeypatch)
    monkeypatch.setattr(live_runner_module, 'evaluate_target_selection',
                        lambda *a, **k: {'verified': False,
                                         'reason': 'NO_EVIDENCE'})

    def frames():
        initial = play_frame()
        selected = play_frame()
        selected['hand'][0]['selected'] = True
        target = json.loads(json.dumps(selected))
        target['selected_targets'] = None
        target['target_lines'] = []
        target['controls'] = []
        return [initial, selected, selected, target, target, target, target]

    runner = make_runner(tmp_path, frames(), step_timeout=0.2)
    runner._maybe_click(_packet(build_suggestion_plan(
        play_frame(), use_card_action()), frame_number=2))
    log = [json.loads(line) for line in
           (runner.output / 'inputs.jsonl').open(encoding='utf-8')]
    refused = [row for row in log if row['kind'] == 'structured_action_refused']
    assert refused and refused[-1]['reason_code'] == 'SELECT_TARGET_NOT_VERIFIED'


# ---- 5. CLI + session stats -------------------------------------------

def test_live_app_exposes_ai_suggestions_argument():
    from 屏幕桥接 import live_app
    source = inspect.getsource(live_app.main)
    assert "'--ai-suggestions'" in source
    assert 'ai_suggestions=args.ai_suggestions' in source
    signature = inspect.signature(live_app.LiveConsole.__init__)
    assert signature.parameters['ai_suggestions'].default is None


def test_session_summary_reports_ai_counts(tmp_path, monkeypatch):
    _fake_click(monkeypatch)
    rows = [suggestion_row(use_card_action(), seq=21, evidence_frame=1)]
    runner = make_runner(tmp_path, _click_frames(), suggestion_rows=rows)
    runner._maybe_click(_packet({'kind': 'WAIT'}, frame_number=2))
    runner.started_at = '2026-11-28T19:00:00+08:00'
    runner.ui_fallback = False
    runner.frame_policy = 'periodic'
    runner.max_saved_frames = 3000
    runner._frames_saved = 0
    runner._frames_dropped = 0
    runner._frame_budget_logged = False
    runner._world_status_counts = {}
    runner._decision_status_counts = {}
    runner._plan_source_counts = {}
    runner._click_plan_counts = {'TOTAL': 0}
    runner._write_session_summary()
    summary = json.loads((runner.output / 'session.json').read_text(encoding='utf-8'))
    assert summary['ai_suggestion_adopted'] == 1
    assert 'AI建议.jsonl' in summary['ai_suggestions_path']
