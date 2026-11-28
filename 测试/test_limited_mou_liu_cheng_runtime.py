"""限定/谋/谋刘赪 掠影、莺舞运行时验收。

覆盖：目标确认获得“椎”、结算结束后消费两个“椎”并可选视为用牌、
低于两个“椎”时不触发、以及真实对局回放一致。
"""
import pytest

from 世界模型 import GameWorld
from test_agent_api import give
from test_ji_sunshangxiang_runtime import settle

LC = '限定/谋/谋刘赪'
LINEUP = [LC, '极/武/极吕布', '极/武/极张飞', '极/智/极周瑜']
LVEYING = 'limited.谋刘赪.skill_1'
YINGWU = 'limited.谋刘赪.skill_2'


def game():
    world = GameWorld(LINEUP, seed=41)
    choices = {pid + ':' + sid: [False] * 10
               for pid, sid in world.standard_runtime.installed}
    world.command('start_match', skill_choices=choices)
    world.command('start_turn', player='P1')
    world.command('start_phase', phase='PLAY')
    for pid in world.players:
        world.command('move_cards', uids=world.cards_in(pid, '手牌'),
                      zone='DRAW_PILE', skill_choices=choices)
    return world


def slash(world, target='P2'):
    uid = give(world, '杀')
    world.step(next(a for a in world.legal_actions('P1')
                    if a['parameters'].get('uid') == uid
                    and a['parameters'].get('targets') == [target]))
    settle(world)


def slash_until_choice(world, target='P2'):
    """Use a slash and advance responses until 掠影/莺舞 offers its choice."""
    uid = give(world, '杀')
    world.step(next(a for a in world.legal_actions('P1')
                    if a['parameters'].get('uid') == uid
                    and a['parameters'].get('targets') == [target]))
    for _ in range(6):
        if any(a['type'] == 'CHOOSE' for a in world.legal_actions('P1')):
            return
        for pid in world.players:
            acts = [a for a in world.legal_actions(pid) if a['type'] != 'CHOOSE']
            if acts:
                world.step(acts[0])
                break
        else:
            return


def test_target_confirmed_grants_mark_and_second_slash_consumes_two():
    world = game()
    world.command('equip', player='P1', uid=give(world, '诸葛连弩'))
    slash(world)
    assert world.players['P1'].character.marks['椎'] == 1
    slash(world)
    assert world.players['P1'].character.marks['椎'] == 0
    assert world.digest() == world.replay().digest()


def test_optional_target_choice_offers_decline_and_legal_targets():
    world = game()
    world.command('equip', player='P1', uid=give(world, '诸葛连弩'))
    give(world, '桃', 'P3')
    slash(world)
    slash_until_choice(world)
    pending = world._agent_pending
    assert pending and pending['kind'] == 'optional_skill_target'
    answers = [a['parameters']['answer'] for a in world.legal_actions('P1')]
    assert answers[0] is None
    assert 'P3' in answers
    before = len(world.cards_in('P1', '手牌'))
    world.step(next(a for a in world.legal_actions('P1')
                    if a['parameters'].get('answer') is None))
    # 摸牌先于可选目标结算：放弃目标仍然保留已摸的牌。
    assert len(world.cards_in('P1', '手牌')) == before + 1
    assert world.players['P1'].character.marks['椎'] == 0
    assert world.digest() == world.replay().digest()


def test_virtual_removal_choice_discards_one_target_card():
    world = game()
    world.command('equip', player='P1', uid=give(world, '诸葛连弩'))
    give(world, '桃', 'P3')
    give(world, '桃', 'P3')
    slash(world)
    slash_until_choice(world)
    world.step(next(a for a in world.legal_actions('P1')
                    if a['parameters'].get('answer') == 'P3'))
    settle(world)
    assert len(world.cards_in('P3', '手牌')) == 1
    # 视为使用的【过河拆桥】本身是普通锦囊牌，莺舞据此再获得一个“椎”。
    assert world.players['P1'].character.marks['椎'] == 1
    assert world.digest() == world.replay().digest()


def test_fewer_than_two_marks_does_not_trigger_consumption():
    world = game()
    slash(world)
    assert world.players['P1'].character.marks['椎'] == 1
    assert world._agent_pending is None
    assert not any(a['type'] == 'CHOOSE' for a in world.legal_actions('P1'))


def test_yingwu_grants_mark_on_normal_trick_target_and_requires_lveying():
    world = game()
    give(world, '桃', 'P2')
    uid = give(world, '过河拆桥')
    world.step(next(a for a in world.legal_actions('P1')
                    if a['parameters'].get('uid') == uid
                    and a['parameters'].get('targets') == ['P2']))
    settle(world)
    assert world.players['P1'].character.marks['椎'] == 1
    world2 = game()
    world2.players['P1'].character.disabled_skills.append(LVEYING)
    give(world2, '桃', 'P2')
    uid = give(world2, '过河拆桥')
    world2.step(next(a for a in world2.legal_actions('P1')
                     if a['parameters'].get('uid') == uid
                     and a['parameters'].get('targets') == ['P2']))
    settle(world2)
    assert world2.players['P1'].character.marks.get('椎', 0) == 0
