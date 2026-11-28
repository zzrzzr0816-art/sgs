"""神话/林 第五批（孟获、贾诩、鲁肃）运行时回归。"""
import pytest

from test_agent_api import give
from 世界模型 import RuleError
from 世界模型.core import GameWorld

MENGHUO = ['神话/林/孟获', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
MENGHUO_P2 = ['标/主/刘备', '神话/林/孟获', '标/虎/赵云', '标/主/孙权']
JIAXU = ['神话/林/贾诩', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
JIAXU_P2 = ['标/主/刘备', '神话/林/贾诩', '标/虎/赵云', '标/主/孙权']
LUSU = ['神话/林/鲁肃', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']

HUOSHOU = 'myth.孟获.skill_1'
ZAIQI = 'myth.孟获.skill_2'
WANSHA = 'myth.贾诩.skill_1'
LUANWU = 'myth.贾诩.skill_2'
WEIMU = 'myth.贾诩.skill_3'
HAOSHI = 'myth.鲁肃.skill_1'
DIMENG = 'myth.鲁肃.skill_2'


def QUIET(w):
    return {p + ':' + sid: [False] * 100 for p, sid in w.standard_runtime.installed}


def world(ids, turn='P1', phase='PLAY', extra=None):
    """A started turn with every hand returned to the deck for controlled deals."""
    w = GameWorld(ids, seed=17)
    choices = QUIET(w)
    if extra:
        choices.update(extra)
    w.command('start_match', skill_choices=choices)
    w.command('start_turn', player=turn)
    if phase:
        w.command('start_phase', phase=phase, skill_choices=choices)
    for pid in w.players:
        w.command('move_cards', uids=list(w.cards_in(pid, '手牌')), zone='DRAW_PILE',
                  skill_choices=QUIET(w))
    return w


def jiaxu_world(ids=JIAXU, turn='P1', phase='PLAY', target='P3', extra=None):
    choices = {turn + ':' + WANSHA: [target] * 20}
    if extra:
        choices.update(extra)
    return world(ids, turn=turn, phase=phase, extra=choices)


def take(w, pid, rank=None, name=None, suit=None, color=None):
    uid = next(uid for uid, card in w.cards.items()
               if w.locate(uid)[0] == 'DRAW_PILE'
               and (rank is None or card.printed_rank == rank)
               and (name is None or card.printed_name == name)
               and (suit is None or card.printed_suit == suit)
               and (color is None or w.effective(uid, 'color', pid) == color))
    w.command('move_cards', uids=[uid], zone='HAND', owner=pid, skill_choices=QUIET(w))
    return uid


def settle(w, choices=None):
    """Close windows and continuations; ``choices`` may be a per-command factory."""
    for _ in range(60):
        supplied = choices(None) if callable(choices) else (choices or QUIET(w))
        window = next((r for r in w.response_windows if r.result is None), None)
        if window is not None:
            supplied = choices(window) if callable(choices) else (choices or QUIET(w))
            w.command('respond', window_id=window.window_id, uid=None, skill_choices=supplied)
            continue
        ready = [k for k, p in w.pending_uses.items() if w.continuation_ready(p)]
        if ready:
            w.command('resume_use', use_id=ready[0], skill_choices=supplied)
            continue
        skill = next((k for k, p in w.pending_skills.items() if w.continuation_ready(p)), None)
        if skill is not None:
            w.command('resume_skill', event_id=skill, skill_choices=supplied)
            continue
        return
    raise AssertionError('Settlement did not finish')


def test_batch_five_installs_reviewed_programs():
    w = world(MENGHUO, phase=None)
    assert w.standard_runtime.installed[('P1', HUOSHOU)]['program']['queries'] == [
        {'property': 'card_effect_immune', 'value': ['南蛮入侵']}]
    assert w.standard_runtime.installed[('P1', ZAIQI)]['program']['stage'] == 'PHASE_START_DRAW'
    jiaxu = jiaxu_world(phase=None)
    assert jiaxu.standard_runtime.installed[('P1', WANSHA)]['program']['queries'][0]['property'] == \
        'turn_card_use_prohibited'
    assert jiaxu.standard_runtime.installed[('P1', LUANWU)]['program']['limited'] is True
    weimu = next(s for s in jiaxu.templates['神话/林/贾诩']['skills'] if s['skill_id'] == WEIMU)
    assert weimu['kernel_constraints'] == {'black_trick_target_prohibited': True}
    lusu = world(LUSU, phase=None)
    assert lusu.standard_runtime.installed[('P1', DIMENG)]['program']['condition'] == {'op': 'DIMENG_LEGAL'}


# ---------------------------------------------------------------- 祸首

def test_huoshou_makes_nanman_ineffective_but_still_a_target():
    w = world(MENGHUO_P2)
    nanman = take(w, 'P1', name='南蛮入侵')
    w.command('use_card', player='P1', uid=nanman, targets=[], skill_choices=QUIET(w))
    settle(w)
    responders = [r.responder for r in w.response_windows if r.requested_response == '杀']
    # 孟获 never receives the 杀 response window: the effect is void on him.
    assert 'P2' not in responders
    assert {'P3', 'P4'} <= set(responders)
    assert w.players['P2'].hp == w.players['P2'].max_hp
    prevented = [e for e in w.events if e.event_type == 'CARD_USE'
                 and e.payload.get('effect_immune_targets') == ['P2']]
    assert prevented


def test_huoshou_discards_one_hand_card_to_add_one_damage():
    w = world(MENGHUO_P2)
    cost = take(w, 'P2', name='杀')
    second = take(w, 'P2', name='杀')
    nanman = take(w, 'P1', name='南蛮入侵')

    def answers(window):
        # Each command carries its own choice queue, so the paid card is chosen
        # by the response window that is about to resolve that damage.
        if window is not None and window.requested_response == '杀':
            paid = cost if window.responder == 'P3' else second
            return {'P2:' + HUOSHOU: [{'activate': True, 'cards': [paid]}]}
        return QUIET(w)

    w.command('use_card', player='P1', uid=nanman, targets=[], skill_choices=QUIET(w))
    settle(w, answers)
    # Both other players decline to play 杀, so each takes the boosted damage.
    assert w.players['P3'].hp == w.players['P3'].max_hp - 2
    assert w.players['P4'].hp == w.players['P4'].max_hp - 2
    assert w.locate(cost)[0] == 'DISCARD_PILE'
    assert w.locate(second)[0] == 'DISCARD_PILE'


def test_huoshou_boost_is_optional_and_needs_a_hand_card():
    w = world(MENGHUO_P2)
    nanman = take(w, 'P1', name='南蛮入侵')
    w.command('use_card', player='P1', uid=nanman, targets=[],
              skill_choices={'P2:' + HUOSHOU: [{'activate': False}] * 4})
    settle(w, {'P2:' + HUOSHOU: [{'activate': False}] * 4})
    assert w.players['P3'].hp == w.players['P3'].max_hp - 1


def test_huoshou_ignores_damage_from_other_cards():
    w = world(MENGHUO_P2)
    card = take(w, 'P1', name='决斗')
    w.command('damage', source='P1', target='P3', amount=1,
              card_view=w.card_view(card, 'P1'), skill_choices=QUIET(w))
    assert w.players['P3'].hp == w.players['P3'].max_hp - 1
    assert not [e for e in w.events if e.payload.get('damage_bonus_sources')]


# ---------------------------------------------------------------- 再起

def test_zaiqi_reveals_x_plus_one_and_gains_one_colour():
    w = world(MENGHUO, phase=None)
    top = list(w.zones[('DRAW_PILE', None, None)][:3])
    w.command('start_phase', phase='DRAW',
              skill_choices={'P1:' + ZAIQI: [{'activate': True}, 'red']})
    # x is zero before the first activation, so exactly one card is revealed.
    revealed = [e.payload['cards'] for e in w.events if e.event_type == 'CARD_REVEAL']
    assert revealed == [[top[0]]]
    assert len(w.cards_in('P1', '手牌')) == 1
    assert w.players['P1'].character.skill_state[ZAIQI]['count'] == 1
    assert not [e for e in w.events
                if e.event_type == 'DRAW' and e.payload['reason'] == 'phase_draw']


def test_zaiqi_second_activation_reveals_two_and_discards_the_other_colour():
    w = world(MENGHUO, phase=None)
    w.players['P1'].character.skill_state[ZAIQI] = {'count': 1}
    top = list(w.zones[('DRAW_PILE', None, None)][:4])
    w.command('start_phase', phase='DRAW',
              skill_choices={'P1:' + ZAIQI: [{'activate': True}, 'black']})
    revealed = next(e.payload['cards'] for e in w.events if e.event_type == 'CARD_REVEAL')
    assert len(revealed) == 2
    gained = [uid for uid in revealed if w.effective(uid, 'color', 'P1') == 'black']
    other = [uid for uid in revealed if uid not in gained]
    for uid in gained:
        assert w.locate(uid)[0] == 'HAND'
    for uid in other:
        assert w.locate(uid)[0] == 'DISCARD_PILE'
    assert w.players['P1'].character.skill_state[ZAIQI]['count'] == 2


def test_zaiqi_declining_keeps_the_normal_draw():
    w = world(MENGHUO, phase=None)
    w.command('start_phase', phase='DRAW', skill_choices={'P1:' + ZAIQI: [{'activate': False}]})
    assert [e.payload['count'] for e in w.events
            if e.event_type == 'DRAW' and e.payload['reason'] == 'phase_draw'] == [1]
    assert w.players['P1'].character.skill_state.get(ZAIQI, {}).get('count') is None


def test_zaiqi_stops_after_seven_activations():
    w = world(MENGHUO, phase=None)
    w.players['P1'].character.skill_state[ZAIQI] = {'count': 7}
    legal = [a for a in w.legal_actions('P1') if a['operation'] == 'activate_skill']
    assert not [a for a in legal if a['parameters'].get('skill') == ZAIQI]


# ---------------------------------------------------------------- 完杀

def test_wansha_forbids_other_players_using_peach_during_the_turn():
    w = jiaxu_world()
    peach = take(w, 'P2', name='桃')
    wine = take(w, 'P3', name='酒')
    w.command('damage', source='P1', target='P3', amount=3, skill_choices=QUIET(w))
    assert w.players['P3'].hp == 0
    with pytest.raises(RuleError):
        w.command('rescue', actor='P2', target='P3', uid=peach, skill_choices=QUIET(w))
    # The dying player may still rescue itself.
    w.command('rescue', actor='P3', target='P3', uid=wine, skill_choices=QUIET(w))
    assert w.players['P3'].hp == 1


def test_wansha_does_not_restrict_other_turns():
    w = jiaxu_world(ids=JIAXU_P2, turn='P1', target='P3')
    assert w.turn_state['actor'] == 'P1'
    assert w.turn_card_use_prohibited('P4', {'name': '桃'}, 'USE') is False


def test_wansha_takes_one_hp_then_returns_it_at_phase_end():
    w = jiaxu_world()
    assert w.players['P3'].hp == w.players['P3'].max_hp - 1
    w.command('end_phase')
    assert w.players['P3'].hp == w.players['P3'].max_hp


def test_wansha_skips_when_nobody_is_above_one_hp():
    w = jiaxu_world(phase=None)
    for pid in ('P1', 'P2', 'P3', 'P4'):
        w.players[pid].hp = 1
    w.command('start_phase', phase='PLAY', skill_choices=QUIET(w))
    assert WANSHA not in w.players['P1'].character.skill_state


# ---------------------------------------------------------------- 乱武

def test_luanwu_gains_a_slash_and_makes_everyone_choose():
    w = jiaxu_world()
    w.command('activate_skill', player='P1', skill=LUANWU,
              skill_choices={'P2:' + LUANWU: [{'mode': 'lose_hp'}],
                             'P3:' + LUANWU: [{'mode': 'lose_hp'}],
                             'P4:' + LUANWU: [{'mode': 'lose_hp'}]})
    gained = [e.payload['cards'] for e in w.events
              if e.event_type == 'CARD_MOVE' and e.payload.get('reason') == 'skill_gain']
    assert len(gained) == 1 and len(gained[0]) == 1
    assert w.cards[gained[0][0]].printed_name == '杀'
    assert w.players['P2'].hp == w.players['P2'].max_hp - 1
    assert w.players['P4'].hp == w.players['P4'].max_hp - 1
    done = w.players['P1'].character.skill_state[LUANWU]['done']
    assert [row['player'] for row in done] == ['P2', 'P3', 'P4']
    assert {row['mode'] for row in done} == {'lose_hp'}


def test_luanwu_slash_branch_resumes_after_the_response_window():
    w = jiaxu_world()
    slash = take(w, 'P2', name='杀')
    w.command('activate_skill', player='P1', skill=LUANWU,
              skill_choices={'P2:' + LUANWU: [{'mode': 'slash', 'card': slash, 'targets': ['P3']}],
                             'P3:' + LUANWU: [{'mode': 'lose_hp'}] * 3,
                             'P4:' + LUANWU: [{'mode': 'lose_hp'}] * 3})
    # The slash is still waiting for 赵云's 闪; the remaining queue resumes later.
    assert w.players['P1'].character.skill_state[LUANWU]['queue'] == ['P3', 'P4']
    settle(w, {'P3:' + LUANWU: [{'mode': 'lose_hp'}] * 3,
               'P4:' + LUANWU: [{'mode': 'lose_hp'}] * 3})
    assert w.locate(slash)[0] == 'DISCARD_PILE'
    done = w.players['P1'].character.skill_state[LUANWU]['done']
    assert done[0]['mode'] == 'slash' and done[0]['player'] == 'P2'
    assert 'queue' not in w.players['P1'].character.skill_state[LUANWU]


def test_luanwu_is_a_match_limited_skill():
    w = jiaxu_world()
    w.command('activate_skill', player='P1', skill=LUANWU,
              skill_choices={'P2:' + LUANWU: [{'mode': 'lose_hp'}],
                             'P3:' + LUANWU: [{'mode': 'lose_hp'}],
                             'P4:' + LUANWU: [{'mode': 'lose_hp'}]})
    legal = [a for a in w.legal_actions('P1') if a['operation'] == 'activate_skill']
    assert not [a for a in legal if a['parameters'].get('skill') == LUANWU]


# ---------------------------------------------------------------- 帷幕

def test_weimu_blocks_black_tricks_but_not_red_ones():
    w = world(JIAXU_P2)
    black = take(w, 'P1', name='过河拆桥', color='black')
    red = take(w, 'P1', name='过河拆桥', color='red')
    assert w.validate_target('P1', 'P2', black) is False
    assert w.validate_target('P1', 'P2', red) is True
    assert w.validate_target('P1', 'P3', black) is True


def test_weimu_does_not_block_black_slash():
    w = world(JIAXU_P2)
    slash = take(w, 'P1', name='杀', color='black')
    assert w.validate_target('P1', 'P2', slash) is True


# ---------------------------------------------------------------- 好施

def test_haoshi_draws_two_without_giving_when_hand_is_small():
    w = world(LUSU, phase=None)
    w.command('start_phase', phase='DRAW', skill_choices={'P1:' + HAOSHI: [{'activate': True}]})
    draws = [e.payload['count'] for e in w.events
             if e.event_type == 'DRAW' and e.payload['reason'] in ('haoshi_extra', 'phase_draw')]
    assert draws == [2, 1]
    assert not [e for e in w.events
                if e.event_type == 'CARD_MOVE' and e.payload.get('reason') == 'haoshi_give']


def test_haoshi_gives_half_the_hand_to_the_poorest_player():
    w = world(LUSU, phase=None)
    pile = list(w.zones[('DRAW_PILE', None, None)])
    w.command('move_cards', uids=pile[:4], zone='HAND', owner='P1', skill_choices=QUIET(w))
    w.command('start_phase', phase='DRAW',
              skill_choices={'P1:' + HAOSHI: [{'activate': True}, 'P2', pile[4], pile[5], pile[0]]})
    # 4 + 2 + 1 = 7 hand cards; half rounded down is three.
    assert len(w.cards_in('P1', '手牌')) == 4
    assert len(w.cards_in('P2', '手牌')) == 3


def test_haoshi_picks_between_tied_poorest_players():
    w = world(LUSU, phase=None)
    pile = list(w.zones[('DRAW_PILE', None, None)])
    w.command('move_cards', uids=pile[:4], zone='HAND', owner='P1', skill_choices=QUIET(w))
    w.command('start_phase', phase='DRAW',
              skill_choices={'P1:' + HAOSHI: [{'activate': True}, 'P3', pile[4], pile[5], pile[0]]})
    assert len(w.cards_in('P3', '手牌')) == 3
    assert not w.cards_in('P2', '手牌')


# ---------------------------------------------------------------- 缔盟

def test_dimeng_swaps_hands_and_discards_the_difference():
    w = world(LUSU)
    pile = list(w.zones[('DRAW_PILE', None, None)])
    w.command('move_cards', uids=pile[:3], zone='HAND', owner='P1', skill_choices=QUIET(w))
    w.command('move_cards', uids=pile[3:5], zone='HAND', owner='P2', skill_choices=QUIET(w))
    w.command('activate_skill', player='P1', skill=DIMENG, target=['P2', 'P3'],
              skill_choices={'P1:' + DIMENG: [pile[0], pile[1]]})
    assert not w.cards_in('P2', '手牌')
    assert len(w.cards_in('P3', '手牌')) == 2
    assert len(w.cards_in('P1', '手牌')) == 1
    assert len([e for e in w.events
                if e.event_type == 'CARD_MOVE' and e.payload.get('reason') == 'dimeng_cost']) == 2


def test_dimeng_requires_enough_cards_to_pay_the_difference():
    w = world(LUSU)
    pile = list(w.zones[('DRAW_PILE', None, None)])
    w.command('move_cards', uids=pile[:1], zone='HAND', owner='P1', skill_choices=QUIET(w))
    w.command('move_cards', uids=pile[1:4], zone='HAND', owner='P2', skill_choices=QUIET(w))
    legal = [a for a in w.legal_actions('P1') if a['operation'] == 'activate_skill'
             and a['parameters'].get('skill') == DIMENG]
    # 手牌差 3 的目标组合无法支付，不应出现在合法动作里；差值 0 的组合仍合法。
    assert [a['parameters']['target'] for a in legal] == [['P3', 'P4']]
    with pytest.raises(RuleError):
        w.command('activate_skill', player='P1', skill=DIMENG, target=['P2', 'P3'],
                  skill_choices=QUIET(w))


def test_dimeng_is_limited_once_per_phase():
    w = world(LUSU)
    pile = list(w.zones[('DRAW_PILE', None, None)])
    w.command('move_cards', uids=pile[:3], zone='HAND', owner='P1', skill_choices=QUIET(w))
    w.command('activate_skill', player='P1', skill=DIMENG, target=['P2', 'P3'],
              skill_choices={'P1:' + DIMENG: [pile[0], pile[1]]})
    legal = [a for a in w.legal_actions('P1') if a['operation'] == 'activate_skill'
             and a['parameters'].get('skill') == DIMENG]
    assert not legal


def test_batch_five_replay_is_deterministic():
    w = jiaxu_world()
    w.command('activate_skill', player='P1', skill=LUANWU,
              skill_choices={'P2:' + LUANWU: [{'mode': 'lose_hp'}],
                             'P3:' + LUANWU: [{'mode': 'lose_hp'}],
                             'P4:' + LUANWU: [{'mode': 'lose_hp'}]})
    assert w.replay().digest() == w.digest()
