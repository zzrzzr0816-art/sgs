"""'match' 帧保存策略：识别到对局开始才逐帧保存，结算/大厅自动停止。"""
from 屏幕桥接.live_runner import (MATCH_RECORD_STAGES, LiveRunner,
                                   _resolve_frame_capture)


def _runner(policy='match', saved=0, limit=10, recording=False):
    runner = object.__new__(LiveRunner)
    runner.frame_policy = policy
    runner.max_saved_frames = limit
    runner._frames_saved = saved
    runner._match_recording = recording
    return runner


def test_match_policy_resolution_needs_recording_flag():
    assert _resolve_frame_capture('match', 1) is None
    assert _resolve_frame_capture('match', 1, recording=False) is None
    assert _resolve_frame_capture('match', 2, recording=True) == 'manual'


def test_match_recording_starts_on_match_and_stops_on_room_or_result():
    runner = _runner()
    runner._update_match_recording('SELECT_GENERAL')
    assert runner._match_recording is True
    runner._update_match_recording('UNKNOWN')  # 对局中的未知帧不打断录制
    assert runner._match_recording is True
    runner._update_match_recording('PLAY')
    assert runner._match_recording is True
    runner._update_match_recording('MATCH_RESULT')
    assert runner._match_recording is False
    runner._update_match_recording('HUMAN_ROOM')
    assert runner._match_recording is False
    for stage in MATCH_RECORD_STAGES:
        runner._update_match_recording(stage)
        assert runner._match_recording is True


def test_switching_away_from_match_policy_stops_recording():
    runner = _runner(recording=True)
    runner.frame_policy = 'periodic'
    runner._update_match_recording('PLAY')
    assert runner._match_recording is False


def test_match_policy_shares_the_frame_budget():
    runner = _runner(saved=9, limit=10)
    assert runner._frame_write_allowed() is True
    runner._frames_saved = 10
    assert runner._frame_write_allowed() is False
    runner.frame_policy = 'periodic'
    assert runner._frame_write_allowed() is True
