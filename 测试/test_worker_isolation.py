"""Worker-level isolation: one broken frame must never kill the capture loop."""
from pathlib import Path

import pytest

from 屏幕桥接.worker import ScreenWorker


class _Snapshot:
    def __init__(self, gaps=()):
        self.critical_gaps = tuple(gaps)


def _worker(tmp_path, **kwargs):
    return ScreenWorker(tmp_path, input_driven=True, **kwargs)


def test_observed_players_fills_all_four_seats_when_board_misses_one():
    frame = {'board': {'TOP': {'hp': 3, 'relationship': 'ALLY'},
                       'SELF': {'hp': 3, 'max_hp': 4, 'relationship': 'SELF'}},
             'own_max_hp': 4}
    observed = ScreenWorker._observed_players(frame)
    assert set(observed) == {'P1', 'P2', 'P3', 'P4'}
    # Missing seats stay unknown instead of raising KeyError 'P2'/'P4'.
    assert observed['P2']['hp'] is None
    assert observed['P4']['hp'] is None
    assert observed['P3']['hp'] == 3 and observed['P3']['max_hp'] == 4
    assert observed['P1']['team'] == 0
    assert observed['P3']['team'] == 0


def test_world_session_decision_error_is_contained(tmp_path, monkeypatch):
    worker = _worker(tmp_path)

    def boom(**kwargs):
        raise KeyError('P2')

    monkeypatch.setattr(worker.world_session, 'decide', boom)
    result = worker._world_session_decide({'hand_complete': True})
    assert result['status'] == 'DECISION_ERROR'
    assert 'KeyError' in result['reason']


def test_ui_fallback_requires_explicit_opt_in_and_clean_frames(tmp_path):
    worker = _worker(tmp_path)
    assert worker._ui_fallback_allowed({'status': 'UNBOUND'}, _Snapshot()) is False

    worker.ui_fallback = True
    assert worker._ui_fallback_allowed({'status': 'UNBOUND'}, _Snapshot()) is True
    assert worker._ui_fallback_allowed({'status': 'WAITING_TURN'}, _Snapshot()) is True
    # 世界动作无法映射到界面时，允许回退 UI 贪心计划（有画面证据）；
    # 真正的失步/模板不支持仍然禁止回退。
    assert worker._ui_fallback_allowed({'status': 'WORLD_ACTION'}, _Snapshot()) is True
    # Conflicts block the fallback; identity gaps do not (basic card clicks still
    # come from confirmed screen facts, while movement gaps are checked later).
    assert worker._ui_fallback_allowed({'status': 'DESYNC'}, _Snapshot()) is False
    assert worker._ui_fallback_allowed({'status': 'UNBOUND'}, _Snapshot(), 'DESYNC') is False
    assert worker._ui_fallback_allowed(
        {'status': 'UNBOUND'}, _Snapshot(('P2.general',))) is True


def test_world_action_mapping_returns_none_without_an_interface(tmp_path, monkeypatch):
    worker = _worker(tmp_path)
    assert worker._plan_from_world_action({}, {'status': 'WORLD_ACTION'}) is None

    monkeypatch.setattr(worker.pilot, 'plan_world_action',
                        lambda frame, result: {'kind': 'CLICK', 'point': [1, 2]},
                        raising=False)
    plan = worker._plan_from_world_action({}, {'status': 'WORLD_ACTION'})
    assert plan['kind'] == 'CLICK'
    assert plan['source'] == 'WORLD_ACTION_UI'


def test_live_worker_keeps_analyzing_real_frame(tmp_path):
    fixture = (Path(__file__).resolve().parents[1]
               / '对局记录/实机识屏_20261126_142129/frames/frame-006660.png')
    if not fixture.exists():
        pytest.skip('fixture frame pruned with old session records (keep-latest-5 policy)')
    worker = _worker(tmp_path)
    result = worker.analyze(fixture)
    assert result['ok'] is True
    assert result['plan']['kind'] == 'WAIT'
    assert worker.last_frame['plan_source'] == 'NONE' or worker.last_frame['plan_source'] == 'UI_PILOT'
