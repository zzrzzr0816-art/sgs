"""实机闭环验收指标测试。"""
import json

from sgs_core.state.live_acceptance import (evaluate, evaluate_session,
                                            evaluate_window)


def _latest(**updates):
    latest = {
        'binding_audit': {
            'frames': 100, 'bound_frames': 95, 'bound_ratio': 0.95,
            'first_bound_frame': 0,
            'turns_total': 3, 'turns_complete': 2,
            'target_hints': 12, 'reconcile_pending': 0,
            'skipped_phases': [],
            'turns': {
                '1': {'phases': ['PLAY', 'DISCARD', 'FINISH'],
                      'engine_phases': ['PREPARE', 'JUDGE', 'DRAW'],
                      'complete': True},
                '2': {'phases': ['PLAY', 'DISCARD', 'FINISH'],
                      'engine_phases': ['PREPARE', 'JUDGE', 'DRAW'],
                      'complete': True},
                '3': {'phases': ['PLAY'], 'engine_phases': [], 'complete': False},
            },
        },
        'world_session': {
            'status': 'READY',
            'observations': {'facts': 20, 'confirmed': 18,
                             'fuzzy_cards': 4, 'unknown_hand_cards': 4,
                             'reconcile_pending': 0},
        },
    }
    latest['binding_audit'].update(updates)
    return latest


def test_healthy_session_passes():
    report = evaluate(_latest())
    assert report['passed'] is True
    assert report['metrics']['phase_coverage'] >= 0.99
    assert report['gates']['shadow_off'] is True


def test_low_binding_ratio_fails():
    report = evaluate(_latest(bound_ratio=0.5, bound_frames=50))
    assert report['passed'] is False
    assert report['gates']['bound_ratio'] is False


def test_skipped_phases_fail_gate():
    latest = _latest()
    # 第3回合有引擎阶段（effective）但未完整；第4回合是当前进行中回合。
    latest['binding_audit']['turns']['3']['engine_phases'] = ['PREPARE']
    latest['binding_audit']['turns']['4'] = {
        'phases': ['PLAY'], 'engine_phases': [], 'complete': False}
    latest['binding_audit']['skipped_phases'] = [
        {'turn': '3', 'from': 'PREPARE', 'to': 'PLAY',
         'missing': ['JUDGE', 'DRAW']}]
    report = evaluate(latest)
    assert report['gates']['skipped_phases'] is False
    assert report['metrics']['skipped_phases'] == 1


def test_shadow_process_fails_gate():
    latest = _latest()
    latest['binding_audit']['shadow_seen'] = True
    report = evaluate(latest)
    assert report['gates']['shadow_off'] is False


def test_engine_phases_count_toward_phase_coverage():
    latest = _latest()
    for index, row in latest['binding_audit']['turns'].items():
        row['phases'] = ['PLAY', 'DISCARD', 'FINISH']
        row['engine_phases'] = ['PREPARE', 'JUDGE', 'DRAW']
        row['complete'] = True
    latest['binding_audit']['turns_total'] = 3
    latest['binding_audit']['turns_complete'] = 3
    report = evaluate(latest)
    assert report['metrics']['phase_coverage'] == 1.0


def test_evaluate_session_reads_latest_json(tmp_path):
    (tmp_path / 'latest.json').write_text(
        json.dumps(_latest()), encoding='utf-8')
    report = evaluate_session(tmp_path)
    assert report['passed'] is True

def test_windowed_metrics_use_recent_ready_frames():
    rows = []
    for index in range(10):
        rows.append({
            'world_session': {'status': 'READY' if index >= 2 else 'WAITING_TURN_ORDER',
                              'observations': {'reconcile_pending': 0}},
            'binding_audit': {'frames': index + 1,
                              'bound_frames': max(0, index - 1)},
        })
    rows[-1]['binding_audit']['first_bound_frame'] = 0
    rows[-1]['binding_audit'].update(_latest()['binding_audit'])
    rows[-1]['binding_audit']['frames'] = 10
    rows[-1]['binding_audit']['bound_frames'] = 8
    report = evaluate_window(rows, window=10)
    assert report['metrics']['window_ready_ratio'] == 0.8
    assert report['gates']['window_ready'] is True

def test_window_desync_ratio_gate():
    rows = []
    for index in range(10):
        status = 'DESYNC' if index in (3, 4, 5) else 'READY'
        rows.append({
            'world_session': {'status': status,
                              'observations': {'reconcile_pending': 0}},
            'binding_audit': {'frames': index + 1, 'bound_frames': index + 1},
        })
    rows[-1]['binding_audit'].update(_latest()['binding_audit'])
    rows[-1]['binding_audit']['first_bound_frame'] = 0
    rows[-1]['binding_audit']['frames'] = 10
    rows[-1]['binding_audit']['bound_frames'] = 10
    report = evaluate_window(rows, window=10)
    assert report['metrics']['window_desync_frames'] == 3
    assert report['gates']['desync_ratio'] is False

def _window_rows(statuses, **binding):
    rows = []
    for index, status in enumerate(statuses):
        rows.append({
            'world_session': {'status': status,
                              'observations': {'reconcile_pending': 0,
                                               'use_facts': 2,
                                               'skill_facts': 0,
                                               'targeted_facts': 1}},
            'binding_audit': {'frames': index + 1, 'bound_frames': index + 1},
        })
    rows[-1]['binding_audit'].update(_latest()['binding_audit'])
    rows[-1]['binding_audit']['first_bound_frame'] = 0
    rows[-1]['binding_audit']['frames'] = len(statuses)
    rows[-1]['binding_audit']['bound_frames'] = len(statuses)
    return rows


def test_target_ratio_and_desync_recovery_gates():
    report = evaluate_window(_window_rows(['READY', 'DESYNC', 'READY']),
                             window=10, thresholds={'min_target_facts': 1})
    assert report['metrics']['target_ratio'] == 0.5
    assert report['gates']['target_ratio'] is True
    assert report['metrics']['desync_recovered'] is True
    assert report['gates']['desync_recovered'] is True


def test_desync_without_recovery_fails():
    report = evaluate_window(_window_rows(['READY', 'DESYNC']), window=10)
    assert report['metrics']['desync_recovered'] is False
    assert report['gates']['desync_recovered'] is False
