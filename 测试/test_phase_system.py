"""阶段系统：角色模型声明阶段，GameWorld 调度并记录真实状态。

覆盖三种“没有执行”的区分：角色本身没有该阶段（NOT_PRESENT）、
技能跳过（SKIPPED + skill）、延时锦囊跳过（SKIPPED + card）。
"""
from pathlib import Path

import pytest

from 世界模型 import GameWorld
from 世界模型.core import RuleError
from 世界模型.phase_system import CANONICAL_PHASES, resolve
from 世界模型.simulation_copy import simulation_world

DEFAULT = '标/主/曹操'
PANGDEGONG = '万象/巽/庞德公'


def _world(lineup, seed=5):
    world = GameWorld(list(lineup), seed=seed, strict=True, card_rules=True)
    world.command('start_match')
    return world


def _give(world, name, player='P1'):
    for uid in list(world.zones[('DRAW_PILE', None, None)]):
        if world.cards[uid].printed_name == name:
            world.move_cards([uid], 'HAND', player, reason='test_give')
            return uid
    raise AssertionError('牌堆中没有 ' + name)


def _put_on_top(world, uid):
    world.move_cards([uid], 'DRAW_PILE', reason='test_top')
    pile = world.zones[('DRAW_PILE', None, None)]
    pile.remove(uid)
    pile.insert(0, uid)


def _drain_responses(world):
    for _ in range(20):
        window = next((item for item in world.response_windows if item.result is None), None)
        if window is None:
            return
        world.respond(window.window_id, None)
    raise AssertionError('响应窗口未能在测试中关闭')


def test_default_character_declares_all_six_phases():
    world = _world([DEFAULT] * 4)
    world.command('start_turn', player='P1')
    assert world.turn_state['phases'] == list(CANONICAL_PHASES)
    assert all(world.phase_status(p) == 'PENDING' for p in CANONICAL_PHASES)
    assert world.next_phase() == 'PREPARE'


def test_character_without_phase_records_not_present_and_rejects_start():
    world = _world([PANGDEGONG] * 4)
    world.command('start_turn', player='P1')
    assert world.turn_state['phases'] == ['DRAW', 'PLAY', 'DISCARD']
    assert {p: world.phase_status(p) for p in CANONICAL_PHASES} == {
        'PREPARE': 'NOT_PRESENT', 'JUDGE': 'NOT_PRESENT', 'DRAW': 'PENDING',
        'PLAY': 'PENDING', 'DISCARD': 'PENDING', 'FINISH': 'NOT_PRESENT'}
    assert world.phase_present('DRAW') and not world.phase_present('JUDGE')
    with pytest.raises(RuleError):
        world.command('start_phase', phase='PREPARE')
    assert not [e for e in world.events
                if e.event_type == 'PHASE_START' and e.payload.get('phase') == 'PREPARE']


def test_skill_skip_marks_phase_skipped_with_source():
    world = _world([DEFAULT] * 4)
    world.command('start_turn', player='P1')
    world.skip_phase('P1', 'PLAY', skill='test.skill')
    for phase in ('PREPARE', 'JUDGE', 'DRAW'):
        world.command('start_phase', phase=phase)
        world.command('end_phase')
    world.command('start_phase', phase='PLAY')
    record = world.turn_state['phase_records']['PLAY']
    assert record['status'] == 'SKIPPED'
    assert record['skill'] == 'test.skill'
    assert record['reason'] == 'SKILL'


def test_delayed_trick_skip_keeps_profile_and_records_card():
    for name, phase, allowed_suit in (('兵粮寸断', 'DRAW', 'club'),
                                      ('乐不思蜀', 'PLAY', 'heart')):
        world = _world([DEFAULT] * 4)
        world.command('start_turn', player='P1')
        world.command('start_phase', phase='PREPARE')
        world.command('end_phase')
        uid = _give(world, name)
        world.move_cards([uid], 'JUDGE', 'P1', reason='test_delayed')
        world.delayed_cards[uid] = {'name': name}
        top = next(c for c in world.zones[('DRAW_PILE', None, None)]
                   if world.cards[c].printed_suit != allowed_suit)
        _put_on_top(world, top)
        world.command('start_phase', phase='JUDGE')
        _drain_responses(world)
        assert world.turn_state['phases'] == list(CANONICAL_PHASES)
        world.command('end_phase')
        world.command('start_phase', phase=phase)
        record = world.turn_state['phase_records'][phase]
        assert record['status'] == 'SKIPPED'
        assert record['card'] == name
        assert record['reason'] == 'CARD_EFFECT'


def test_active_phase_resolves_and_face_down_turn_skips_everything():
    world = _world([DEFAULT] * 4)
    world.command('start_turn', player='P1')
    world.command('start_phase', phase='PREPARE')
    assert world.phase_status('PREPARE') == 'ACTIVE'
    world.command('end_phase')
    assert world.phase_status('PREPARE') == 'RESOLVED'

    other = _world([DEFAULT] * 4)
    other.players['P1'].face_up = False
    other.command('start_turn', player='P1')
    for phase in CANONICAL_PHASES:
        assert other.turn_state['phase_records'][phase]['status'] == 'SKIPPED'
        assert other.turn_state['phase_records'][phase]['reason'] == 'TURN_SKIPPED'


def test_phase_records_survive_clone_and_replay():
    world = _world([PANGDEGONG] * 4)
    world.command('start_turn', player='P1')
    world.command('start_phase', phase='DRAW')
    world.command('end_phase')
    clone = simulation_world(world)
    assert clone.turn_state['phase_records'] == world.turn_state['phase_records']
    clone._mark_phase('PLAY', 'SKIPPED', reason='TEST_BRANCH')
    assert world.phase_status('PLAY') == 'PENDING'
    assert world.digest() == world.replay().digest()


def test_phase_profile_rejects_bad_declarations():
    assert resolve(None)['phases'] == list(CANONICAL_PHASES)
    for phases in ([], ['PLAY', 'DRAW'], ['JUDGE'], ['PREPARE', 'PLAY', 'UNKNOWN'],
                   ['PLAY', 'PLAY']):
        with pytest.raises(Exception):
            resolve({'phases': phases})
    with pytest.raises(Exception):
        resolve({'phases': ['DRAW', 'PLAY'], 'schema_version': 'phase-profile/9'})


def test_phase_status_is_readable_from_skill_conditions():
    world = _world([PANGDEGONG] * 4)
    world.command('start_turn', player='P1')
    runtime = world.standard_runtime
    ctx = {'world': world, 'owner': 'P1', 'skill_id': 'probe', 'args': {}}
    assert runtime.eval({'op': 'PHASE_PRESENT', 'args': ['PLAY']}, ctx) is True
    assert runtime.eval({'op': 'PHASE_PRESENT', 'args': ['JUDGE']}, ctx) is False
    assert runtime.eval({'op': 'PHASE_STATUS', 'args': ['JUDGE']}, ctx) == 'NOT_PRESENT'
