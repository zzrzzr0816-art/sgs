# -*- coding: utf-8 -*-
"""同一 action_id 重复点击保护：2 次未验证效果后停止重试（EFFECT_UNVERIFIED）。

只实例化 LiveRunner 的纯逻辑部分（__new__ + 最小状态），不启动采集、不点真实窗口。
"""
import json
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from 屏幕桥接.live_runner import (MAX_ACTION_ATTEMPTS, REASON_EFFECT_UNVERIFIED,
                                   LiveRunner)


class _FakeWindow:
    label = '三国杀 | 431x788 | pid 1'
    hwnd = 123456


class _FakePilot:
    def __init__(self):
        self.pending = None
        self.proposed_pending = None
        self.verified_draft_slot = None
        self.draft_slot = None
        self.history = []

    def input_sent(self):
        self.pending = self.proposed_pending


class _FakeWorker:
    def __init__(self):
        self.pilot = _FakePilot()


def make_runner(tmp_path):
    runner = LiveRunner.__new__(LiveRunner)
    runner.output = Path(tmp_path)
    runner.frames_dir = runner.output / 'frames'
    runner.frames_dir.mkdir(parents=True, exist_ok=True)
    runner.window = _FakeWindow()
    runner.worker = _FakeWorker()
    runner.sequence = 10
    runner.clicks = 0
    runner.auto = True
    runner.single_requested = False
    runner.hand_only = False
    runner.draft_only = False
    runner.pending_effect = None
    runner.last_error = None
    runner.last_click = None
    runner.max_clicks = 100
    runner.max_frame_age = 10.0
    runner.interval = 0.0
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
    runner.ui_fallback = False
    runner.started_at = '2026-11-28T19:00:00+08:00'
    runner.frame_policy = 'periodic'
    runner.max_saved_frames = 3000
    runner._frames_saved = 0
    runner._frames_dropped = 0
    runner._frame_budget_logged = False
    runner._world_status_counts = {}
    runner._decision_status_counts = {}
    runner._plan_source_counts = {}
    runner._click_plan_counts = {'TOTAL': 0}
    return runner


def rows(runner):
    path = runner.output / 'inputs.jsonl'
    return [json.loads(line) for line in path.open(encoding='utf-8')]


def test_two_unverified_attempts_block_the_action(tmp_path):
    runner = make_runner(tmp_path)
    runner._note_action_attempt('a1')
    runner._note_unverified_action('a1')
    assert runner.auto is True  # 第一次未验证不立即停
    assert 'a1' not in runner._blocked_actions
    runner._note_action_attempt('a1')
    runner._note_unverified_action('a1')
    assert 'a1' in runner._blocked_actions
    assert runner.auto is False
    assert runner.single_requested is False
    log = rows(runner)
    unverified = [row for row in log if row['kind'] == 'EFFECT_UNVERIFIED']
    blocked = [row for row in log if row['kind'] == 'ACTION_BLOCKED']
    assert len(unverified) == 2
    assert unverified[-1]['unverified_count'] == MAX_ACTION_ATTEMPTS
    assert len(blocked) == 1
    assert blocked[0]['reason_code'] == REASON_EFFECT_UNVERIFIED
    assert blocked[0]['action_id'] == 'a1'


def test_verified_effect_clears_the_guard(tmp_path):
    runner = make_runner(tmp_path)
    runner._action_attempts['a1'] = 1
    runner._unverified_actions['a1'] = 1
    runner.pending_effect = {
        'before': {'stage': 'PROMPT_PANEL'},
        'before_frame_path': None,
        'plan': {'action_id': 'a1'},
        'at': 0.0,
        'expect': 'STAGE_CHANGED',
        'action_id': 'a1',
        'timeout': 0.0,
    }
    runner._save_evidence = lambda packet: None
    packet = {'analysis': {'ok': True}, 'sequence': 11, 'frame_path': None,
              'frame': {'stage': 'PLAY'}}
    runner._verify_effect(packet)
    assert runner._unverified_actions == {}
    assert runner._action_attempts == {}
    log = rows(runner)
    assert log[-1]['kind'] == 'EFFECT_VERIFICATION' and log[-1]['verified'] is True


def _click_packet(action_id='a1'):
    return {
        'analysis': {'ok': True,
                     'plan': {'kind': 'CLICK', 'action_id': action_id,
                              'step': 'SELECT_CARD', 'expect': 'CARD_SELECTED',
                              'point': [10, 10]}},
        'image': np.zeros((788, 431, 3), np.uint8),
        'monotonic_ns': time.monotonic_ns(),
        'frame': {'stage': 'PROMPT_PANEL', 'source_sha256': 'sha'},
        'sequence': 12,
    }


def test_maybe_click_refuses_blocked_action_without_sending_input(tmp_path):
    runner = make_runner(tmp_path)
    runner._blocked_actions.add('a1')
    runner._maybe_click(_click_packet())  # 第一次记录拒绝
    runner.auto = True
    runner._maybe_click(_click_packet())  # 同一动作不重复刷屏
    assert runner.clicks == 0
    assert runner.auto is False
    log = rows(runner)
    refused = [row for row in log if row['kind'] == 'CLICK_REFUSED']
    assert len(refused) == 1
    assert refused[0]['reason_code'] == REASON_EFFECT_UNVERIFIED
    assert refused[0]['action_id'] == 'a1'
    assert runner._refusals.get(REASON_EFFECT_UNVERIFIED, 0) >= 1


def test_maybe_click_blocks_after_two_attempts_before_third(tmp_path):
    runner = make_runner(tmp_path)
    runner._action_attempts['a1'] = MAX_ACTION_ATTEMPTS
    runner._maybe_click(_click_packet())
    assert runner.clicks == 0
    assert 'a1' in runner._blocked_actions
    assert runner.auto is False
    kinds = [row['kind'] for row in rows(runner)]
    assert 'ACTION_BLOCKED' in kinds


def test_new_action_slot_is_allowed_after_match_reset(tmp_path):
    runner = make_runner(tmp_path)
    runner._blocked_actions.add('a1')
    runner._action_attempts['a1'] = 2
    runner._unverified_actions['a1'] = 2
    runner._reset_action_guard()
    assert runner._blocked_actions == set()
    assert runner._action_attempts == {}
    assert runner._unverified_actions == {}


def test_session_summary_reports_blocked_and_attempts(tmp_path):
    runner = make_runner(tmp_path)
    runner._note_action_attempt('a1')
    runner._note_action_attempt('a1')
    runner._note_unverified_action('a1')
    runner._note_unverified_action('a1')
    runner.clicks = 2
    runner.auto = False
    runner._write_session_summary()
    summary = json.loads((runner.output / 'session.json').read_text(encoding='utf-8'))
    assert summary['blocked_actions'] == ['a1']
    assert summary['blocked_action_count'] == 1
    assert summary['action_attempts'] == {'a1': 2}
    assert summary['unverified_action_count'] == 1
