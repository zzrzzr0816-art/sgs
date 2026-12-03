"""识别证据 → 引擎待处理窗口 → 决策 的端到端验证（真实 GameWorld）。

场景：画面确认“P1 公开使用万箭齐发”。把这张公开牌重放进镜像后，正式引擎会
生成响应窗口；此时即使不是自己的出牌/弃牌阶段，也应把“响应窗口”当成操作
窗口进入决策（无懈/闪/放弃）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_world_session as fixtures  # noqa: E402

from sgs_core.state.world_session import WorldSession  # noqa: E402


def _prepared_match():
    state, session, snapshot, _ = fixtures.match_snapshot()
    world = session.world
    assert world is not None
    # 模拟画面已确认轮转：现在是 P1 的出牌阶段（公开事件由别人发起）。
    world.turn_state['actor'] = 'P1'
    world.phase_state['phase'] = 'PLAY'
    return state, session, snapshot


def _use_screen_window(snapshot, session, *, value='RESPONSE_WINDOW',
                       prompt='万箭齐发：请出闪/无懈可击'):
    snapshot.context['window'] = {'status': 'CONFIRMED', 'value': value}
    session.window_evidence = {
        'kind': 'RESPONSE', 'label_zh': '响应窗口',
        'prompt': prompt, 'expected': ['闪', '无懈可击']}


def test_public_use_replay_creates_engine_response_window():
    state, session, snapshot = _prepared_match()
    report = session.replay_public_use('P1', '万箭齐发', [])
    assert report['ok'] is True, report
    assert report['response_windows'], '引擎应生成响应窗口'
    assert any(row.get('responder') == 'P3'
               for row in report['response_windows'])


def test_response_window_becomes_world_action_even_out_of_turn():
    state, session, snapshot = _prepared_match()
    report = session.replay_public_use('P1', '万箭齐发', [])
    assert report['ok'] is True
    _use_screen_window(snapshot, session)
    decision = session.decide(hand_complete=True)
    assert decision['status'] == 'WORLD_ACTION', decision
    assert decision['window']['kind'] == 'RESPONSE'
    assert decision['window_evidence']['expected'] == ['闪', '无懈可击']
    action = decision['canonical_action']
    assert action['type'] in ('PASS', 'RESPOND')


def test_engine_pending_window_without_screen_evidence_waits():
    state, session, snapshot = _prepared_match()
    report = session.replay_public_use('P1', '万箭齐发', [])
    assert report['ok'] is True
    # 画面还没确认响应窗口：即使引擎有待处理窗口也只能等，不能猜。
    snapshot.context['window'] = {'status': 'CONFIRMED',
                                  'value': 'PHASE_ACTIVE_WINDOW'}
    session.window_evidence = None
    decision = session.decide(hand_complete=True)
    assert decision['status'] == 'WAITING_WINDOW'
    assert '画面尚未确认' in decision['reason']


def test_replay_unknown_public_card_fails_without_touching_zones():
    state, session, snapshot = _prepared_match()
    before = {key: list(value) for key, value in session.world.zones.items()}
    report = session.replay_public_use('P1', '这张牌不存在', [])
    assert report['ok'] is False
    after = {key: list(value) for key, value in session.world.zones.items()}
    assert before == after


def test_probe_decision_uses_engine_window_without_touching_mirror():
    state, session, snapshot = _prepared_match()
    _use_screen_window(snapshot, session)
    before_commands = len(session.world.commands)
    before_zones = {key: list(value) for key, value in session.world.zones.items()}
    decision = session.decide_from_replayed_use('P1', '万箭齐发')
    assert decision['status'] == 'WORLD_ACTION', decision
    assert decision['window']['kind'] == 'RESPONSE'
    assert decision['probe'] is True
    assert len(session.world.commands) == before_commands
    after_zones = {key: list(value) for key, value in session.world.zones.items()}
    assert before_zones == after_zones


def test_probe_decision_unknown_card_waits_without_mutating_mirror():
    state, session, snapshot = _prepared_match()
    _use_screen_window(snapshot, session)
    before_zones = {key: list(value) for key, value in session.world.zones.items()}
    decision = session.decide_from_replayed_use('P1', '这张牌不存在')
    assert decision['status'] == 'WAITING_WINDOW'
    assert '重放' in decision['reason']
    after_zones = {key: list(value) for key, value in session.world.zones.items()}
    assert before_zones == after_zones
