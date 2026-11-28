# -*- coding: utf-8 -*-
"""task-37：AI建议时间新鲜度（替换影子帧号域）+ 建议牌必须在识别手牌。"""
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from 屏幕桥接.live_runner import LiveRunner, AI_FRESH_MAX_AGE
from 屏幕桥接.ui_policy import (build_suggestion_plan, suggestion_action_from_row,
                                 suggestion_missing_card)

ROOT = Path(__file__).resolve().parents[1]
RUN_201254 = ROOT / '对局记录' / '实机识屏_20261128_201254'
BASE_UTC = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
BASE_LOCAL_NAIVE = BASE_UTC.astimezone().replace(tzinfo=None)


def card(name='过河拆桥', suit='club', rank=4, center=(68, 729), **extra):
    row = {'name': name, 'suit': suit, 'rank': rank, 'status': 'RECOGNIZED',
           'center': list(center), 'left': center[0] - 10, 'top': center[1] - 65,
           'selected': False, 'visible_width': 86}
    row.update(extra)
    return row


def play_frame(**changes):
    frame = {
        'stage': 'PLAY', 'source_sha256': 'sha', 'observed_at': BASE_UTC.isoformat(),
        'number': 100, 'hand_complete': True, 'own_seat': 2, 'own_max_hp': 4,
        'controls': [{'id': 'panel_confirm', 'label_zh': '确定',
                      'center': [154, 522], 'enabled': True}],
        'hand': [card()],
        'board': {'TOP': {'hp': 3, 'relationship': 'ENEMY', 'target': [218, 180]},
                  'LEFT': {'hp': 4, 'relationship': 'ENEMY', 'target': [78, 375]},
                  'SELF': {'hp': 4, 'relationship': 'SELF', 'target': [361, 673]}},
        'seat_labels': {'TOP': {'seat': 4}, 'LEFT': {'seat': 1}, 'SELF': {'seat': None}},
    }
    frame.update(changes)
    return frame


def prompt_frame(**changes):
    return play_frame(
        stage='PROMPT_PANEL', prompt='请出1张闪',
        prompt_observation={'prompt_text': '请出1张闪',
                            'prompt_class': 'RESPONSE_CARD'},
        controls=[{'id': 'panel_confirm', 'label_zh': '确定',
                   'center': [154, 522], 'enabled': True},
                  {'id': 'panel_cancel', 'label_zh': '取消',
                   'center': [274, 522]}], **changes)


def engine_row(*, kind='card', command='PlayCard', name='过河拆桥',
               suit=2, number=4, targets=(4,), written_at=None, clock=None,
               evidence_frame=6000, as_card=None, skill=None):
    row = {'written_at': written_at if written_at is not None else BASE_LOCAL_NAIVE.isoformat(timespec='seconds'),
           'evidence_frame': evidence_frame,
           'command': command, 'kind': kind,
           'card': ({'id': 55, 'name': name, 'number': number, 'suit': suit}
                    if name else None),
           'skill': skill, 'as_card': as_card, 'targets': list(targets),
           'target_player_ids': [2], 'cost_cards': [], 'button': None,
           'value': None, 'reason': 'ltk_ai:makeReply'}
    if clock is not None:
        row['clock'] = clock
    return row


class _FakePilot:
    pending = None
    proposed_pending = None

    def input_sent(self):
        pass


class _FakeWorker:
    def __init__(self):
        self.pilot = _FakePilot()


def make_runner(tmp_path, suggestion_row):
    runner = LiveRunner.__new__(LiveRunner)
    runner.output = Path(tmp_path)
    runner.frames_dir = runner.output / 'frames'
    runner.frames_dir.mkdir(parents=True, exist_ok=True)
    runner.worker = _FakeWorker()
    runner.sequence = 1
    runner.ai_suggestions_path = runner.output / 'AI建议.jsonl'
    runner.ai_suggestions_path.write_text(
        json.dumps(suggestion_row, ensure_ascii=False) + '\n', encoding='utf-8')
    runner._ai_cache = {'mtime': None, 'size': None, 'row': None}
    runner._ai_consumed = set()
    runner._ai_ignored = set()
    runner._ai_adopted_count = 0
    runner._ai_ignored_count = 0
    runner._ai_seen = set()
    runner._ai_seen_count = 0
    runner._ai_ignore_reasons = {}
    return runner


def _log(runner):
    path = runner.output / 'inputs.jsonl'
    if not path.exists():
        return []
    return [json.loads(line) for line in path.open(encoding='utf-8')]


# ---- 1. row normalization (shadow engine schema) ----------------------

def test_engine_row_normalizes_suit_and_rank():
    frame = play_frame()
    action = suggestion_action_from_row(frame, engine_row())
    assert action == {'kind': 'USE_CARD',
                      'card': {'name': '过河拆桥', 'suit': 'club', 'rank': 4},
                      'targets': [4]}
    # 响应窗口里同一行 → RESPOND
    respond = suggestion_action_from_row(prompt_frame(), engine_row())
    assert respond == {'kind': 'RESPOND',
                       'card': {'name': '过河拆桥', 'suit': 'club', 'rank': 4}}
    # 取消建议：响应窗口内点取消，其余场景不点击
    cancel_prompt = suggestion_action_from_row(
        prompt_frame(), engine_row(kind='cancel', command='Cancel', name=None))
    assert cancel_prompt == {'kind': 'PROMPT_RESPONSE', 'decision': 'CANCEL'}
    cancel_play = suggestion_action_from_row(
        play_frame(), engine_row(kind='cancel', command='Cancel', name=None))
    assert cancel_play == {'kind': 'PASSIVE'}


def test_missing_card_detection_uses_name_suit_rank():
    frame = play_frame()
    action = suggestion_action_from_row(frame, engine_row(name='骅骝', suit=4, number=13))
    missing = suggestion_missing_card(frame, action)
    assert missing == {'name': '骅骝', 'suit': 'diamond', 'rank': 13}
    # suit 不匹配也算不在手牌（识别为 club4，建议 spade4）
    wrong_suit = suggestion_action_from_row(
        frame, engine_row(name='过河拆桥', suit=1, number=4))
    assert suggestion_missing_card(frame, wrong_suit) is not None
    assert suggestion_missing_card(
        frame, suggestion_action_from_row(frame, engine_row())) is None


# ---- 2. time freshness -------------------------------------------------

def test_fresh_suggestion_by_time_is_adopted(tmp_path):
    runner = make_runner(tmp_path, engine_row())
    plan = runner._ai_suggestion_plan({'frame': play_frame(), 'sequence': 100})
    assert plan is not None and plan['kind'] == 'CLICK'
    assert runner._ai_adopted_count == 1
    assert runner._ai_seen_count == 1


def test_stale_suggestion_by_time_is_ignored(tmp_path):
    row = engine_row(written_at=(BASE_LOCAL_NAIVE - timedelta(seconds=2))
                     .isoformat(timespec='seconds'))
    runner = make_runner(tmp_path, row)
    assert runner._ai_suggestion_plan({'frame': play_frame(), 'sequence': 100}) is None
    assert runner._ai_adopted_count == 0
    assert runner._ai_ignore_reasons == {'stale_by_time': 1}


def test_future_suggestion_by_time_is_ignored(tmp_path):
    row = engine_row(written_at=(BASE_LOCAL_NAIVE + timedelta(seconds=5))
                     .isoformat(timespec='seconds'))
    runner = make_runner(tmp_path, row)
    assert runner._ai_suggestion_plan({'frame': play_frame(), 'sequence': 100}) is None
    assert runner._ai_ignore_reasons == {'stale_by_time': 1}


def test_clock_only_fallback_uses_frame_date(tmp_path):
    local_clock = BASE_UTC.astimezone().strftime('%H:%M:%S')
    row = engine_row(written_at=None)
    row.pop('written_at')
    row['clock'] = local_clock
    runner = make_runner(tmp_path, row)
    plan = runner._ai_suggestion_plan({'frame': play_frame(), 'sequence': 100})
    assert plan is not None
    assert runner._ai_adopted_count == 1


def test_missing_time_is_ignored(tmp_path):
    row = engine_row()
    row.pop('written_at')
    runner = make_runner(tmp_path, row)
    assert runner._ai_suggestion_plan({'frame': play_frame(), 'sequence': 100}) is None
    assert runner._ai_ignore_reasons == {'time_missing': 1}


def test_legacy_evidence_frame_domain_no_longer_blocks(tmp_path):
    # 影子引擎帧号（999999）与 worker 帧号(100)完全不同域；时间新鲜时应采用。
    runner = make_runner(tmp_path, engine_row(evidence_frame=999999))
    plan = runner._ai_suggestion_plan({'frame': play_frame(), 'sequence': 100})
    assert plan is not None
    assert runner._ai_ignore_reasons == {}


# ---- 3. card-in-hand / stage / window / dedup -------------------------

def test_card_not_in_hand_is_ignored_with_details(tmp_path):
    runner = make_runner(tmp_path, engine_row(name='骅骝', suit=4, number=13))
    assert runner._ai_suggestion_plan({'frame': play_frame(), 'sequence': 100}) is None
    assert runner._ai_ignore_reasons == {'AI_SUGGESTION_CARD_NOT_IN_HAND': 1}
    ignored = [row for row in _log(runner) if row['kind'] == 'AI_SUGGESTION_IGNORED']
    assert ignored[-1]['missing_card']['name'] == '骅骝'
    assert ignored[-1]['recognized_hand']


def test_stage_and_window_mismatch(tmp_path):
    frame = play_frame()
    stage_row = engine_row()
    stage_row['stage'] = 'PROMPT_PANEL'
    runner = make_runner(tmp_path, stage_row)
    assert runner._ai_suggestion_plan({'frame': frame, 'sequence': 100}) is None
    assert runner._ai_ignore_reasons == {'stage_mismatch': 1}

    window_row = engine_row()
    window_row['window'] = 'DYING_RESPONSE'
    frame2 = play_frame(turn_context={'current_window': 'PHASE_ACTIVE_WINDOW'})
    runner2 = make_runner(tmp_path / 'w', window_row)
    assert runner2._ai_suggestion_plan({'frame': frame2, 'sequence': 100}) is None
    assert runner2._ai_ignore_reasons == {'window_mismatch': 1}


def test_ignored_reason_logged_once_per_suggestion(tmp_path):
    runner = make_runner(tmp_path, engine_row(name='骅骝', suit=4, number=13))
    for _ in range(3):
        runner._ai_suggestion_plan({'frame': play_frame(), 'sequence': 100})
    ignored = [row for row in _log(runner) if row['kind'] == 'AI_SUGGESTION_IGNORED']
    assert len(ignored) == 1
    assert runner._ai_ignored_count == 1


# ---- 4. offline replay of real recorded AI建议 ------------------------

def _parse_dt(value):
    if not value:
        return None
    dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    return dt if dt.tzinfo else dt.astimezone()


def _replay_rows():
    if not RUN_201254.exists():
        return None
    rows = [json.loads(line) for line in (RUN_201254 / 'AI建议.jsonl')
            .open(encoding='utf-8') if line.strip()]
    frames = []
    with (RUN_201254 / 'observations.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            if '"observed_at"' not in line:
                continue
            try:
                frame = json.loads(line)
            except json.JSONDecodeError:
                continue
            dt = _parse_dt(frame.get('observed_at'))
            if dt is None:
                continue
            frames.append((dt, frame))
    frames.sort(key=lambda item: item[0])
    return rows, frames


@pytest.mark.skipif(not RUN_201254.exists(), reason='缺少 201254 AI建议录制')
def test_recorded_ai_suggestions_replay_time_freshness(tmp_path):
    import bisect
    data = _replay_rows()
    if data is None:
        pytest.skip('缺少录制数据')
    rows, frames = data
    times = [dt for dt, _ in frames]
    seen = adopted = ignored = 0
    reasons = {}
    legacy_stale = 0
    stale_by_time = 0
    for index, row in enumerate(rows):
        written = _parse_dt(row.get('written_at'))
        position = bisect.bisect_right(times, written) - 1
        if position < 0:
            continue
        frame = dict(frames[position][1])
        frame['number'] = frame.get('number') or position
        frame['observed_at'] = frames[position][0].isoformat()
        runner = make_runner(tmp_path / f'r{index}', row)
        plan = runner._ai_suggestion_plan({'frame': frame, 'sequence': index})
        seen += runner._ai_seen_count
        adopted += runner._ai_adopted_count
        ignored += runner._ai_ignored_count
        for reason, count in runner._ai_ignore_reasons.items():
            reasons[reason] = reasons.get(reason, 0) + count
        if runner._ai_ignore_reasons.get('stale_by_time'):
            stale_by_time += 1
        # 旧逻辑（帧号域）会误判的条数
        evidence = row.get('evidence_frame')
        current = frame.get('number')
        if isinstance(evidence, int) and isinstance(current, int):
            if not 0 <= current - evidence <= 30:
                legacy_stale += 1
    assert seen == len(rows)
    assert stale_by_time == 0  # 所有建议按时间都是新鲜的
    assert legacy_stale >= 30  # 旧帧号域会把大量正确建议判 stale
    assert reasons.get('AI_SUGGESTION_CARD_NOT_IN_HAND', 0) >= 40
    assert adopted >= 40  # 取消类建议（无牌面要求）可被采用
    assert adopted + ignored == seen


@pytest.mark.skipif(not RUN_201254.exists(), reason='缺少 201254 AI建议录制')
def test_recorded_cancel_suggestion_normalizes_instead_of_unknown(tmp_path):
    data = _replay_rows()
    if data is None:
        pytest.skip('缺少录制数据')
    rows, frames = data
    cancel = next(row for row in rows if row.get('kind') == 'cancel')
    action = suggestion_action_from_row(frames[-1][1], cancel)
    assert action is not None, 'kind=cancel 必须归一化为 PROMPT_RESPONSE/PASSIVE 而不是 unsupported'
    assert action['kind'] in ('PROMPT_RESPONSE', 'PASSIVE')


# ---- 5. session stats --------------------------------------------------

def test_session_summary_ai_seen_and_reason_distribution(tmp_path):
    runner = make_runner(tmp_path, engine_row(name='骅骝', suit=4, number=13))
    runner._ai_suggestion_plan({'frame': play_frame(), 'sequence': 100})
    runner.worker = _FakeWorker()
    runner.window = type('W', (), {'label': 'x', 'hwnd': 1})()
    runner.started_at = '2026-11-28T20:00:00+08:00'
    runner.sequence = 1
    runner.clicks = 0
    runner.last_error = None
    runner.last_click = None
    runner.auto = False
    runner.ui_fallback = False
    runner.dry_run = False
    runner.frame_policy = 'periodic'
    runner.max_saved_frames = 3000
    runner._frames_saved = 0
    runner._frames_dropped = 0
    runner._frame_budget_logged = False
    runner._world_status_counts = {}
    runner._decision_status_counts = {}
    runner._plan_source_counts = {}
    runner._click_plan_counts = {'TOTAL': 0}
    runner._consecutive_errors = 0
    runner._error_count = 0
    runner._error_reason_counts = {}
    runner._refusals = {}
    runner._structured_action_count = 0
    runner._structured_refused_count = 0
    runner._structured_blocked = set()
    runner._write_session_summary()
    summary = json.loads((runner.output / 'session.json').read_text(encoding='utf-8'))
    assert summary['ai_suggestion_seen'] == 1
    assert summary['ai_suggestion_adopted'] == 0
    assert summary['ai_suggestion_ignored'] == 1
    assert summary['ai_suggestion_ignore_reasons'] == {
        'AI_SUGGESTION_CARD_NOT_IN_HAND': 1}
