"""live_runner 异常隔离、验证诊断与拒绝统计的离线用例。

LiveRunner 的真实循环依赖窗口采集；这里只实例化其纯逻辑部分
（__new__ + 最小状态），不启动采集、不发送任何输入。
"""
import json
import threading
from pathlib import Path

import numpy as np
import pytest

from 屏幕桥接.live_capture import LockedWindow
from 屏幕桥接.live_runner import (DEFAULT_FRAME_POLICY, DEFAULT_MAX_SAVED_FRAMES,
                                   DEFAULT_VERIFY_TIMEOUT, GENERAL_ENTERED_TIMEOUT,
                                   FRAME_POLICIES, MAX_CONSECUTIVE_ERRORS, LiveRunner,
                                   _error_backoff, _observation_diff,
                                   _resolve_frame_capture, _should_disable_auto)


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


def _make_runner(tmp_path):
    runner = LiveRunner.__new__(LiveRunner)
    runner.output = Path(tmp_path)
    runner.frames_dir = runner.output / 'frames'
    runner.frames_dir.mkdir(parents=True, exist_ok=True)
    runner.window = _FakeWindow()
    runner.worker = _FakeWorker()
    runner.sequence = 7
    runner.clicks = 0
    runner.auto = True
    runner.single_requested = False
    runner.last_error = None
    runner.last_click = None
    runner._latest = None
    runner._latest_lock = threading.RLock()
    runner._consecutive_errors = 0
    runner._error_count = 0
    runner._refusals = {}
    runner.started_at = '2026-11-27T00:00:00+08:00'
    runner.ui_fallback = False
    runner.frame_policy = 'periodic'
    runner.max_saved_frames = DEFAULT_MAX_SAVED_FRAMES
    runner._frames_saved = 0
    runner._frames_dropped = 0
    runner._frame_budget_logged = False
    runner._world_status_counts = {}
    runner._decision_status_counts = {}
    runner._plan_source_counts = {}
    runner._click_plan_counts = {'TOTAL': 0, 'UI_FALLBACK': 0,
                                 'WORLD_ACTION_UI': 0, 'UI_PILOT': 0}
    runner._error_reason_counts = {}
    return runner


def _rows(runner):
    path = runner.output / 'inputs.jsonl'
    return [json.loads(line) for line in path.open(encoding='utf-8')]


def test_backoff_grows_and_is_capped():
    assert _error_backoff(1) == pytest.approx(0.25)
    assert _error_backoff(2) == pytest.approx(0.5)
    assert _error_backoff(3) == pytest.approx(1.0)
    assert _error_backoff(4) == pytest.approx(2.0)
    assert _error_backoff(9) == pytest.approx(2.0)


def test_should_disable_auto_only_after_threshold():
    assert not _should_disable_auto(MAX_CONSECUTIVE_ERRORS - 1)
    assert _should_disable_auto(MAX_CONSECUTIVE_ERRORS)


def test_single_analysis_error_does_not_disable_auto(tmp_path):
    runner = _make_runner(tmp_path)
    runner._record_error('LOOP', "KeyError: 'P2'", fatal=False, sequence=11,
                         traceback_text='Traceback (most recent call last): ...',
                         image=np.zeros((788, 431, 3), np.uint8))
    assert runner.auto is True
    assert runner._error_count == 1
    assert runner._consecutive_errors == 1
    row = _rows(runner)[-1]
    assert row['kind'] == 'ERROR' and row['stage'] == 'LOOP'
    assert row['sequence'] == 11
    assert 'traceback' in row
    assert row['error_frame_path'].endswith('error-000011.png')
    assert (runner.frames_dir / 'error-000011.png').exists()
    assert 'auto_disabled' not in row


def test_repeated_replayed_error_sequence_disables_auto_only_at_limit(tmp_path):
    runner = _make_runner(tmp_path)
    image = np.zeros((788, 431, 3), np.uint8)
    replayed = ['ERROR', 'ERROR', 'OK', 'ERROR', 'ERROR', 'ERROR', 'ERROR', 'ERROR']
    for index, kind in enumerate(replayed, 1):
        if kind == 'OK':
            runner._consecutive_errors = 0
            continue
        runner._record_error('LOOP', "KeyError: 'P2'", fatal=False, sequence=index,
                             traceback_text='tb', image=image)
    assert runner._error_count == 7
    assert runner._consecutive_errors == MAX_CONSECUTIVE_ERRORS
    assert runner.auto is False
    rows = _rows(runner)
    assert any(row['kind'] == 'AUTO_DISABLED_AFTER_ERRORS' for row in rows)
    assert rows[-1]['kind'] == 'AUTO_DISABLED_AFTER_ERRORS'


def test_capture_error_is_fatal_for_the_run(tmp_path):
    runner = _make_runner(tmp_path)
    runner._record_error('CAPTURE', '目标窗口已最小化，请先恢复', fatal=True, sequence=3)
    assert runner.auto is False
    row = _rows(runner)[-1]
    assert row['fatal'] is True and row['stage'] == 'CAPTURE'


def test_success_resets_consecutive_error_counter(tmp_path):
    runner = _make_runner(tmp_path)
    runner._consecutive_errors = 4
    runner._consecutive_errors = 0  # the loop resets this after a good frame
    runner._record_error('LOOP', 'transient', fatal=False, sequence=9)
    assert runner._consecutive_errors == 1
    assert runner.auto is True


def test_observation_diff_names_the_changed_fields():
    before = {'stage': 'PLAY',
              'hand': [{'name': '杀', 'selected': False}],
              'controls': [{'id': 'end', 'label_zh': '结束出牌', 'enabled': True}],
              'selected_targets': []}
    after = {'stage': 'PLAY',
             'hand': [{'name': '杀', 'selected': True}],
             'controls': [{'id': 'confirm', 'label_zh': '确定', 'enabled': True}],
             'selected_targets': ['LEFT']}
    diff = _observation_diff(before, after)
    assert 'hand_selected' in diff['changed']
    assert 'controls' in diff['changed']
    assert 'selected_targets' in diff['changed']
    assert diff['before']['hand_selected'] == 0
    assert diff['after']['hand_selected'] == 1
    assert 'stage' not in diff['changed']


def test_not_observed_verification_keeps_before_after_frames_and_diff(tmp_path):
    runner = _make_runner(tmp_path)
    runner.last_click = {'client_x': 58, 'client_y': 729, 'effect_verified': False}
    runner.pending_effect = {
        'before': {'stage': 'PLAY', 'hand': [{'name': '杀', 'selected': False}]},
        'before_frame_path': 'frames/frame-000007.png',
        'plan': {'action_id': 'a', 'step': 'SELECT_CARD', 'point': [58, 729]},
        'at': 0.0,
        'expect': 'CARD_SELECTED',
        'action_id': 'a',
        'timeout': 0.0,
    }
    runner._save_evidence = lambda packet: None
    packet = {'analysis': {'ok': True}, 'sequence': 8, 'frame_path': 'frames/frame-000008.png',
              'frame': {'stage': 'PLAY', 'hand': [{'name': '杀', 'selected': False}]}}
    runner._verify_effect(packet)
    assert runner.pending_effect is None
    row = _rows(runner)[-1]
    assert row['kind'] == 'EFFECT_VERIFICATION' and row['verified'] is False
    assert row['before_frame_path'] == 'frames/frame-000007.png'
    assert row['frame_path'] == 'frames/frame-000008.png'
    assert row['diff']['changed'] == []
    assert runner.last_click['verification'] == 'NOT_OBSERVED'


def test_session_summary_records_refusal_codes_and_errors(tmp_path):
    runner = _make_runner(tmp_path)
    runner._note_refusal('OCCLUDED')
    runner._note_refusal('STALE')
    runner._note_refusal('STALE')
    runner._record_error('LOOP', 'x', fatal=False, sequence=5)
    runner.auto = False
    runner._write_session_summary()
    summary = json.loads((runner.output / 'session.json').read_text(encoding='utf-8'))
    assert summary['refusal_counts'] == {'OCCLUDED': 1, 'STALE': 2}
    assert summary['error_count'] == 1
    assert summary['ui_fallback'] is False
    assert summary['auto_click_enabled_at_exit'] is False


def test_verification_timeout_constants_are_relaxed():
    # 4s -> 6s default, 8s -> 12s for entering the match, per task contract.
    assert DEFAULT_VERIFY_TIMEOUT == 6.0
    assert GENERAL_ENTERED_TIMEOUT == 12.0


def test_runner_passes_ui_fallback_to_worker_and_keeps_auto_off(tmp_path):
    window = LockedWindow(hwnd=0, title='fixture', pid=0, process='fixture',
                          client_width=431, client_height=788, locked_at=0.0)
    runner = LiveRunner(window, tmp_path / 'fallback_on', ui_fallback=True, hand_only=True)
    assert runner.ui_fallback is True
    assert runner.worker.ui_fallback is True
    assert runner.auto is False  # auto input stays opt-in
    default = LiveRunner(window, tmp_path / 'fallback_off', hand_only=True)
    assert default.ui_fallback is False
    assert default.worker.ui_fallback is False
    assert default.auto is False
    # Continuous-frame policy defaults to the legacy periodic behaviour.
    assert default.frame_policy == DEFAULT_FRAME_POLICY == 'periodic'
    assert default.max_saved_frames == DEFAULT_MAX_SAVED_FRAMES == 3000
    assert default._frames_saved == 0 and default._frames_dropped == 0


def test_frame_policy_defaults_and_resolution_keep_legacy_behaviour():
    import inspect
    signature = inspect.signature(LiveRunner.__init__)
    assert signature.parameters['frame_policy'].default == 'periodic'
    assert signature.parameters['max_saved_frames'].default == 3000
    assert FRAME_POLICIES == ('periodic', 'all', 'match', 'off')
    assert _resolve_frame_capture('periodic', 1) == 'window'
    assert _resolve_frame_capture('periodic', 60) == 'window'
    assert _resolve_frame_capture('periodic', 120) == 'window'
    assert _resolve_frame_capture('periodic', 2) is None
    assert _resolve_frame_capture('periodic', 59) is None
    assert _resolve_frame_capture('all', 7) == 'manual'
    assert _resolve_frame_capture('match', 7, recording=False) is None
    assert _resolve_frame_capture('match', 7, recording=True) == 'manual'
    assert _resolve_frame_capture('off', 1) is None
    assert _resolve_frame_capture('off', 60) is None


def test_invalid_frame_policy_and_budget_are_rejected_before_worker_start(tmp_path):
    window = LockedWindow(hwnd=0, title='fixture', pid=0, process='fixture',
                          client_width=431, client_height=788, locked_at=0.0)
    for index, bad in enumerate(('every_frame', 'ALL', None)):
        with pytest.raises(ValueError):
            LiveRunner(window, tmp_path / f'bad_{index}', frame_policy=bad, hand_only=True)
    with pytest.raises(ValueError):
        LiveRunner(window, tmp_path / 'bad_max', max_saved_frames=0, hand_only=True)


def test_all_policy_enforces_disk_budget_and_counts_drops(tmp_path):
    runner = _make_runner(tmp_path)
    runner.frame_policy = 'all'
    runner.max_saved_frames = 3
    image = np.zeros((788, 431, 3), np.uint8)
    for sequence in range(1, 6):
        runner._save_policy_frame(image, sequence)
    assert runner._frames_saved == 3
    assert runner._frames_dropped == 2
    assert runner._frame_budget_logged is True
    saved = sorted((runner.frames_dir).glob('frame-*.png'))
    assert len(saved) == 3  # disk cap also bounds retained files
    rows = _rows(runner)
    budget = [row for row in rows if row['kind'] == 'FRAME_BUDGET_REACHED']
    assert len(budget) == 1
    assert budget[0]['max_saved_frames'] == 3
    runner._write_session_summary()
    summary = json.loads((runner.output / 'session.json').read_text(encoding='utf-8'))
    assert summary['frame_policy'] == 'all'
    assert summary['frames_saved'] == 3
    assert summary['frames_dropped'] == 2
    assert summary['frame_budget_reached'] is True


def test_off_policy_writes_no_frames_even_for_click_evidence(tmp_path):
    runner = _make_runner(tmp_path)
    runner.frame_policy = 'off'
    packet = {'sequence': 3, 'image': np.zeros((788, 431, 3), np.uint8)}
    runner._save_evidence(packet)
    runner._save_policy_frame(packet['image'], 4)
    assert runner._frames_saved == 0
    assert runner._frames_dropped == 0
    assert list(runner.frames_dir.glob('*.png')) == []
    assert 'frame_path' not in packet


def test_periodic_evidence_still_saved_and_counted(tmp_path):
    runner = _make_runner(tmp_path)
    packet = {'sequence': 5, 'image': np.zeros((788, 431, 3), np.uint8)}
    runner._save_evidence(packet)
    assert packet['frame_path'].endswith('frame-000005.png')
    assert runner._frames_saved == 1
    assert (runner.frames_dir / 'frame-000005.png').exists()


def test_record_frame_stats_counts_world_decision_and_click_plans(tmp_path):
    runner = _make_runner(tmp_path)
    frames = [
        {'world_session': {'status': 'WAITING_IDENTITY'},
         'world_model': {'status': 'UNBOUND'}, 'plan_source': 'UI_FALLBACK',
         'plan': {'kind': 'CLICK', 'step': 'SELECT_CARD'}},
        {'world_session': {'status': 'PREPARED'},
         'world_model': {'status': 'WORLD_ACTION'}, 'plan_source': 'WORLD_ACTION_UI',
         'plan': {'kind': 'CLICK', 'step': 'SELECT_TARGET'}},
        {'world_session': {'status': 'PREPARED'}, 'plan_source': 'UI_PILOT',
         'plan': {'kind': 'WAIT'}},
        {'plan_source': 'NONE', 'plan': {'kind': 'WAIT'}},
    ]
    for frame in frames:
        runner._record_frame_stats(frame)
    runner._write_session_summary()
    summary = json.loads((runner.output / 'session.json').read_text(encoding='utf-8'))
    assert summary['world_status_counts'] == {'NONE': 1, 'PREPARED': 2,
                                              'WAITING_IDENTITY': 1}
    assert summary['decision_status_counts'] == {'UNBOUND': 1, 'WORLD_ACTION': 1}
    assert summary['decision_count'] == 2
    assert summary['plan_source_counts'] == {'NONE': 1, 'UI_FALLBACK': 1,
                                             'UI_PILOT': 1, 'WORLD_ACTION_UI': 1}
    assert summary['click_plan_counts'] == {'TOTAL': 2, 'UI_FALLBACK': 1,
                                            'WORLD_ACTION_UI': 1, 'UI_PILOT': 0}


def test_error_reason_codes_are_summarized(tmp_path):
    runner = _make_runner(tmp_path)
    runner._record_error('LOOP', 'KeyError: P2', fatal=False, sequence=1,
                         reason_code='LOOP:KeyError')
    runner._record_error('LOOP', 'KeyError: P2', fatal=False, sequence=2,
                         reason_code='LOOP:KeyError')
    runner._record_error('CAPTURE', '目标窗口已最小化', fatal=True, sequence=3,
                         reason_code='CAPTURE')
    runner._write_session_summary()
    summary = json.loads((runner.output / 'session.json').read_text(encoding='utf-8'))
    assert summary['error_reason_counts'] == {'CAPTURE': 1, 'LOOP:KeyError': 2}
    assert summary['error_count'] == 3
