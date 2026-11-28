"""神话/火 第四批（太史慈、荀彧、庞统、颜良文丑）运行时回归。"""
import pytest

from test_agent_api import game, give
from 世界模型 import RuleError
from 世界模型.standard_runtime import SkillChoiceRequired

TAISHICI = ['神话/火/太史慈', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
XUNYU = ['神话/火/荀彧', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
XUNYU_P2 = ['标/主/刘备', '神话/火/荀彧', '标/虎/赵云', '标/主/孙权']
XUNYU_BIG = ['神话/火/荀彧', '标/虎/张飞', '标/名/华雄', '标/主/孙权']
PANGTONG = ['神话/火/庞统', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
YANLIANG = ['神话/火/颜良文丑', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']

TIANYI = 'myth.太史慈.skill_1'
QUHU = 'myth.荀彧.skill_1'
JIEMING = 'myth.荀彧.skill_2'
LIANHUAN = 'myth.庞统.skill_1'
NIEPAN = 'myth.庞统.skill_2'
SHUANGXIONG = 'myth.颜良文丑.skill_1'

QUIET = lambda w: {p + ':' + sid: [False] * 100 for p, sid in w.standard_runtime.installed}


def take(w, pid, rank=None, name=None, suit=None):
    """Move one deck card with the requested printed attributes into a hand."""
    uid = next(uid for uid, card in w.cards.items()
               if w.locate(uid)[0] == 'DRAW_PILE'
               and (rank is None or card.printed_rank == rank)
               and (name is None or card.printed_name == name)
               and (suit is None or card.printed_suit == suit))
    w.command('move_cards', uids=[uid], zone='HAND', owner=pid, skill_choices=QUIET(w))
    return uid


def open_windows(w):
    return [r for r in w.response_windows if r.result is None]


def settle(w):
    for _ in range(40):
        window = next((r for r in w.response_windows if r.result is None), None)
        if window is not None:
            w.command('respond', window_id=window.window_id, uid=None)
            continue
        ready = [k for k, p in w.pending_uses.items() if w.continuation_ready(p)]
        if ready:
            w.command('resume_use', use_id=ready[0])
            continue
        skill = next((k for k, p in w.pending_skills.items() if w.continuation_ready(p)), None)
        if skill is not None:
            w.command('resume_skill', event_id=skill)
            continue
        return
    raise AssertionError('Settlement did not finish')


def damage_natures(w):
    return [e.payload['nature'] for e in w.events if e.event_type == 'DAMAGE' and not e.cancelled]


def test_batch_four_installs_reviewed_programs():
    w = game(TAISHICI, phase=None)
    tianyi = w.standard_runtime.installed[('P1', TIANYI)]['program']
    assert tianyi['contest']['participants'] == 'OWNER_AND_TARGETS'
    assert [q['property'] for q in tianyi['queries']] == [
        'slash_limit', 'slash_distance_unlimited', 'slash_extra_target_count']
    xunyu = game(XUNYU, phase=None)
    assert xunyu.standard_runtime.installed[('P1', QUHU)]['program']['contest']['target_hp_greater'] is True
    assert xunyu.standard_runtime.installed[('P1', JIEMING)]['program']['stage'] == 'AFTER_DAMAGE'
    pang = game(PANGTONG, phase=None)
    lian = pang.standard_runtime.installed[('P1', LIANHUAN)]['program']
    assert lian['conversion']['suit'] == 'club' and lian['conversion']['outputs'] == ['铁索连环']
    niepan = pang.standard_runtime.installed[('P1', NIEPAN)]['program']
    assert niepan['stage'] == 'DYING_ENTER' and niepan['limit_scope'] == 'MATCH'
    yan = game(YANLIANG, phase=None)
    shuang = yan.standard_runtime.installed[('P1', SHUANGXIONG)]['program']
    assert shuang['conversion']['outputs'] == ['决斗']
    assert shuang['dynamic_conversion']['kind'] == 'DIFFERENT_COLOR_FROM_RECORDED'


def test_tianyi_win_grants_phase_bonus_and_expires_with_the_phase():
    w = game(TAISHICI)
    high, low = take(w, 'P1', rank=13), take(w, 'P2', rank=1)
    w.command('activate_skill', player='P1', skill=TIANYI, target=['P2'],
              skill_choices={'P1:' + TIANYI: [high], 'P2:' + TIANYI: [low]})
    assert w._numeric_rule('slash_limit', 1, 'P1') == 2
    assert w.standard_runtime.query(w, 'slash_distance_unlimited', 'P1', False) is True
    assert w.slash_target_limit('P1') == 2
    assert w.card_operation_allowed('P1', {'name': '杀', 'color': 'red'}, 'USE') is True
    # The contest material leaves both hands and settles into the discard pile.
    assert w.locate(high)[0] == 'DISCARD_PILE' and w.locate(low)[0] == 'DISCARD_PILE'
    settle(w)
    w.command('end_phase')
    assert w.standard_runtime.query(w, 'slash_distance_unlimited', 'P1', False) is False
    assert w._numeric_rule('slash_limit', 1, 'P1') == 1


def test_tianyi_losing_or_tying_forbids_using_slash_for_the_turn():
    for mine_rank, other_rank in ((1, 13), (13, 13)):
        w = game(TAISHICI)
        mine, other = take(w, 'P1', rank=mine_rank), take(w, 'P2', rank=other_rank)
        w.command('activate_skill', player='P1', skill=TIANYI, target=['P2'],
                  skill_choices={'P1:' + TIANYI: [mine], 'P2:' + TIANYI: [other]})
        assert w.standard_runtime.query(w, 'slash_distance_unlimited', 'P1', False) is False
        assert w.card_operation_allowed('P1', {'name': '杀', 'color': 'red'}, 'USE') is False
        # 火杀/雷杀 share the slash name family and are forbidden as well.
        assert w.card_operation_allowed('P1', {'name': '火杀', 'color': 'red'}, 'USE') is False
        # Responding with a slash is a 打出, not a 使用, so it stays legal.
        assert w.card_operation_allowed('P1', {'name': '杀', 'color': 'red'}, 'USE', 'RESPONSE') is True
        assert w.card_operation_allowed('P1', {'name': '桃', 'color': 'red'}, 'USE') is True
        slash = take(w, 'P1', name='杀', suit='spade')
        with pytest.raises(RuleError):
            w.command('use_card', player='P1', uid=slash, targets=['P2'], skill_choices=QUIET(w))


def test_tianyi_requires_a_target_with_hand_cards():
    w = game(TAISHICI)
    take(w, 'P1', rank=5)
    for pid in ('P2', 'P3', 'P4'):
        take(w, pid, rank=6)
    legal = [a for a in w.legal_actions('P1') if a['operation'] == 'activate_skill']
    assert [a['parameters']['target'] for a in legal] == [['P2'], ['P3'], ['P4']]
    w.command('move_cards', uids=list(w.cards_in('P2', '手牌')), zone='DISCARD_PILE',
              reason='discard', actor='P2', skill_choices=QUIET(w))
    legal = [a for a in w.legal_actions('P1') if a['operation'] == 'activate_skill']
    assert [a['parameters']['target'] for a in legal] == [['P3'], ['P4']]


def test_quhu_win_has_the_opponent_damage_a_target_in_its_own_range():
    w = game(XUNYU)
    high, low = take(w, 'P1', rank=13), take(w, 'P2', rank=2)
    w.command('activate_skill', player='P1', skill=QUHU, target=['P2'],
              skill_choices={'P1:' + QUHU: [high, 'P3'], 'P2:' + QUHU: [low],
                             'P1:' + JIEMING: [False]})
    hits = [e for e in w.events if e.event_type == 'DAMAGE' and not e.cancelled]
    assert [(e.source, e.target, e.payload['final_amount']) for e in hits] == [('P2', 'P3', 1)]


def test_quhu_loss_damages_the_owner_and_requires_a_higher_hp_target():
    w = game(XUNYU)
    high, low = take(w, 'P1', rank=1), take(w, 'P2', rank=13)
    w.command('activate_skill', player='P1', skill=QUHU, target=['P2'],
              skill_choices={'P1:' + QUHU: [high], 'P2:' + QUHU: [low],
                             'P1:' + JIEMING: [False]})
    hits = [e for e in w.events if e.event_type == 'DAMAGE' and not e.cancelled]
    assert [(e.source, e.target) for e in hits] == [('P2', 'P1')]
    # A target must have more HP than 荀彧 himself; losing HP shrinks the set.
    w2 = game(XUNYU)
    take(w2, 'P1', rank=5)
    for pid in ('P2', 'P3', 'P4'):
        take(w2, pid, rank=6)
    legal = [a for a in w2.legal_actions('P1') if a['operation'] == 'activate_skill']
    assert [a['parameters']['target'] for a in legal] == [['P2'], ['P3'], ['P4']]
    w2.command('lose_hp', target='P2', amount=2)
    legal = [a for a in w2.legal_actions('P1') if a['operation'] == 'activate_skill']
    assert [a['parameters']['target'] for a in legal] == [['P3'], ['P4']]


def test_jieming_draws_up_to_max_hp_and_never_past_five():
    w = game(XUNYU)
    w.command('damage', source='P2', target='P1',
              skill_choices={'P1:' + JIEMING: [{'activate': True, 'target': 'P1'}]})
    assert [e.payload['count'] for e in w.events
            if e.event_type == 'DRAW' and e.payload['reason'] == 'skill_draw'] == [3]
    assert len(w.cards_in('P1', '手牌')) == 3
    # A second damage event re-triggers once and draws nothing when already full.
    w.command('damage', source='P2', target='P1',
              skill_choices={'P1:' + JIEMING: [{'activate': True, 'target': 'P1'}]})
    assert len(w.cards_in('P1', '手牌')) == 3


def test_jieming_can_be_declined_and_targets_other_players():
    w = game(XUNYU)
    w.command('damage', source='P2', target='P1', skill_choices={'P1:' + JIEMING: [False]})
    assert not [e for e in w.events
                if e.event_type == 'DRAW' and e.payload['reason'] == 'skill_draw']
    w.command('damage', source='P2', target='P1',
              skill_choices={'P1:' + JIEMING: [{'activate': True, 'target': 'P3'}]})
    # 赵云 has a 4-point maximum, so 节命 fills the hand to four, not to five.
    assert len(w.cards_in('P3', '手牌')) == 4


def test_jieming_caps_the_target_hand_size_at_five():
    w = game(XUNYU_BIG)
    w.command('damage', source='P2', target='P1',
              skill_choices={'P1:' + JIEMING: [{'activate': True, 'target': 'P3'}]})
    # 华雄 has a 6-point maximum, but 节命 stops at five cards.
    assert len(w.cards_in('P3', '手牌')) == 5


def test_lianhuan_converts_a_club_card_into_iron_chain_and_recasts():
    w = game(PANGTONG)
    club = take(w, 'P1', suit='club')
    w.command('use_skill_card', player='P1', skill=LIANHUAN, cards=[club], targets=['P2', 'P3'],
              skill_choices=QUIET(w))
    settle(w)
    assert w.players['P2'].chained and w.players['P3'].chained
    assert w.locate(club)[0] == 'DISCARD_PILE'
    w2 = game(PANGTONG)
    club2 = take(w2, 'P1', suit='club')
    w2.command('use_skill_card', player='P1', skill=LIANHUAN, cards=[club2], targets=[],
               skill_choices=QUIET(w2))
    assert w2.locate(club2)[0] == 'DISCARD_PILE'
    assert [e.payload['reason'] for e in w2.events
            if e.event_type == 'DRAW' and e.payload['reason'] != 'effect'] == ['recast']


def test_lianhuan_rejects_non_club_material_and_extra_phase_draw_follows_chains():
    w = game(PANGTONG)
    heart = take(w, 'P1', suit='heart')
    with pytest.raises(RuleError):
        w.command('use_skill_card', player='P1', skill=LIANHUAN, cards=[heart], targets=['P2'],
                  skill_choices=QUIET(w))
    w2 = game(PANGTONG, phase=None)
    w2.command('set_chained', player='P2', value=True)
    w2.command('set_chained', player='P3', value=True)
    w2.command('start_phase', phase='DRAW', skill_choices=QUIET(w2))
    # The first player's first turn draws one card; two chained players add two.
    assert [e.payload['count'] for e in w2.events
            if e.event_type == 'DRAW' and e.payload['reason'] == 'phase_draw'] == [3]
    # The bonus is capped at three chained players.
    w3 = game(PANGTONG, phase=None)
    for pid in ('P2', 'P3', 'P4'):
        w3.command('set_chained', player=pid, value=True)
    w3.command('start_phase', phase='DRAW', skill_choices=QUIET(w3))
    # Three chained players would add three cards; the bonus stops at three.
    assert [e.payload['count'] for e in w3.events
            if e.event_type == 'DRAW' and e.payload['reason'] == 'phase_draw'] == [4]


def test_niepan_clears_every_zone_recovers_to_three_and_limits_once():
    w = game(PANGTONG)
    hand = take(w, 'P1', name='桃')
    weapon = take(w, 'P1', name='青龙偃月刀')
    w.command('equip', player='P1', uid=weapon)
    w.command('damage', source='P2', target='P1', amount=3,
              skill_choices={'P1:' + NIEPAN: [True]})
    assert w.players['P1'].hp == 3 and w.players['P1'].alive
    assert not w.players['P1'].equipment_slots
    assert w.locate(hand)[0] == 'DISCARD_PILE' and w.locate(weapon)[0] == 'DISCARD_PILE'
    assert len(w.cards_in('P1', '手牌')) == 3
    assert not w.resolution_stack
    # After 涅槃 every damage the owner causes counts as fire damage.
    w.command('damage', source='P1', target='P2', skill_choices=QUIET(w))
    assert damage_natures(w)[-1] == 'FIRE'
    # A second dying state cannot use 涅槃 again in the same match.
    w.command('damage', source='P2', target='P1', amount=3, skill_choices={'P1:' + NIEPAN: [True]})
    assert [e.payload['count'] for e in w.events
            if e.event_type == 'DRAW' and e.payload['reason'] == 'skill_draw'] == [3]
    assert any(r.get('dying') == 'P1' for r in w.resolution_stack)


def test_niepan_declined_keeps_the_normal_dying_flow():
    w = game(PANGTONG)
    w.command('damage', source='P2', target='P1', amount=3, skill_choices={'P1:' + NIEPAN: [False]})
    assert w.players['P1'].hp <= 0
    assert any(r.get('dying') == 'P1' for r in w.resolution_stack)
    assert not [e for e in w.events if e.event_type == 'DAMAGE' and e.payload['nature'] == 'FIRE']


def test_shuangxiong_replaces_the_phase_draw_and_arms_the_duel_conversion():
    w = game(YANLIANG, phase=None)
    top = list(w.zones[('DRAW_PILE', None, None)][:2])
    picked = top[0]
    w.command('start_phase', phase='DRAW', skill_choices={'P1:' + SHUANGXIONG: [{'activate': True}, picked]})
    assert w.cards_in('P1', '手牌') == [picked]
    assert w.zones[('DRAW_PILE', None, None)][0] == top[1]
    assert not [e for e in w.events
                if e.event_type == 'DRAW' and e.payload['reason'] == 'phase_draw']
    color = w.effective(picked, 'color', 'P1')
    same = take(w, 'P1', suit='heart' if color == 'red' else 'spade')
    other = take(w, 'P1', suit='spade' if color == 'red' else 'heart')
    w.command('end_phase')
    w.command('start_phase', phase='PLAY', skill_choices=QUIET(w))
    with pytest.raises(RuleError):
        w.command('use_skill_card', player='P1', skill=SHUANGXIONG, cards=[same], targets=['P2'],
                  skill_choices=QUIET(w))
    w.command('use_skill_card', player='P1', skill=SHUANGXIONG, cards=[other], targets=['P2'],
              skill_choices=QUIET(w))
    uses = [e for e in w.events if e.event_type == 'CARD_USE' and e.payload['name'] == '决斗']
    assert len(uses) == 1 and uses[0].source == 'P1'


def test_shuangxiong_conversion_is_unavailable_before_the_draw_phase_choice():
    w = game(YANLIANG)
    card = take(w, 'P1', suit='club')
    with pytest.raises(RuleError):
        w.command('use_skill_card', player='P1', skill=SHUANGXIONG, cards=[card], targets=['P2'],
                  skill_choices=QUIET(w))
    assert not [a for a in w.legal_actions('P1')
                if a['type'] == 'USE_SKILL_CARD' and a['parameters'].get('skill') == SHUANGXIONG]


def test_shuangxiong_legal_actions_only_offer_the_opposite_colour():
    w = game(YANLIANG, phase=None)
    top = list(w.zones[('DRAW_PILE', None, None)][:2])
    w.command('start_phase', phase='DRAW',
              skill_choices={'P1:' + SHUANGXIONG: [{'activate': True}, top[0]]})
    w.command('end_phase')
    w.command('start_phase', phase='PLAY', skill_choices=QUIET(w))
    red = take(w, 'P1', suit='heart')
    black = take(w, 'P1', suit='spade')
    recorded = w.effective(top[0], 'color', 'P1')
    allowed = {a['parameters']['cards'][0] for a in w.legal_actions('P1')
               if a['type'] == 'USE_SKILL_CARD' and a['parameters'].get('skill') == SHUANGXIONG}
    assert allowed == {black if recorded == 'red' else red}


def test_batch_four_replay_is_deterministic():
    w = game(TAISHICI)
    high, low = take(w, 'P1', rank=13), take(w, 'P2', rank=1)
    w.command('activate_skill', player='P1', skill=TIANYI, target=['P2'],
              skill_choices={'P1:' + TIANYI: [high], 'P2:' + TIANYI: [low]})
    slash = take(w, 'P1', name='杀', suit='heart')
    w.command('use_card', player='P1', uid=slash, targets=['P2'], skill_choices=QUIET(w))
    settle(w)
    assert w.replay().digest() == w.digest()
