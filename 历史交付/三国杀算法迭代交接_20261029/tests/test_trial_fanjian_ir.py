"""Fully known authored engine fixtures, never claims about video ground truth."""
import pytest

from world_model import GameWorld, RuleError
from world_model.agent_api import legal_actions, observe, step

SID = 'limited.谋周瑜.skill_2'
YID = 'limited.谋周瑜.skill_1'
ROSTER = ['限定/谋/谋周瑜', '标/虎/关羽', '标/主/孙权', '标/虎/张飞']


@pytest.fixture
def world():
    w = GameWorld(ROSTER, card_rules=False)
    w.command('start_match')
    w.command('start_turn', player='P1')
    w.command('start_phase', phase='DRAW')
    w.command('end_phase')
    w.command('start_phase', phase='PLAY')
    return w


def start(w, target='P2'):
    action = next(a for a in legal_actions(w, 'P1') if a['operation'] == 'activate_skill'
                  and a['parameters']['skill'] == SID and a['parameters']['target'] == target)
    return step(w, action)


def complete(w, choose_new=True, target='P2'):
    old = w.cards_in('P1', '手牌')[0]
    new = w.zones[('DRAW_PILE', None, None)][0]  # known synthetic fixture only
    assert start(w, target)['owner'] == 'P1'
    selected = next(a for a in legal_actions(w, 'P1')
                    if set(a['parameters']['answer']['cards']) == {old, new})
    assert step(w, selected)['owner'] == target
    choice = next(a for a in legal_actions(w, target)
                  if a['parameters']['answer'] == (new if choose_new else old))
    assert step(w, choice)['status'] == 'APPLIED'
    return old, new


@pytest.mark.parametrize('choose_new', [False, True])
@pytest.mark.parametrize('target', ['P2', 'P4'])
def test_real_two_actor_choices_and_both_hp_branches(world, choose_new, target):
    w = world
    before = len(w.cards_in('P1', '手牌'))
    hp = w.players[target].hp
    draws = sum(e.event_type == 'DRAW' for e in w.events)
    old, new = complete(w, choose_new, target)
    assert w.locate(new if choose_new else old) == ('HAND', target, None)
    assert len(w.cards_in('P1', '手牌')) == before  # draw exactly 1, give exactly 1
    assert sum(e.event_type == 'DRAW' for e in w.events) == draws + 1
    assert w.players[target].hp == hp - (not choose_new)
    assert not [e for e in w.events if e.event_type == 'DAMAGE']
    assert w.usage_counter[('P1', SID, 'turn', 1)] == 1
    assert not w._agent_pending and not w.pending_skills
    assert w.digest() == w.replay().digest()


def test_owner_and_recipient_are_separate_revision_bound_windows(world):
    w = world
    before = len(w.cards_in('P1', '手牌'))
    start(w)
    assert w._agent_pending['kind'] == 'reveal_with_drawn'
    assert len(observe(w, 'P1')['players']['P1']['hand']) == before + 1
    assert legal_actions(w, 'P2') == []
    owner_choice = legal_actions(w, 'P1')[0]
    step(w, owner_choice)
    assert w._agent_pending['kind'] == 'choose_revealed_card'
    assert w._agent_pending['skill_owner'] == 'P1'
    assert legal_actions(w, 'P1') == []
    hp = w.players['P2'].hp
    recipient_choice = legal_actions(w, 'P2')[0]
    step(w, recipient_choice)
    committed = w.digest()
    with pytest.raises(RuleError):
        step(w, recipient_choice)  # old actor/window revision cannot be replayed
    assert w.digest() == committed
    assert w.players['P2'].hp in (hp, hp - 1)


@pytest.mark.parametrize('invalid', ['missing_new', 'duplicate', 'foreign', 'self'])
def test_invalid_material_or_self_target_rejects_without_spending_draw_or_quota(world, invalid):
    w = world
    new = w.zones[('DRAW_PILE', None, None)][0]
    old = w.cards_in('P1', '手牌')
    cards = {'missing_new': old[:2], 'duplicate': [new, new],
             'foreign': [new, w.cards_in('P2', '手牌')[0]], 'self': [old[0], new]}[invalid]
    before = w.digest()
    with pytest.raises(RuleError):
        w.command('activate_skill', player='P1', skill=SID, target='P1' if invalid == 'self' else 'P2',
                  skill_choices={'P1:' + SID: [{'cards': cards}], 'P2:' + SID: [new]})
    assert w.digest() == before


def test_same_name_cards_use_uid_not_printed_name(world):
    w = world
    old = next(uid for uid in w.cards_in('P1', '手牌') if any(
        c.printed_name == w.cards[uid].printed_name and other != uid
        for other, c in w.cards.items() if w.locate(other)[0] == 'DRAW_PILE'))
    new = next(uid for uid in w.zones[('DRAW_PILE', None, None)]
               if w.cards[uid].printed_name == w.cards[old].printed_name)
    w.command('move_cards', uids=[new], zone='DRAW_PILE', top=True)
    hp = w.players['P2'].hp
    w.command('activate_skill', player='P1', skill=SID, target='P2',
              skill_choices={'P1:' + SID: [{'cards': [old, new]}], 'P2:' + SID: [old]})
    assert w.players['P2'].hp == hp - 1
    assert w.locate(new) == ('HAND', 'P1', None)


def test_dynamic_turn_quota_and_yingzi_draw_does_not_repeat(world):
    w = world
    bonus = w.read_mark('P1', YID, '英姿_反间次数')
    assert bonus == 2
    for _ in range(1 + bonus):
        complete(w)
        assert w.read_mark('P1', YID, '英姿_反间次数') == bonus
    before = w.digest()
    with pytest.raises(RuleError):
        w.command('activate_skill', player='P1', skill=SID, target='P2')
    assert w.digest() == before
    w.command('end_phase'); w.command('end_turn')
    w.command('start_turn', player='P1', extra=True)
    w.command('start_phase', phase='PLAY')  # no DRAW: no captured Yingzi bonus
    assert w.read_mark('P1', YID, '英姿_反间次数') == 0
    complete(w)
    with pytest.raises(RuleError):
        w.command('activate_skill', player='P1', skill=SID, target='P2')


def test_no_card_or_wrong_phase_refuses_before_drawing(world):
    w = world
    w.command('move_cards', uids=w.cards_in('P1', '手牌'), zone='DISCARD_PILE')
    before = w.digest()
    with pytest.raises(RuleError):
        w.command('activate_skill', player='P1', skill=SID, target='P2')
    assert w.digest() == before
    w.command('end_phase')
    with pytest.raises(RuleError):
        w.command('activate_skill', player='P1', skill=SID, target='P2')


def test_reveal_has_public_evidence_but_no_other_hidden_cards(world):
    w = world
    start(w)
    cards = legal_actions(w, 'P1')[0]['parameters']['answer']['cards']
    step(w, legal_actions(w, 'P1')[0])
    view = observe(w, 'P2')
    assert 'hand' not in view['players']['P1']
    reveal = next(e for e in view['public_history'] if e['event_type'] == 'CARD_REVEAL')
    assert {c['uid'] for c in reveal['data']['cards']} == set(cards)
