import json
from pathlib import Path

import pytest

from 世界模型 import GameWorld, RuleError, UnsupportedRule
from 世界模型.runtime_compiler import load_character


ROOT = Path(__file__).resolve().parents[1] / '武将建模'
GU = '极/权/极刘备'
QUAN = '极/权/极孙权'
PI = '极/权/极曹丕'
ZHANG = '标/虎/张飞'
ZHAO = '标/虎/赵云'
SUN = '标/主/孙权'


def passes(world):
    return {p + ':' + sid: [False] * 64 for p, sid in world.standard_runtime.installed}


def setup(lineup, actor, phase=True):
    world = GameWorld(lineup, seed=17)
    world.command('start_match', skill_choices=passes(world))
    world.command('start_turn', player=actor)
    for pid in world.players:
        world.command('move_cards', uids=list(world.cards_in(pid, '手牌')),
                      zone='DRAW_PILE', skill_choices=passes(world))
    if phase:
        world.command('start_phase', phase='PLAY', skill_choices=passes(world))
    return world


def give(world, predicate, pid='P1'):
    uid = next(u for u, c in world.cards.items()
               if predicate(c) and world.locate(u)[0] == 'DRAW_PILE')
    world.command('move_cards', uids=[uid], zone='HAND', owner=pid, skill_choices=passes(world))
    return uid


def give_rank(world, rank, pid='P1'):
    return give(world, lambda c: c.printed_rank == rank, pid)


def give_name(world, name, pid='P1'):
    return give(world, lambda c: c.printed_name == name, pid)


def clear_hands(world):
    for pid in world.players:
        world.command('move_cards', uids=list(world.cards_in(pid, '手牌')),
                      zone='DRAW_PILE', skill_choices=passes(world))


def assert_replay(world):
    assert world.digest() == world.replay().digest()


def test_three_zhulu_characters_load_all_skills():
    world = GameWorld([GU, QUAN, PI, ZHANG], seed=3)
    installed = set(world.standard_runtime.installed)
    assert {('P1', 'ji.刘备.skill_1'), ('P1', 'ji.刘备.skill_2'),
            ('P2', 'ji.孙权.skill_1'), ('P2', 'ji.孙权.skill_2'),
            ('P3', 'ji.曹丕.skill_1'), ('P3', 'ji.曹丕.skill_2')} <= installed
    for tid in (GU, QUAN, PI):
        runtime = load_character(ROOT, tid)
        assert runtime['execution_status'] == 'EXECUTABLE'
        assert all(s['status'] == 'EXECUTABLE' and s['card_needs'] for s in runtime['skills'])


def fire_cost_setup():
    world = setup(['标/主/刘备', ZHANG, ZHAO, SUN], 'P1')
    fire = give_name(world, '火攻')
    red = give(world, lambda c: c.printed_suit == 'heart' and c.printed_name != '火攻')
    wrong = give(world, lambda c: c.printed_suit == 'spade')
    revealed = give(world, lambda c: c.printed_suit == 'heart', 'P2')
    world.command('use_card', player='P1', uid=fire, targets=['P2'])
    use_id = next(iter(world.pending_uses))
    for _ in range(12):
        opened = [w for w in world.response_windows if w.result is None]
        if not opened:
            break
        world.command('respond', window_id=opened[0].window_id, uid=None,
                      skill_choices=passes(world))
    assert world.pending_uses[use_id]['stage'] == 'FIRE_REVEAL'
    world.command('choose_fire_attack', player='P2', use_id=use_id, uid=revealed)
    assert world.pending_uses[use_id]['stage'] == 'FIRE_COST'
    assert world.pending_uses[use_id]['revealed_suit'] == 'heart'
    return world, use_id, red, wrong


def test_fire_cost_only_offers_cards_of_revealed_suit():
    world, use_id, red, wrong = fire_cost_setup()
    costs = {a['parameters']['uid'] for a in world.legal_actions('P1') if a['type'] == 'PAY_COST'}
    assert costs == {red}
    assert wrong not in costs
    with pytest.raises(RuleError):
        world.command('choose_fire_attack', player='P1', use_id=use_id, uid=wrong)
    world.command('choose_fire_attack', player='P1', use_id=use_id, uid=red)
    assert world.players['P2'].hp == 3
    assert_replay(world)


def guizhi(world, own, other, targets, own_card, other_cards):
    sid = 'ji.刘备.skill_1'
    choices = {'P1:' + sid: [{'activate': True}, {'targets': targets}, own_card],
               'P1:ji.刘备.skill_2': [False]}
    for pid, uid in zip(targets, other_cards):
        choices[pid + ':' + sid] = [uid]
    world.command('start_phase', phase='PREPARE', skill_choices=choices)
    return next(e for e in world.events if e.event_type == 'PINDIAN')


def test_zhulu_unique_max_winner_and_tie_has_no_winner():
    world = GameWorld([GU, ZHANG, ZHAO, SUN], seed=17)
    world.command('start_match', skill_choices=passes(world))
    world.command('start_turn', player='P1')
    for pid in world.players:
        world.command('move_cards', uids=list(world.cards_in(pid, '手牌')),
                      zone='DRAW_PILE', skill_choices=passes(world))
    own = give_rank(world, 5)
    other = give_rank(world, 2, 'P2')
    event = guizhi(world, 'P1', 'P2', ['P2'], own, [other])
    assert event.payload['winner'] == 'P1' and event.payload['result'] == 'UNIQUE_MAX'
    assert all(world.locate(uid)[0] == 'DISCARD_PILE' for uid in (own, other))
    assert_replay(world)

    tied = GameWorld([GU, ZHANG, ZHAO, SUN], seed=17)
    tied.command('start_match', skill_choices=passes(tied))
    tied.command('start_turn', player='P1')
    for pid in tied.players:
        tied.command('move_cards', uids=list(tied.cards_in(pid, '手牌')),
                     zone='DRAW_PILE', skill_choices=passes(tied))
    first = give_rank(tied, 7)
    second = give_rank(tied, 7, 'P2')
    event = guizhi(tied, 'P1', 'P2', ['P2'], first, [second])
    assert event.payload['winner'] is None and event.payload['result'] == 'TIED_MAX_NO_WINNER'
    assert not any(k[1] == 'ji.刘备.skill_1' and k[2] == 'pending_count_exempt'
                   for k in tied.usage_counter)
    assert_replay(tied)


def test_guizhi_loser_gains_higher_deck_card_and_winner_charge_applies():
    world = GameWorld([GU, ZHANG, ZHAO, SUN], seed=17)
    world.command('start_match', skill_choices=passes(world))
    world.command('start_turn', player='P1')
    clear_hands(world)
    own = give_rank(world, 2)
    other = give_rank(world, 13, 'P2')
    hand_before = set(world.cards_in('P1', '手牌'))
    event = guizhi(world, 'P1', 'P2', ['P2'], own, [other])
    assert event.payload['winner'] == 'P2'
    gained = set(world.cards_in('P1', '手牌')) - hand_before
    assert len(gained) == 1
    assert all(world.cards[u].printed_rank > 2 for u in gained)
    assert world.usage_counter[('P2', 'ji.刘备.skill_1', 'pending_count_exempt', 0)] == 1
    assert_replay(world)


def test_guizhi_winner_quota_charge_allows_one_extra_slash():
    world = GameWorld([GU, ZHANG, ZHAO, SUN], seed=17)
    world.command('start_match', skill_choices=passes(world))
    world.command('start_turn', player='P1')
    clear_hands(world)
    own = give_rank(world, 5)
    other = give_rank(world, 2, 'P2')
    guizhi(world, 'P1', 'P2', ['P2'], own, [other])
    world.command('end_phase', skill_choices=passes(world))
    world.command('start_phase', phase='PLAY', skill_choices=passes(world))
    assert world.rule_charges.get(('P1', 'card_count_exempt')) == 1
    first = give_name(world, '杀')
    second = give_name(world, '杀')
    world.command('use_card', player='P1', uid=first, targets=['P2'],
                  skill_choices={'P1:ji.刘备.skill_2': [False]})
    world.command('respond', window_id=world.response_windows[-1].window_id)
    assert not any(k[0] == 'P1' and k[1] == 'slash' and v
                   for k, v in world.usage_counter.items())
    assert world.rule_charge('P1', 'card_count_exempt') == 0
    world.command('use_card', player='P1', uid=second, targets=['P2'],
                  skill_choices={'P1:ji.刘备.skill_2': [False]})
    assert len(world.response_windows) == 2
    assert_replay(world)


def test_hengyi_draw_and_give_from_lost_highest_card():
    world = setup([GU, ZHANG, ZHAO, SUN], 'P1')
    high = give_rank(world, 13)
    low = give_rank(world, 2)
    before = len(world.cards_in('P1', '手牌'))
    world.command('move_cards', uids=[high], zone='DISCARD_PILE', actor='P1', reason='discard',
                  skill_choices={'P1:ji.刘备.skill_2': [True, {'mode': 'DRAW'}]})
    assert len(world.cards_in('P1', '手牌')) == before
    assert world.locate(high)[0] == 'DISCARD_PILE'
    assert world.usage_counter[('P1', 'ji.刘备.skill_2', 'trigger', 'turn', 1)] == 1
    assert_replay(world)

    given = setup([GU, ZHANG, ZHAO, SUN], 'P1')
    card = give_rank(given, 13)
    given.command('move_cards', uids=[card], zone='DISCARD_PILE', actor='P1', reason='discard',
                  skill_choices={'P1:ji.刘备.skill_2': [True, {'mode': 'GIVE', 'target': 'P2',
                                                               'card': card}]})
    assert given.locate(card) == ('HAND', 'P2', None)
    assert_replay(given)


def zongyue_setup():
    world = setup([QUAN, ZHANG, ZHAO, SUN], 'P1')
    top = [give_rank(world, 3), give_rank(world, 4), give_rank(world, 5)]
    own = give_rank(world, 6)
    others = [give_rank(world, 13, 'P2'), give_rank(world, 9, 'P3'), give_rank(world, 8, 'P4')]
    sid = 'ji.孙权.skill_1'
    choices = {'P1:' + sid: [own]}
    for pid, uid in zip(('P2', 'P3', 'P4'), others):
        choices[pid + ':' + sid] = [uid]
    world.command('activate_skill', player='P1', skill=sid, cards=top,
                  target=['P2', 'P3', 'P4'], skill_choices=choices)
    return world, top, own, others


def test_zongyue_topdeck_order_winner_draw_and_owner_gains_submitted_cards():
    world, top, own, others = zongyue_setup()
    event = next(e for e in world.events if e.event_type == 'PINDIAN')
    assert event.payload['winner'] == 'P2'
    assert world.zones[('DRAW_PILE', None, None)][0] == top[2]
    assert all(world.locate(uid) == ('HAND', 'P1', None) for uid in others)
    assert world.locate(own)[0] == 'DISCARD_PILE'
    assert world.turn_marks[('P1', 'zhulu', 'participants')] == ['P1', 'P2', 'P3', 'P4']
    assert world.turn_marks[('P1', 'zhulu', 'zongyue_activated')] is True
    assert_replay(world)


def test_luheng_uses_virtual_slash_on_max_hand_zhulu_participant():
    world, _, _, _ = zongyue_setup()
    world.command('end_phase', skill_choices=passes(world))
    sid = 'ji.孙权.skill_2'
    world.command('start_phase', phase='FINISH',
                  skill_choices={'P1:' + sid: [True, {'target': 'P2'}]})
    assert world.pending_uses
    world.command('respond', window_id=world.response_windows[-1].window_id)
    assert world.players['P2'].hp == 3
    assert_replay(world)


def test_chaowei_winner_three_slash_charge_and_nonwinner_punish():
    world = setup([ZHANG, ZHAO, PI, SUN], 'P3')
    own = give_rank(world, 9, 'P3')
    loser = give_rank(world, 2, 'P4')
    gift = give_rank(world, 4, 'P4')
    sid = 'ji.曹丕.skill_1'
    world.command('activate_skill', player='P3', skill=sid, target=['P4'],
                  skill_choices={'P3:' + sid: [own],
                                 'P4:' + sid: [loser, {'mode': 'GIVE', 'card': gift}]})
    event = next(e for e in world.events if e.event_type == 'PINDIAN')
    assert event.payload['winner'] == 'P3'
    assert world.rule_charges[('P3', 'slash_limit_unlimited')] == 3
    assert world.locate(gift) == ('HAND', 'P3', None)
    slashes = [give_name(world, '杀', 'P3') for _ in range(4)]
    for uid in slashes[:3]:
        world.command('use_card', player='P3', uid=uid, targets=['P4'])
        world.command('respond', window_id=world.response_windows[-1].window_id)
    assert world.players['P4'].hp == 1 and not world.rule_charges
    with pytest.raises(RuleError):
        world.command('use_card', player='P3', uid=slashes[3], targets=['P4'])
    assert_replay(world)


def test_enshe_prevents_damage_keeps_highest_cards_and_expires_next_target_turn():
    world = setup([ZHANG, ZHAO, PI, SUN], 'P3')
    highest = [give_rank(world, 10, 'P1'), give_rank(world, 10, 'P1')]
    low = give_rank(world, 3, 'P1')
    before = world.players['P1'].hp
    sid = 'ji.曹丕.skill_2'
    world.command('damage', source='P3', target='P1', amount=1,
                  skill_choices={'P3:' + sid: [True]})
    assert world.players['P1'].hp == before
    assert all(world.locate(uid) == ('HAND', 'P3', None) for uid in highest)
    assert world.locate(low) == ('HAND', 'P1', None)
    assert world.players['P3'].character.skill_state[sid]['enshe_obtained_from'] == ['P1']
    modifier = next(m for m in world.modifiers if m.property == 'card_category_prohibited')
    assert modifier.player == 'P1' and modifier.expires == 'TARGET_NEXT_TURN_START'
    view = world.card_view(low, 'P1')
    assert not world.card_operation_allowed('P1', view, 'USE')
    assert world.card_operation_allowed('P1', view, 'PLAY')
    assert world.usage_counter[('P3', sid, 'round', next(
        v for k, v in world.usage_counter.items()
        if k[0] == 'P3' and k[1] == sid and k[2] == 'round'), 'P1')] == 1
    world.command('end_phase', skill_choices=passes(world))
    world._last_phase = 5
    world.command('end_turn', skill_choices=passes(world))
    world.command('start_turn', player='P1', skill_choices=passes(world))
    assert not any(m.property == 'card_category_prohibited' for m in world.modifiers)
    assert_replay(world)


def test_enshe_rank_bonus_uses_distinct_characters_that_gained_cards():
    world = setup([ZHANG, ZHAO, PI, SUN], 'P3')
    top = [give_rank(world, 10, 'P1'), give_rank(world, 10, 'P1')]
    sid2 = 'ji.曹丕.skill_2'
    world.command('damage', source='P3', target='P1', amount=1,
                  skill_choices={'P3:' + sid2: [True]})
    assert all(world.locate(uid) == ('HAND', 'P3', None) for uid in top)
    own = give_rank(world, 2, 'P3')
    other = give_rank(world, 2, 'P1')
    sid1 = 'ji.曹丕.skill_1'
    world.command('activate_skill', player='P3', skill=sid1, target=['P1'],
                  skill_choices={'P3:' + sid1: [own],
                                 'P1:' + sid1: [other, {'mode': 'DAMAGE'}]})
    event = next(e for e in world.events if e.event_type == 'PINDIAN')
    assert event.payload['ranks_by_player'] == {'P3': 3, 'P1': 2}
    assert event.payload['winner'] == 'P3'
    assert world.players['P1'].hp == 3
    assert_replay(world)
