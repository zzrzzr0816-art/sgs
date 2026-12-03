"""操作窗口：决策前提不是“我的出牌/弃牌阶段”，而是“当前有没有我能操作的窗口”。

对应实机需求：技能/响应可能出现在别人回合内；建模层给出该时机谁有合法动作，
识别层只需提供窗口存在的证据（提示文字/按钮/横幅）。
"""
from types import SimpleNamespace

from sgs_core.state.world_session import WorldSession


def _session(turn='P1', phase='PLAY', window='RESPONSE_WINDOW'):
    session = WorldSession('op-window-test', ruleset_version='test', own_seat='P3')
    session.seat_map = {'SELF': 'P3', 'LEFT': 'P2', 'TOP': 'P1', 'RIGHT': 'P4'}
    session.snapshot = SimpleNamespace(context={
        'turn': {'status': 'CONFIRMED', 'value': turn},
        'phase': {'status': 'CONFIRMED', 'value': phase},
        'window': {'status': 'CONFIRMED', 'value': window},
    })
    return session


def _world(*, actor_actions=(), response_for=None, dying_for=None,
           decision_owner=None, turn='P1', phase='PLAY'):
    def observe(pid):
        return {
            'response_windows': ([{'responder': response_for,
                                   'requested_response': ['杀']}]
                                 if response_for else []),
            'dying': ({'responders': [dying_for]} if dying_for else None),
            'decision_window': ({'owner': decision_owner}
                                if decision_owner else None),
        }

    def legal_actions(pid):
        return list(actor_actions)

    return SimpleNamespace(observe=observe, legal_actions=legal_actions,
                           turn=SimpleNamespace(actor=turn),
                           phase=SimpleNamespace(phase=phase))


def test_own_play_phase_is_an_operation_window():
    session = _session(turn='P3', phase='PLAY', window='PHASE_ACTIVE_WINDOW')
    session.world = _world(turn='P3', phase='PLAY')
    session.world.legal_actions = lambda pid: [{'type': 'USE_CARD'},
                                               {'type': 'END_PLAY_PHASE'}]
    window = session._operation_window()
    assert window['active'] is True
    assert window['kind'] == 'PLAY_PHASE'
    assert window['actor_turn'] is True
    assert window['label_zh']


def test_out_of_turn_response_window_is_first_class():
    """别人回合内的“请出杀/闪”也是我的操作窗口，不再要求 turn==self。"""
    session = _session(turn='P1', phase='PLAY', window='RESPONSE_WINDOW')
    session.world = _world(response_for='P3',
                           actor_actions=[{'type': 'RESPOND',
                                           'parameters': {'uid': 'c1'}}])
    window = session._operation_window()
    assert window['active'] is True
    assert window['kind'] == 'RESPONSE'
    assert window['actor_turn'] is False
    assert window['needs_hand'] is True


def test_dying_window_for_me():
    session = _session(turn='P1', phase='PLAY', window='DYING_RESPONSE')
    session.world = _world(dying_for='P3',
                           actor_actions=[{'type': 'RESPOND'}])
    window = session._operation_window()
    assert window['active'] is True
    assert window['kind'] == 'DYING'


def test_trigger_window_during_other_turn():
    session = _session(turn='P1', phase='PLAY', window='RESPONSE_WINDOW')
    session.world = _world(decision_owner='P3',
                           actor_actions=[{'type': 'USE_SKILL',
                                           'parameters': {'skill': '反馈'}},
                                          {'type': 'PASS'}])
    window = session._operation_window()
    assert window['active'] is True
    assert window['kind'] == 'TRIGGER'
    assert '反馈' in window['skill_opportunities']


def test_no_window_when_other_players_turn_and_no_pending_decision():
    session = _session(turn='P1', phase='PLAY', window=None)
    session.snapshot.context['window'] = {'status': 'CONFIRMED',
                                          'value': 'PHASE_ACTIVE_WINDOW'}
    session.world = _world(actor_actions=[{'type': 'USE_CARD'}])
    window = session._operation_window()
    assert window['active'] is False
    assert window['kind'] is None


def test_windows_have_chinese_labels_for_operator():
    session = _session(turn='P1', phase='PLAY', window='RESPONSE_WINDOW')
    session.world = _world(response_for='P3', actor_actions=[{'type': 'RESPOND'}])
    window = session._operation_window()
    assert any('\u4e00' <= ch <= '\u9fff' for ch in window['label_zh'])
