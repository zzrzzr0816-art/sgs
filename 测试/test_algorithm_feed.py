"""算法输入.jsonl 契约 / 生成器 / 完整率闸门的单元测试。

用合成会话（observations.jsonl + 逐条日志.txt + session.json）验证：
schema 字段、坐次映射、日志解析与更正回填、未知规则、跨帧沿用、
存活推断、目标解析、闸门通过/失败与 official/match 两种分母。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from 屏幕桥接 import algorithm_feed as feed


# --------------------------------------------------------------------- 合成会话
def _observation(number, observed_at, stage, *, own_seat=None, board=None,
                 hand=None, hand_complete=False, own_hand_count_badge=None,
                 situation=None, turn_context=None, subrequest=None,
                 selected_targets=None, card_flow=None, flow_hand=None):
    return {
        'schema_version': 'screen-observation/1.0',
        'source': 'live-frame',
        'observed_at': observed_at,
        'number': number,
        'stage': stage,
        'own_seat': own_seat,
        'board': board or {},
        'hand': hand or [],
        'hand_complete': hand_complete,
        'own_hand_count_badge': own_hand_count_badge,
        'situation': situation or {'header': '等待回合信息', 'rows': [],
                                   'window': None, 'actor': None},
        'turn_context': turn_context,
        'subrequest': subrequest or {'kind': 'NONE', 'prompt_text': ''},
        'selected_targets': selected_targets,
        'card_flow': card_flow,
        'flow_hand': flow_hand,
    }


def _complete_board(hp1=4, hp2=3, hp3=2, hp4=1):
    return {
        'TOP': {'hp': hp1, 'max_hp': 4, 'hand_count': 1, 'alive': True,
                'general_name': '关羽', 'general_source': 'NAME_TEMPLATE_SLIDING',
                'equipment': [], 'judge_zone': []},
        'LEFT': {'hp': hp2, 'max_hp': 3, 'hand_count': 2, 'alive': True,
                 'general_name': '甄姬', 'general_source': 'NAME_TEMPLATE_SLIDING',
                 'equipment': [{'name': '藤甲', 'slot': 'armor'}], 'judge_zone': []},
        'RIGHT': {'hp': hp3, 'max_hp': 4, 'hand_count': 3, 'alive': True,
                  'general_name': '魏延', 'general_source': 'NAME_TEMPLATE_SLIDING',
                  'equipment': [], 'judge_zone': [{'name': '乐不思蜀'}]},
        'SELF': {'hp': hp4, 'max_hp': 4, 'hand_count': 2, 'alive': True,
                 'general_name': '郭嘉', 'general_source': 'NAME_TEMPLATE_SLIDING',
                 'equipment': [], 'judge_zone': []},
    }


def _situation_rows():
    """一次“甄姬对魏延使用杀”的原始行 + 更正行（目标回填用）。"""
    return [
        {'sequence': 1, 'text': '2号位·甄姬 使用【杀♣6】（目标待确认）',
         'kind': 'ATTACK', 'face': '杀♣6', 'seat': 'LEFT', 'target': None,
         'card': '杀', 'round': 1, 'phase': 'PLAY', 'revision': 1,
         'target_reason': 'NO_SIGNAL_YET'},
        {'sequence': 2, 'text': '2号位·甄姬 对 4号位·魏延 使用【杀♣6】',
         'kind': 'ATTACK', 'face': '杀♣6', 'seat': 'LEFT', 'target': 'RIGHT',
         'card': '杀', 'round': 1, 'phase': 'PLAY', 'revision': 2,
         'supersedes': 1, 'correction': True, 'target_source': 'HAND_LOSS',
         'target_frame': 3},
        {'sequence': 3, 'text': '4号位·魏延 受到1点伤害（来自 2号位·甄姬 的【杀♣6】）',
         'kind': 'DAMAGE', 'face': None, 'seat': 'RIGHT', 'target': None,
         'card': None, 'round': 1, 'phase': 'PLAY', 'revision': 1,
         'damage': {'amount': 1, 'actor': 'LEFT', 'target': 'RIGHT',
                    'source_face': '杀♣6'}},
    ]


def _turn_context():
    return {'round': 1, 'round_text': '第1轮', 'current_turn_player': 'P2',
            'turn_seat_role': 'LEFT', 'current_phase': 'PLAY',
            'current_window': None, 'evidence': None}


LOG_HEAD = [
    '14:50:25 [第1轮·出牌阶段] 游戏开始',
    '14:50:26 [第1轮·准备阶段] 3号位·郭嘉 的回合开始',
    '14:50:26 [第1轮·出牌阶段] 2号位·甄姬 使用【杀♣6】（目标待确认）',
    '14:50:27 [第1轮·出牌阶段] 更正：2号位·甄姬 对 4号位·魏延 使用【杀♣6】',
    '14:50:28 [第1轮·出牌阶段] 4号位·魏延 受到1点伤害（来自 2号位·甄姬 的【杀♣6】）',
    '14:50:29 [第1轮·出牌阶段] 4号位·魏延 阵亡（体力 1→0）',
]


def _write_session(root: Path, frames, log_lines=None, session=True,
                   log_name='逐条日志.txt'):
    root.mkdir(parents=True, exist_ok=True)
    if session:
        (root / 'session.json').write_text(json.dumps({
            'started_at': '2026-11-28T14:50:24+08:00',
            'window': 'test',
        }, ensure_ascii=False), encoding='utf-8')
    with (root / 'observations.jsonl').open('w', encoding='utf-8') as stream:
        for frame in frames:
            stream.write(json.dumps(frame, ensure_ascii=False) + '\n')
    if log_lines is not None:
        (root / log_name).write_text(
            '\n'.join(log_lines) + '\n', encoding='utf-8')
    return root


def _good_frames():
    """3 个对局帧：完整四席 + 自己手牌 + 目标 + 回合/阶段。"""
    own_turn = dict(_turn_context(), turn_seat_role='SELF', current_turn_player='P3')
    frames = [
        _observation(1, '2026-11-28T06:50:25+00:00', 'MATCH_RESULT'),
        _observation(2, '2026-11-28T06:50:26+00:00', 'PLAY', own_seat=3,
                     board=_complete_board(), hand=[{'name': '闪', 'suit': 'heart',
                                                     'rank': 2, 'selected': False}],
                     hand_complete=True, own_hand_count_badge=1,
                     situation={'header': '最近行动：2号位·甄姬',
                                'rows': _situation_rows(), 'window': None,
                                'actor': 'LEFT'},
                     turn_context=_turn_context()),
        _observation(3, '2026-11-28T06:50:28+00:00', 'PLAY', own_seat=3,
                     board=_complete_board(hp4=1), hand=[{'name': '闪', 'suit': 'heart',
                                                          'rank': 2, 'selected': False}],
                     hand_complete=True, own_hand_count_badge=1,
                     situation={'header': '最近行动：2号位·甄姬',
                                'rows': _situation_rows(), 'window': None,
                                'actor': 'LEFT'},
                     turn_context=own_turn),
        _observation(4, '2026-11-28T06:50:29+00:00', 'PLAY', own_seat=3,
                     board=_complete_board(hp4=1), hand=[{'name': '闪', 'suit': 'heart',
                                                          'rank': 2, 'selected': False}],
                     hand_complete=True, own_hand_count_badge=1,
                     situation={'header': '最近行动：2号位·甄姬',
                                'rows': _situation_rows(), 'window': None,
                                'actor': 'LEFT'},
                     turn_context=_turn_context()),
    ]
    return frames


# ------------------------------------------------------------------------ 单元
def test_parse_card_roundtrip():
    card = feed.parse_card('雷杀♣5')
    assert card == {'name': '雷杀', 'suit': 'club', 'rank': 5}
    assert feed.format_card(card) == '雷杀♣5'
    assert feed.parse_card('杀')['name'] == '杀'
    assert feed.parse_card('') is None


def test_seat_role_mapping():
    for own_seat in (1, 2, 3, 4):
        for role, offset in feed.ROLE_OFFSET.items():
            seat = feed.seat_for_role(own_seat, role)
            assert feed.role_for_seat(own_seat, seat) == role
    assert feed.seat_for_role(3, 'TOP') == 1
    assert feed.seat_for_role(3, 'LEFT') == 2
    assert feed.seat_for_role(3, 'RIGHT') == 4
    assert feed.seat_for_role(3, 'SELF') == 3


def test_parse_log_events_and_merge_corrections(tmp_path):
    day = __import__('datetime').datetime(2026, 11, 28)
    events = feed.parse_log_lines(LOG_HEAD, day)
    assert events[0].kind == 'MATCH_START'
    use = [event for event in events if event.kind == 'USE_CARD']
    assert len(use) == 2          # 原始 + 更正行
    assert use[0].target is None and use[0].target_pending
    feed.merge_corrections(events)
    assert use[0].resolved_target == 4 or use[1].resolved_target == 4
    death = [event for event in events if event.kind == 'DEATH']
    assert death and death[0].seat == 4
    damage = [event for event in events if event.kind == 'DAMAGE']
    assert damage and damage[0].seat == 4


def test_detect_session_clock(tmp_path):
    _write_session(tmp_path / 's', _good_frames())
    day, own_seat, first, last = feed.detect_session_clock(tmp_path / 's')
    assert own_seat == 3
    assert day.strftime('%Y-%m-%d') == '2026-11-28'
    assert first.startswith('2026-11-28T06:50:25')
    assert last.startswith('2026-11-28T06:50:29')


def test_build_feed_schema_and_fields(tmp_path):
    session = _write_session(tmp_path / 's', _good_frames(), LOG_HEAD)
    summary = feed.build_session_feed(session)
    assert summary['records'] == 4
    assert summary['relevantFrames'] == 3
    records = list(feed.load_feed(session / feed.DEFAULT_FEED_NAME))
    record = records[1]
    assert set(record) == {'schema', 'frame', 'number', 'observed_at', 'stage',
                           'round', 'phase', 'turn_seat', 'window', 'seats', 'own',
                           'targets', 'events', 'unknown'}
    assert record['schema'] == feed.SCHEMA_VERSION
    assert record['frame'] == 'frame-000002'
    assert record['round'] == 1 and record['phase'] == 'PLAY'
    assert record['turn_seat'] == 2                     # LEFT of own seat 3
    assert set(record['seats']) == {'1', '2', '3', '4'}
    assert record['seats']['1']['general'] == '关羽'
    assert record['seats']['2']['equipment'] == [{'name': '藤甲', 'slot': 'armor'}]
    assert record['seats']['4']['judge'] == [{'name': '乐不思蜀'}]
    assert record['own']['seat'] == 3
    assert record['own']['hand'][0]['name'] == '闪'
    assert record['own']['hand_complete'] is True
    assert record['targets'] == [4]                      # 更正行目标
    assert any(event['kind'] == 'ATTACK' for event in record['events'])
    assert all('field' in item and 'reason' in item for item in record['unknown'])


def test_unknown_rules_no_default_fill(tmp_path):
    blank = _observation(1, '2026-11-28T06:50:26+00:00', 'UNKNOWN')
    session = _write_session(tmp_path / 's', [blank], [
        '14:50:25 [第1轮·出牌阶段] 游戏开始'])
    feed.build_session_feed(session)
    record = list(feed.load_feed(session / feed.DEFAULT_FEED_NAME))[0]
    assert record['seats'] == {}                          # own_seat 未知 -> 不映射
    assert record['own']['hand_complete'] is False
    fields = {item['field'] for item in record['unknown']}
    assert 'own.seat' in fields
    assert 'own.hand_complete' in fields
    assert not any(value is not None for value in record['seats'].values())


def test_carry_forward_and_alive_inference(tmp_path):
    frames = [
        _observation(1, '2026-11-28T06:50:26+00:00', 'PLAY', own_seat=3,
                     board=_complete_board(hp4=1), hand_complete=False,
                     situation={'rows': [], 'window': None, 'actor': None},
                     turn_context=_turn_context()),
        # 第二帧 board 缺失 SELF.hp：沿用上一帧；日志出现 4 号位阵亡 -> alive=false
        _observation(2, '2026-11-28T06:50:30+00:00', 'PLAY', own_seat=3,
                     board={'TOP': {'hp': 4, 'max_hp': 4, 'hand_count': 1},
                            'LEFT': {'hp': 3, 'max_hp': 3, 'hand_count': 2},
                            'RIGHT': {'hp': 1, 'max_hp': 4, 'hand_count': 3},
                            'SELF': {'max_hp': 4}},
                     hand_complete=False,
                     situation={'rows': [], 'window': None, 'actor': None},
                     turn_context=_turn_context()),
    ]
    session = _write_session(tmp_path / 's', frames, LOG_HEAD)
    feed.build_session_feed(session)
    records = list(feed.load_feed(session / feed.DEFAULT_FEED_NAME))
    assert records[0]['seats']['3']['hp'] == 1
    assert records[1]['seats']['3']['hp'] == 1          # CARRIED
    assert records[1]['seats']['4']['alive'] is False    # DEATH_EVENT
    assert records[1]['seats']['2']['alive'] is True     # HP_INFERRED


def test_merged_feed_fallback(tmp_path):
    """没有逐条日志.txt 时应读取逐条日志_合并版.txt。"""
    session = _write_session(tmp_path / 's', _good_frames(), LOG_HEAD,
                             log_name='逐条日志_合并版.txt')
    summary = feed.build_session_feed(session)
    assert summary['logEvents'] > 0


# --------------------------------------------------------------------- 闸门
def _load_verifier():
    import importlib.util
    path = Path(__file__).resolve().parents[1] / '脚本' / 'verify_algorithm_feed.py'
    spec = importlib.util.spec_from_file_location('verify_algorithm_feed', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_gate_passes_on_complete_feed(tmp_path):
    session = _write_session(tmp_path / 's', _good_frames(), LOG_HEAD)
    feed.build_session_feed(session)
    verifier = _load_verifier()
    report = verifier.evaluate(session, basis='match')
    assert report['frames'] == 3
    failed = {name for name, item in report['metrics'].items()
              if item['pass'] is False}
    assert not failed, failed
    assert verifier.main([str(session)]) == 0


def test_gate_fails_below_threshold(tmp_path):
    frames = _good_frames()
    frames[1]['board']['SELF'].pop('general_name')
    frames[1]['board']['TOP'].pop('hp')
    log_without_own_general = [line.replace('3号位·郭嘉', '3号位')
                               for line in LOG_HEAD]
    session = _write_session(tmp_path / 's', frames, log_without_own_general)
    feed.build_session_feed(session)
    verifier = _load_verifier()
    report = verifier.evaluate(session, basis='match')
    assert report['passed'] is False
    assert report['metrics']['general_seat3']['pass'] is False
    assert report['metrics']['hp_seat1']['pass'] is False
    assert verifier.main([str(session)]) == 1


def test_official_basis_counts_more_frames(tmp_path):
    frames = _good_frames() + [
        _observation(5, '2026-11-28T06:49:00+00:00', 'UNKNOWN'),  # 对局前 UNKNOWN
    ]
    session = _write_session(tmp_path / 's', frames, LOG_HEAD)
    feed.build_session_feed(session)
    verifier = _load_verifier()
    match_report = verifier.evaluate(session, basis='match')
    official_report = verifier.evaluate(session, basis='official')
    assert official_report['frames'] == 4           # 含窗口外 UNKNOWN
    assert match_report['frames'] == 3
    assert official_report['metrics']['round']['rate'] < 1.0
