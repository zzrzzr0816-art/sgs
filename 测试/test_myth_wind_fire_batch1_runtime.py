"""神话/风·火 第一批（魏延、曹仁、庞德、卧龙诸葛）运行时回归。

覆盖正常路径、边界（距离/无牌/已造成伤害）、选择分支（拒绝发动、指定弃牌）
以及跨时机行为（结束阶段触发、响应窗口转化、虚拟防具）。
"""
import pytest

from test_agent_api import game, give, null_passes
from 世界模型 import RuleError
from 世界模型.standard_runtime import SkillChoiceRequired

WEIYAN = ['神话/风/魏延', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
CAOREN = ['神话/风/曹仁', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
PANGDE = ['神话/火/庞德', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
WOLONG = ['神话/火/卧龙诸葛', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
# Response-window skills need the owner to be the responder, so the same
# character sits at seat 2 while the turn actor at seat 1 uses the card.
WOLONG_AT_P2 = ['标/虎/张飞', '神话/火/卧龙诸葛', '标/虎/赵云', '标/主/孙权']

KUANGGU = 'myth.魏延.skill_1'
JUSHOU = 'myth.曹仁.skill_1'
MENGJIN = 'myth.庞德.skill_1'
MASHU = 'myth.庞德.skill_2'
BAZHEN = 'myth.卧龙诸葛.skill_1'
HUAJI = 'myth.卧龙诸葛.skill_2'
KANPO = 'myth.卧龙诸葛.skill_3'


def top(w, suit):
    uid = next(u for u, c in w.cards.items()
               if c.printed_suit == suit and w.locate(u)[0] == 'DRAW_PILE')
    w.command('move_cards', uids=[uid], zone='DRAW_PILE', top=True)
    return uid


def to_finish(w):
    """Advance from PLAY to the moment just before the FINISH phase starts."""
    w.command('end_phase')
    w.command('start_phase', phase='DISCARD')
    w.command('end_phase')


def test_batch_characters_are_installed_with_derived_needs():
    for tid, expected in ((WEIYAN[0], {KUANGGU}), (CAOREN[0], {JUSHOU}),
                          (PANGDE[0], {MENGJIN, MASHU}),
                          (WOLONG[0], {BAZHEN, HUAJI, KANPO})):
        w = game([tid, '标/虎/张飞', '标/虎/赵云', '标/主/孙权'])
        installed = {sid for (owner, sid) in w.standard_runtime.installed if owner == 'P1'}
        assert installed == expected
        for skill in w.templates[tid]['skills']:
            assert skill['status'] == 'EXECUTABLE'
            assert isinstance(skill['card_needs']['requirements'], list)
            for requirement in skill['card_needs']['requirements']:
                if requirement['role'] == 'EQUIPMENT_SYNERGY':
                    assert requirement['mandatory'] is False


def test_kuanggu_triggers_only_within_distance_one_and_recovers():
    w = game(WEIYAN)
    w.command('lose_hp', target='P1', amount=1)
    before = len(w.cards_in('P1', '手牌'))
    w.command('damage', source='P1', target='P2', amount=1)
    assert w.players['P1'].hp == 4
    assert len(w.cards_in('P1', '手牌')) == before + 1


def test_kuanggu_ignores_target_beyond_distance_one():
    w = game(WEIYAN)
    w.command('lose_hp', target='P1', amount=1)
    before = len(w.cards_in('P1', '手牌'))
    w.command('damage', source='P1', target='P3', amount=1)
    assert w.players['P1'].hp == 3
    assert len(w.cards_in('P1', '手牌')) == before


def test_kuanggu_repeats_once_per_point_of_damage():
    w = game(WEIYAN)
    w.command('lose_hp', target='P1', amount=1)
    before = len(w.cards_in('P1', '手牌'))
    w.command('damage', source='P1', target='P2', amount=2)
    assert len(w.cards_in('P1', '手牌')) == before + 2


def test_kuanggu_is_mandatory_and_needs_no_choice():
    w = game(WEIYAN)
    w.command('lose_hp', target='P1', amount=1)
    # A locked skill must resolve without an activate/pass decision.
    w.command('damage', source='P1', target='P2', amount=1, skill_choices={})


def test_kuanggu_ignores_damage_dealt_by_other_players():
    w = game(WEIYAN)
    before = len(w.cards_in('P1', '手牌'))
    w.command('damage', source='P2', target='P3', amount=1)
    assert len(w.cards_in('P1', '手牌')) == before


def test_jushou_draws_three_at_finish_without_play_phase_damage():
    w = game(CAOREN)
    before = len(w.cards_in('P1', '手牌'))
    to_finish(w)
    with pytest.raises(SkillChoiceRequired):
        w.command('start_phase', phase='FINISH')
    # The failed command rolled back; replay the phase with an explicit choice.
    w.command('start_phase', phase='FINISH', skill_choices={'P1:' + JUSHOU: [True]})
    assert len(w.cards_in('P1', '手牌')) == before + 3


def test_jushou_declined_choice_draws_nothing():
    w = game(CAOREN)
    before = len(w.cards_in('P1', '手牌'))
    to_finish(w)
    w.command('start_phase', phase='FINISH', skill_choices={'P1:' + JUSHOU: [False]})
    assert len(w.cards_in('P1', '手牌')) == before


def test_jushou_not_offered_after_dealing_damage_in_play_phase():
    w = game(CAOREN)
    w.command('damage', source='P1', target='P2', amount=1)
    before = len(w.cards_in('P1', '手牌'))
    to_finish(w)
    # No choices supplied: an unreachable trigger must not demand a decision.
    w.command('start_phase', phase='FINISH', skill_choices={})
    assert len(w.cards_in('P1', '手牌')) == before


def test_mengjin_discards_one_target_card_after_slash_target():
    w = game(PANGDE)
    peach = give(w, '桃', 'P2')
    slash = give(w, '杀')
    w.command('use_card', player='P1', uid=slash, targets=['P2'],
              skill_choices={'P1:' + MENGJIN: [{'activate': True, 'cards': [peach]}]})
    assert w.locate(peach)[0] == 'DISCARD_PILE'


def test_mengjin_not_offered_when_target_has_no_cards():
    w = game(PANGDE)
    slash = give(w, '杀')
    # No skill choice supplied: the trigger must not be reachable at all.
    w.command('use_card', player='P1', uid=slash, targets=['P2'], skill_choices={})


def test_mashu_reduces_distance_to_one_seat_further():
    w = game(PANGDE)
    assert w.distance('P1', 'P3') == 1
    other = game(['标/虎/张飞', PANGDE[0], '标/虎/赵云', '标/主/孙权'])
    assert other.distance('P1', 'P3') == 2


def test_bazhen_counts_as_armor_only_while_slot_is_empty():
    w = game(WOLONG)
    assert w.armor_name('P1') == '八卦阵'
    armor = give(w, '仁王盾')
    w.command('equip', player='P1', uid=armor)
    assert w.armor_name('P1') == '仁王盾'


def test_bazhen_judges_red_as_dodge_without_equipped_armor():
    w = game(WOLONG_AT_P2)
    top(w, 'heart')
    slash = give(w, '杀')
    w.command('use_card', player='P1', uid=slash, targets=['P2'])
    window = w.response_windows[-1].window_id
    w.command('respond_equipment', player='P2', window_id=window)
    assert w.players['P2'].hp == 3
    assert not w.pending_uses


def test_bazhen_black_judgment_leaves_slash_unanswered():
    w = game(WOLONG_AT_P2)
    top(w, 'spade')
    slash = give(w, '杀')
    w.command('use_card', player='P1', uid=slash, targets=['P2'])
    window = w.response_windows[-1].window_id
    w.command('respond_equipment', player='P2', window_id=window)
    w.command('respond', window_id=w.response_windows[-1].window_id)
    assert w.players['P2'].hp == 2


def test_huoji_converts_red_hand_card_into_fire_attack():
    w = game(WOLONG)
    red = give(w, '桃', 'P1', suit='heart')
    target_card = give(w, '杀', 'P2')
    use_id = w.command('use_skill_card', player='P1', skill='火计', cards=[red], targets=['P2'])
    null_passes(w)
    w.command('choose_fire_attack', player='P2', use_id=use_id, uid=target_card)
    w.command('choose_fire_attack', player='P1', use_id=use_id, uid=None)
    assert w.players['P2'].hp == 4
    use = next(e for e in w.events if e.event_id == use_id)
    assert use.payload['card_view']['name'] == '火攻'
    assert use.skill == HUAJI


def test_huoji_rejects_black_material():
    w = game(WOLONG)
    black = give(w, '杀', 'P1', suit='spade')
    give(w, '杀', 'P2')
    with pytest.raises(RuleError):
        w.command('use_skill_card', player='P1', skill='火计', cards=[black], targets=['P2'])


def test_kanpo_nullifies_trick_from_black_hand_card():
    w = game(WOLONG_AT_P2)
    black = give(w, '杀', 'P2', suit='club')
    trick = give(w, '无中生有')
    use_id = w.command('use_card', player='P1', uid=trick, targets=['P1'])
    before = len(w.cards_in('P1', '手牌'))
    window = next(r.window_id for r in reversed(w.response_windows)
                  if r.responder == 'P2' and r.result is None)
    w.command('use_skill_card', player='P2', skill='看破', cards=[black], window_id=window)
    null_passes(w)
    # The trick resolved as nullified: no two-card draw for the target.
    assert len(w.cards_in('P1', '手牌')) == before
    responses = [e for e in w.events if e.event_type == 'CARD_RESPONSE'
                 and e.payload.get('name') == '无懈可击']
    assert responses and responses[0].payload['card_view']['source_skill'] == KANPO
    assert w.locate(black)[0] == 'DISCARD_PILE'
    assert use_id not in w.pending_uses


def test_batch_replays_identically():
    w = game(WEIYAN)
    w.command('lose_hp', target='P1', amount=1)
    w.command('damage', source='P1', target='P2', amount=1)
    assert w.digest() == w.replay().digest()
