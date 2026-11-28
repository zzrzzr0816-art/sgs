"""新增规则原语的验收测试。

覆盖：CAP/MIN 表达式、GAIN_ALL_HAND、伤害视为失去体力、目标侧距离修正。
这些原语是试点武将（神曹操 / 张春华 / SP貂蝉）的前置能力。
"""
from pathlib import Path

import pytest

from 世界模型 import GameWorld
from 世界模型.runtime_compiler import digest

ROOT = Path(__file__).resolve().parents[1]


def _world():
    world = GameWorld(['标/主/曹操'] * 4, seed=5, strict=True, card_rules=True)
    world.command('start_match')
    return world


def _install(world, owner, skill_id, program):
    world.standard_runtime.installed[(owner, skill_id)] = {
        'program': program, 'name': skill_id, 'skill_class': 'LOCKED',
        'program_sha256': digest(program), 'activation_type': 'PASSIVE_MODIFIER',
        'timing': [], 'event_branches': []}
    world.players[owner].character.acquired_skills.append(skill_id)


def _ctx(world, owner='P1'):
    return {'world': world, 'owner': owner, 'skill_id': 'test.probe',
            'event': None, 'args': {}}


def test_cap_and_min_expressions():
    world = _world()
    runtime = world.standard_runtime
    cap = {'op': 'CAP', 'args': [{'op': 'ADD', 'args': [1, 2]}, 3]}
    assert runtime.eval(cap, _ctx(world)) == 3
    assert runtime.eval({'op': 'CAP', 'args': [{'op': 'ADD', 'args': [1, 2]}, 1]}, _ctx(world)) == 1
    assert runtime.eval({'op': 'MIN', 'args': [5, 2]}, _ctx(world)) == 2


def test_gain_all_hand_moves_every_card():
    world = _world()
    p1_before = len(world.cards_in('P1', '手牌'))
    p2_before = len(world.cards_in('P2', '手牌'))
    assert p2_before > 0
    world.standard_runtime.effects(world, [{'op': 'GAIN_ALL_HAND', 'target': 'P2'}],
                                   _ctx(world), 'test.gain_all')
    assert world.cards_in('P2', '手牌') == []
    assert len(world.cards_in('P1', '手牌')) == p1_before + p2_before


def test_damage_can_be_converted_to_hp_loss():
    world = _world()
    _install(world, 'P1', 'test.jueqing',
             {'queries': [{'property': 'damage_resolution', 'operation': 'SET', 'value': 'LOSE_HP'}]})
    hp_before = world.players['P2'].hp
    event = world.damage('P1', 'P2', amount=2)
    assert event.payload['converted_to_lose_hp'] is True
    assert event.payload['final_amount'] == 0
    assert world.players['P2'].hp == hp_before - 2
    after = [x for x in world.events if x.event_type == 'AFTER_DAMAGE' and x.event_id == event.event_id]
    assert after == [], '视为失去体力后不得再触发伤害后时机'


def test_normal_damage_unchanged_without_rule():
    world = _world()
    hp_before = world.players['P2'].hp
    event = world.damage('P1', 'P2', amount=1)
    assert event.payload.get('converted_to_lose_hp') is None
    assert event.payload['final_amount'] == 1
    assert world.players['P2'].hp == hp_before - 1


def test_incoming_distance_only_affects_others():
    world = _world()
    base_other = world.distance('P1', 'P2')
    _install(world, 'P1', 'test.feiyin',
             {'distance_rules': [{'incoming': True, 'value': 1}]})
    assert world.distance('P2', 'P1') == base_other + 1
    assert world.distance('P3', 'P1') >= world.distance('P3', 'P2')
    assert world.distance('P1', 'P2') == base_other, '飞影不改变自己计算他人的距离'


def test_deferred_giveback_settles_exact_count():
    from 世界模型.obligation_mechanisms import pending
    from 世界模型.standard_runtime import SkillChoiceRequired

    world = _world()
    sid = 'test.lihun'
    ctx = _ctx(world)
    ctx['event'] = world.events[-1]
    world.standard_runtime.effects(
        world, [{'op': 'DEFER_CARD_GIVEBACK', 'target': 'P2',
                 'count': {'op': 'HP', 'args': ['P2']}}], ctx, sid)
    obligation = pending(world, 'P1', sid)
    assert obligation['target'] == 'P2'
    assert obligation['count'] == world.players['P2'].hp

    with pytest.raises(SkillChoiceRequired):
        world.standard_runtime.effects(world, [{'op': 'SETTLE_CARD_GIVEBACK'}], ctx, sid)

    hand = list(world.cards_in('P1', '手牌'))
    count = min(obligation['count'], len(hand))
    world._skill_choices = {'P1:' + sid: [{'cards': hand[:count]}]}
    p2_before = len(world.cards_in('P2', '手牌'))
    world.standard_runtime.effects(world, [{'op': 'SETTLE_CARD_GIVEBACK'}], ctx, sid)
    assert pending(world, 'P1', sid) is None
    assert len(world.cards_in('P2', '手牌')) == p2_before + count


def test_select_cards_choice_enumerates_fixed_size_subsets():
    from 世界模型.agent_api import choice_answers

    world = _world()
    candidates = list(world.cards_in('P1', '手牌'))[:3]

    class _Error:
        decision_world = world
        owner = 'P1'
        event = None
        skill = 'test.obligation'
        request = {'type': 'select_cards', 'candidates': candidates, 'min': 2, 'max': 2}

    answers = list(choice_answers(_Error()))
    assert len(answers) == 3
    assert all(len(item['answer']['cards']) == 2 for item in answers)

