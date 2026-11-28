"""万象·庞德公：评才四分支、阶段末重复执行、隐世目标限制与 A–E 验收。"""
from pathlib import Path

import pytest

from 武将SDK.validate import op_registries, validate_general
from 世界模型 import GameWorld
from 世界模型.core import RuleError

ROOT = Path(__file__).resolve().parents[1]
PANGDEGONG = '万象/巽/庞德公'
SKILL = 'myriad.庞德公.skill_1'


def _world(seed=5):
    world = GameWorld([PANGDEGONG] * 4, seed=seed, strict=True, card_rules=True)
    world.command('start_match')
    return world


def _to_play(world):
    world.command('start_turn', player='P1')
    world.command('start_phase', phase='DRAW')
    world.command('end_phase')
    world.command('start_phase', phase='PLAY')
    return world


def _give(world, name, player='P1'):
    for uid in list(world.zones[('DRAW_PILE', None, None)]):
        if world.cards[uid].printed_name == name:
            world.move_cards([uid], 'HAND', player, reason='test_give')
            return uid
    raise AssertionError('牌堆中没有 ' + name)


def _modes(world, mode):
    return [action for action in world.legal_actions('P1')
            if action['type'] == 'ACTIVATE_SKILL' and action['parameters']['skill'] == SKILL
            and action['parameters']['reward']['mode'] == mode]


def test_wolong_deals_one_fire_damage():
    world = _to_play(_world())
    actions = [a for a in _modes(world, '卧龙') if a['parameters']['target'] == ['P2']]
    world.step(actions[0])
    assert world.players['P2'].hp == world.players['P2'].max_hp - 1
    assert world.players['P1'].character.skill_state[SKILL]['used_modes'] == ['卧龙']


def test_fengchu_chains_up_to_three_targets():
    world = _to_play(_world())
    actions = [a for a in _modes(world, '凤雏')
               if a['parameters']['target'] == ['P2', 'P3', 'P4']]
    world.step(actions[0])
    assert all(world.players[p].chained for p in ('P2', 'P3', 'P4'))


def test_xuanjian_draws_and_recovers():
    world = _to_play(_world())
    world.command('lose_hp', target='P2', amount=1)
    hand = len(world.cards_in('P2', '手牌'))
    actions = [a for a in _modes(world, '玄剑') if a['parameters']['target'] == ['P2']]
    world.step(actions[0])
    assert len(world.cards_in('P2', '手牌')) == hand + 1
    assert world.players['P2'].hp == world.players['P2'].max_hp


def test_shuijing_moves_field_equipment():
    world = _to_play(_world())
    uid = _give(world, '青釭剑', 'P2')
    world.command('equip', player='P2', uid=uid)
    actions = [a for a in _modes(world, '水镜')
               if a['parameters']['reward']['equipment'] == uid
               and a['parameters']['reward']['destination'] == 'P3']
    world.step(actions[0])
    assert 'weapon' not in world.players['P2'].equipment_slots
    assert world.players['P3'].equipment_slots.get('weapon') == uid


def test_play_phase_end_executes_one_more_unused_mode():
    world = _to_play(_world())
    actions = [a for a in _modes(world, '卧龙') if a['parameters']['target'] == ['P2']]
    world.step(actions[0])
    world.command('end_phase',
                  skill_choices={'P1:' + SKILL: [{'activate': True, 'mode': '玄剑',
                                                 'targets': ['P2']}]})
    assert world.players['P1'].character.skill_state[SKILL]['used_modes'] == ['卧龙', '玄剑']
    assert world.phase_status('PLAY') == 'RESOLVED'


def test_used_mode_is_refused_even_when_quota_resets():
    world = _to_play(_world())
    world.players['P1'].character.skill_state[SKILL]['used_modes'] = ['卧龙']
    with pytest.raises(RuleError):
        world.command('activate_skill', player='P1', skill=SKILL, cards=[],
                      target=['P2'], reward={'mode': '卧龙'})


def test_yinshi_blocks_delayed_trick_targeting():
    world = _world()
    uid = _give(world, '乐不思蜀', 'P1')
    assert world.validate_target('P1', 'P2', uid) is False
    assert world.events[-1].payload['prohibited_by'] == '隐世'
    assert world.has_delayed_trick_immunity('P2') is True


def test_pangdegong_passes_all_validation_levels():
    result = validate_general(ROOT / '武将建模', PANGDEGONG, op_registries(), 'ABCDE')
    assert result['levels']['A']['status'] == 'COMPLETE'
    assert result['levels']['CD']['status'] == 'COMPLETE'
    assert result['levels']['E']['status'] == 'COMPLETE'
    assert all(skill['B']['status'] == 'COMPLETE' for skill in result['skills'])
    assert result['status'] == 'COMPLETE'
