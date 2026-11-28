"""神话/山 第三批（孙策、刘禅、张昭张纮、蔡文姬）运行时回归。"""
import pytest

from test_agent_api import game, give
from 世界模型 import RuleError
from 世界模型.standard_runtime import SkillChoiceRequired

SUNCE = ['神话/山/孙策', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
SUNCE_P2 = ['标/主/刘备', '神话/山/孙策', '标/虎/赵云', '标/主/孙权']
LIUSHAN = ['标/主/刘备', '神话/山/刘禅', '标/虎/赵云', '标/主/孙权']
LIUSHAN_P1 = ['神话/山/刘禅', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
ZHANGZHAO = ['神话/山/张昭张纮', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
GUZHENG = ['标/主/刘备', '标/虎/张飞', '神话/山/张昭张纮', '标/主/孙权']
CAIWENJI = ['标/主/刘备', '标/虎/张飞', '神话/山/蔡文姬', '标/主/孙权']

JIANG = 'myth.孙策.skill_1'
HUNZI = 'myth.孙策.skill_2'
YINGZI = 'myth.孙策.skill_3'
YINGHUN = 'myth.孙策.skill_4'
XIANGLE = 'myth.刘禅.skill_1'
FANGQUAN = 'myth.刘禅.skill_2'
ZHIJIAN = 'myth.张昭张纮.skill_1'
GUZHENG_SKILL = 'myth.张昭张纮.skill_2'
BEIGE = 'myth.蔡文姬.skill_1'
DUANCHANG = 'myth.蔡文姬.skill_2'


def open_windows(w):
    return [r for r in w.response_windows if r.result is None]


def pass_windows(w, choices=None):
    for window in open_windows(w):
        w.command('respond', window_id=window.window_id, uid=None, skill_choices=choices or {})


def settle(w):
    """Close every response window and finish every suspended continuation."""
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


def draws(w, count=None):
    return [e.payload['count'] for e in w.events
            if e.event_type == 'DRAW' and (count is None or e.payload['count'] == count)]


def test_batch_three_installs_with_branches_and_granted_skills():
    w = game(SUNCE, phase=None)
    assert w.standard_runtime.installed[('P1', JIANG)]['program']['listeners'][0]['stage'] == 'TARGET_CONFIRMED'
    assert w.standard_runtime.installed[('P1', HUNZI)]['program']['effects'][0]['op'] == 'AWAKEN_GRANT'
    # 英姿/英魂 live in the template but stay inert until the awakening grants them.
    assert not w.standard_runtime.enabled(w, 'P1', YINGZI)
    assert not w.standard_runtime.enabled(w, 'P1', YINGHUN)
    assert ('P1', YINGZI) not in w.standard_runtime.installed
    lian = game(LIUSHAN, phase=None)
    assert lian.standard_runtime.installed[('P2', FANGQUAN)]['program']['active'] is True
    assert lian.standard_runtime.installed[('P2', XIANGLE)]['program']['optional'] is False


def test_ji_ang_draws_for_red_slash_and_duel_but_not_black_slash():
    w = game(SUNCE)
    red = give(w, '杀', 'P1', suit='heart')
    w.command('use_card', player='P1', uid=red, targets=['P2'],
              skill_choices={'P1:' + JIANG: [True]})
    assert draws(w, 1) == [1]

    black = game(SUNCE)
    spade = give(black, '杀', 'P1', suit='spade')
    black.command('use_card', player='P1', uid=spade, targets=['P2'],
                  skill_choices={'P1:' + JIANG: [True]})
    assert draws(black, 1) == []

    duel = game(SUNCE)
    card = give(duel, '决斗', 'P1')
    duel.command('use_card', player='P1', uid=card, targets=['P2'],
                 skill_choices={'P1:' + JIANG: [True]})
    assert draws(duel, 1) == [1]


def test_ji_ang_triggers_when_sunce_becomes_the_target():
    w = game(SUNCE_P2)
    red = give(w, '杀', 'P1', suit='diamond')
    w.command('use_card', player='P1', uid=red, targets=['P2'],
              skill_choices={'P2:' + JIANG: [True]})
    assert draws(w, 1) == [1]


def test_ji_ang_declined_draws_nothing():
    w = game(SUNCE)
    red = give(w, '杀', 'P1', suit='heart')
    w.command('use_card', player='P1', uid=red, targets=['P2'],
              skill_choices={'P1:' + JIANG: [False]})
    assert draws(w, 1) == []


def test_hunzi_awakening_reduces_max_hp_and_grants_both_skills():
    w = game(SUNCE, phase=None)
    w.command('lose_hp', target='P1', amount=3)
    # Awakening happens first, so 英魂 is already usable in the same window.
    w.command('start_phase', phase='PREPARE', skill_choices={'P1:' + YINGHUN: [False]})
    assert w.players['P1'].max_hp == 3
    assert w.players['P1'].character.acquired_skills == [YINGZI, YINGHUN]
    assert w.standard_runtime.enabled(w, 'P1', YINGZI)
    assert w.standard_runtime.enabled(w, 'P1', YINGHUN)


def test_hunzi_requires_exactly_one_hp():
    w = game(SUNCE, phase=None)
    w.command('lose_hp', target='P1', amount=2)
    w.command('start_phase', phase='PREPARE', skill_choices={})
    assert w.players['P1'].max_hp == 4
    assert w.players['P1'].character.acquired_skills == []


def test_yinghun_option_one_draws_lost_hp_then_discards_one():
    w = game(SUNCE, phase=None)
    w.command('lose_hp', target='P1', amount=3)  # hp 1 -> awakening, max 3, X = 2
    for _ in range(3):
        give(w, '桃', 'P2')
    before = len(w.cards_in('P2', '手牌'))
    discarded = w.cards_in('P2', '手牌')[0]
    w.command('start_phase', phase='PREPARE', skill_choices={
        'P1:' + YINGHUN: [{'activate': True, 'target': 'P2'}, 1],
        'P2:' + YINGHUN: [[discarded]]})
    assert len(w.cards_in('P2', '手牌')) == before + 2 - 1
    assert w.players['P2'].alive and w.players['P1'].max_hp == 3
    assert any(e.payload.get('yinghun_mode') == 1 for e in w.events)


def test_yinghun_option_two_draws_one_then_discards_lost_hp():
    w = game(SUNCE, phase=None)
    w.command('lose_hp', target='P1', amount=3)
    for _ in range(4):
        give(w, '桃', 'P2')
    before = len(w.cards_in('P2', '手牌'))
    picked = w.cards_in('P2', '手牌')[:2]
    w.command('start_phase', phase='PREPARE', skill_choices={
        'P1:' + YINGHUN: [{'activate': True, 'target': 'P2'}, 2],
        'P2:' + YINGHUN: [list(picked)]})
    assert len(w.cards_in('P2', '手牌')) == before + 1 - 2
    assert all(u in w.zones[('DISCARD_PILE', None, None)] for u in picked)


def test_yinghun_is_not_offered_before_the_awakening():
    w = game(SUNCE, phase=None)
    # Full HP: 魂姿 does not awaken and 英魂 was never gained, so no decision.
    w.command('start_phase', phase='PREPARE', skill_choices={})
    assert w.players['P1'].max_hp == 4
    assert w.players['P1'].character.acquired_skills == []


def test_xiangle_nullifies_the_slash_when_the_user_refuses_to_discard():
    w = game(LIUSHAN)
    slash = give(w, '杀', 'P1')
    give(w, '桃', 'P1')
    hp = w.players['P2'].hp
    w.command('use_card', player='P1', uid=slash, targets=['P2'],
              skill_choices={'P1:' + XIANGLE: [False]})
    pass_windows(w)
    assert w.players['P2'].hp == hp
    use = next(e for e in w.events if e.event_type == 'CARD_USE')
    assert 'CARD_EFFECT_PREVENTED' in use.payload['timings']
    assert use.payload['target_flags']['P2']['effect_nullified'] is True


def test_xiangle_lets_the_slash_through_after_a_basic_card_discard():
    w = game(LIUSHAN)
    slash = give(w, '杀', 'P1')
    peach = give(w, '桃', 'P1')
    hp = w.players['P2'].hp
    w.command('use_card', player='P1', uid=slash, targets=['P2'],
              skill_choices={'P1:' + XIANGLE: [peach]})
    pass_windows(w)
    assert w.players['P2'].hp == hp - 1
    assert peach in w.zones[('DISCARD_PILE', None, None)]


def test_xiangle_without_any_basic_card_needs_no_decision():
    w = game(LIUSHAN)
    slash = give(w, '杀', 'P1')
    hp = w.players['P2'].hp
    w.command('use_card', player='P1', uid=slash, targets=['P2'], skill_choices={})
    pass_windows(w)
    assert w.players['P2'].hp == hp


def test_fangquan_skips_play_phase_and_queues_an_extra_turn():
    w = game(LIUSHAN_P1, phase='PLAY')
    peach = give(w, '桃', 'P1')
    w.command('activate_skill', player='P1', skill=FANGQUAN)
    assert w.phase_state['phase'] is None
    w.command('start_phase', phase='DISCARD')
    w.command('end_phase')
    assert w.extra_turn_queue == []
    w.command('end_turn', skill_choices={'P1:' + FANGQUAN: [
        {'activate': True, 'cards': [peach], 'target': 'P2'}]})
    assert peach in w.zones[('DISCARD_PILE', None, None)]
    assert w.extra_turn_queue[0]['player'] == 'P2'
    assert w.extra_turn_queue[0]['after_turn'] == 1
    w.command('start_turn', player='P2', extra=True)
    assert w.turn_state['extra'] is True
    assert w.players['P2'].normal_turns == 0


def test_fangquan_declined_at_turn_end_leaves_no_extra_turn():
    w = game(LIUSHAN_P1, phase='PLAY')
    give(w, '桃', 'P1')
    w.command('activate_skill', player='P1', skill=FANGQUAN)
    w.command('start_phase', phase='DISCARD')
    w.command('end_phase')
    w.command('end_turn', skill_choices={'P1:' + FANGQUAN: [False]})
    assert w.extra_turn_queue == []
    assert w.turn_state['actor'] is None


def test_zhijian_places_equipment_then_draws_two():
    w = game(ZHANGZHAO, phase='PLAY')
    weapon = give(w, '青龙偃月刀', 'P1')
    before = len(w.cards_in('P1', '手牌'))
    w.command('activate_skill', player='P1', skill=ZHIJIAN, cards=[weapon], target='P2')
    assert w.players['P2'].equipment_slots['weapon'] == weapon
    assert w.locate(weapon) == ('EQUIPMENT', 'P2', None)
    assert len(w.cards_in('P1', '手牌')) == before - 1 + 2


def test_zhijian_accepts_armour_but_never_replaces_existing_equipment():
    w = game(ZHANGZHAO, phase='PLAY')
    armour = give(w, '八卦阵', 'P1')
    w.command('activate_skill', player='P1', skill=ZHIJIAN, cards=[armour], target='P2')
    assert w.players['P2'].equipment_slots['armor'] == armour

    occupied = game(ZHANGZHAO, phase='PLAY')
    old = give(occupied, '青龙偃月刀', 'P2')
    occupied.command('equip', player='P2', uid=old)
    new = give(occupied, '雌雄双股剑', 'P1')
    with pytest.raises(RuleError):
        occupied.command('activate_skill', player='P1', skill=ZHIJIAN, cards=[new], target='P2')
    assert occupied.players['P2'].equipment_slots['weapon'] == old


def test_zhijian_rejects_non_equipment_and_own_slot():
    w = game(ZHANGZHAO, phase='PLAY')
    peach = give(w, '桃', 'P1')
    with pytest.raises(RuleError):
        w.command('activate_skill', player='P1', skill=ZHIJIAN, cards=[peach], target='P2')
    weapon = give(w, '青龙偃月刀', 'P1')
    with pytest.raises(RuleError):
        w.command('activate_skill', player='P1', skill=ZHIJIAN, cards=[weapon], target='P1')


def test_guzheng_returns_one_hand_card_and_takes_the_rest():
    w = game(GUZHENG, phase=None)
    for _ in range(6):
        give(w, '桃', 'P1')
    w.command('start_phase', phase='DISCARD')
    discarded = w.cards_in('P1', '手牌')[:2]
    w.command('move_cards', uids=discarded, zone='DISCARD_PILE', reason='discard', actor='P1')
    w.command('end_phase', skill_choices={'P3:' + GUZHENG_SKILL: [
        {'activate': True}, discarded[0]]})
    assert discarded[0] in w.cards_in('P1', '手牌')
    assert discarded[1] in w.cards_in('P3', '手牌')


def test_guzheng_can_be_declined_and_needs_an_actual_discard():
    w = game(GUZHENG, phase=None)
    for _ in range(6):
        give(w, '桃', 'P1')
    w.command('start_phase', phase='DISCARD')
    discarded = w.cards_in('P1', '手牌')[:2]
    w.command('move_cards', uids=discarded, zone='DISCARD_PILE', reason='discard', actor='P1')
    w.command('end_phase', skill_choices={'P3:' + GUZHENG_SKILL: [False]})
    assert w.cards_in('P3', '手牌') == []
    assert all(u in w.zones[('DISCARD_PILE', None, None)] for u in discarded)

    empty = game(GUZHENG, phase=None)
    empty.command('start_phase', phase='DISCARD')
    empty.command('end_phase', skill_choices={})  # nothing discarded -> no trigger


def test_beige_red_makes_the_damaged_character_draw_two():
    w = game(CAIWENJI)
    slash = give(w, '杀', 'P1')
    red = give(w, '桃', 'P3', suit='heart')
    before = len(w.cards_in('P2', '手牌'))
    hp = w.players['P2'].hp
    w.command('use_card', player='P1', uid=slash, targets=['P2'])
    window = open_windows(w)[0]
    w.command('respond', window_id=window.window_id, uid=None,
              skill_choices={'P3:' + BEIGE: [{'activate': True, 'cards': [red]}]})
    assert w.players['P2'].hp == hp - 1
    assert len(w.cards_in('P2', '手牌')) == before + 2
    assert red in w.zones[('DISCARD_PILE', None, None)]


def test_beige_black_turns_into_a_slash_after_the_original_use():
    w = game(CAIWENJI)
    slash = give(w, '杀', 'P1')
    black = give(w, '杀', 'P3', suit='spade')
    hp = w.players['P2'].hp
    w.command('use_card', player='P1', uid=slash, targets=['P2'])
    window = open_windows(w)[0]
    w.command('respond', window_id=window.window_id, uid=None,
              skill_choices={'P3:' + BEIGE: [{'activate': True, 'cards': [black]}]})
    assert w.players['P2'].hp == hp - 1
    second = [e for e in w.events if e.event_type == 'CARD_USE' and e.skill == BEIGE]
    assert len(second) == 1 and second[0].source == 'P3'
    assert second[0].payload['name'] == '杀'
    pass_windows(w)
    assert w.players['P2'].hp == hp - 2


def test_beige_is_limited_to_one_activation_per_turn():
    w = game(CAIWENJI)
    red = give(w, '杀', 'P3', suit='heart')
    give(w, '杀', 'P3', suit='diamond')
    view = {'name': '杀', 'category': '基本牌', 'color': 'red', 'suit': 'spade', 'rank': 7}
    w.command('damage', source='P1', target='P2', amount=1, card_view=view,
              skill_choices={'P3:' + BEIGE: [{'activate': True, 'cards': [red]}]})
    quota = ('P3', BEIGE, 'trigger', 'turn', w.turn_state['number'])
    assert w.usage_counter.get(quota) == 1
    # A second slash damage in the same turn must not ask for another discard.
    w.command('damage', source='P1', target='P2', amount=1, card_view=view, skill_choices={})
    assert w.usage_counter.get(quota) == 1


def test_beige_black_rejects_an_unreachable_damaged_character():
    w = game(['标/主/刘备', '标/虎/张飞', '标/虎/赵云', '神话/山/蔡文姬'])
    slash = give(w, '杀', 'P1')
    black = give(w, '杀', 'P4', suit='spade')
    w.command('use_card', player='P1', uid=slash, targets=['P2'])
    window = open_windows(w)[0]
    with pytest.raises(RuleError):
        w.command('respond', window_id=window.window_id, uid=None,
                  skill_choices={'P4:' + BEIGE: [{'activate': True, 'cards': [black]}]})


def test_duanchang_blocks_peach_for_the_killer_only():
    w = game(CAIWENJI)
    give(w, '桃', 'P1')
    w.command('damage', source='P1', target='P3', amount=3)
    w.command('resolve_dying', player='P3', rescue_exhausted=True)
    assert w.players['P3'].alive is False
    assert w.card_operation_allowed('P1', {'name': '桃', 'color': 'red'}, 'USE') is False
    assert w.card_operation_allowed('P1', {'name': '酒', 'color': 'spade'}, 'USE') is True
    assert w.card_operation_allowed('P2', {'name': '桃', 'color': 'red'}, 'USE') is True


def test_batch_three_replays_to_the_same_state():
    w = game(LIUSHAN_P1, phase='PLAY')
    peach = give(w, '桃', 'P1')
    w.command('activate_skill', player='P1', skill=FANGQUAN)
    w.command('start_phase', phase='DISCARD')
    w.command('end_phase')
    w.command('end_turn', skill_choices={'P1:' + FANGQUAN: [
        {'activate': True, 'cards': [peach], 'target': 'P2'}]})
    assert w.replay().digest() == w.digest()
