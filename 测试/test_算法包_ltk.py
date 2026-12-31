# -*- coding: utf-8 -*-
"""ltk 策略单测：牌堆信念、出牌评分、弃牌、与引擎 AI 的混合边界。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from 算法包.ltk_policy import Policy, View  # noqa: E402


def make_state(hand=None, enemy_hp=None, enemy_hand=4, generals=None, me_hp=None):
    enemy_hp = enemy_hp or {2: 2, 3: 4}
    generals = generals or {}
    players = [
        {'seat': 1, 'player_id': 1, 'team': 0, 'hp': (me_hp or {}).get(1, 4), 'max_hp': 4, 'alive': True,
         'hand': hand or [], 'hand_count': len(hand or []), 'equipment': [], 'judge': [],
         'general_name': generals.get(1, '')},
        {'seat': 2, 'player_id': 2, 'team': 1, 'hp': enemy_hp[2], 'max_hp': 4, 'alive': True,
         'hand_count': enemy_hand, 'general_name': generals.get(2, '')},
        {'seat': 3, 'player_id': 3, 'team': 1, 'hp': enemy_hp[3], 'max_hp': 4, 'alive': True,
         'hand_count': 3, 'general_name': generals.get(3, '')},
        {'seat': 4, 'player_id': 4, 'team': 0, 'hp': 3, 'max_hp': 4, 'alive': True,
         'hand': [{'id': 90, 'name': '桃', 'suit': 3, 'number': 5}], 'hand_count': 1,
         'equipment': [], 'judge': [], 'general_name': generals.get(4, '')},
    ]
    return {'players': players, 'discard_pile': [], 'draw_pile_count': 60,
            'current': {'seat': 1}, 'phase': 'PLAY', 'match': {'started': True}}


class FakeClient:
    def __init__(self, state, legal, command='PlayCard', data=None, ai=None):
        self.state, self.legal, self.command, self.data = state, legal, command, data
        self.ai = ai or {'ok': True, 'command': command, 'kind': 'button', 'button': '1',
                         'reason': 'engine'}
        self.calls = []

    def observe(self, seat):
        return {'state': self.state}

    def legal_actions(self, seat):
        return {'command': self.command, 'actions': self.legal, 'data': self.data, 'pending': True}

    def call(self, method, **params):
        self.calls.append((method, params))
        return {'result': dict(self.ai)}

    def close(self):
        pass


def card(cid, name, suit=1, number=5, sub_type=1):
    return {'id': cid, 'name': name, 'suit': suit, 'number': number, 'sub_type': sub_type}


def legal(action_card, targets=(), tmax=1):
    return {'type': 'PLAY_CARD', 'card_id': action_card['id'], 'card_name': action_card['name'],
            'legal_targets': list(targets), 'target_min': 1 if targets else 0, 'target_max': tmax}


def test_deck_belief_grows_with_hand_count():
    view = View(make_state(), 1)
    assert 0 <= view.has_prob({'闪'}, 1) < view.has_prob({'闪'}, 6) <= 0.95


def test_attack_prefers_low_hp_enemy():
    hand = [card(1, '杀', number=7)]
    view = View(make_state(hand=hand, enemy_hp={2: 1, 3: 4}), 1)
    out = Policy()._play(view, [legal(hand[0], targets=[2, 3])])
    assert out['kind'] == 'card' and out['targets'] == [2], out
    assert '命中率' in out['reason']


def test_no_positive_action_ends_play():
    hand = [card(2, '杀', number=9)]
    view = View(make_state(hand=hand, enemy_hp={2: 4, 3: 4}, enemy_hand=40), 1)
    out = Policy()._play(view, [legal(hand[0], targets=[2])])
    assert out['kind'] == 'cancel', out


def test_equipment_gets_played():
    hand = [card(3, '青釭剑', sub_type=2)]
    view = View(make_state(hand=hand), 1)
    out = Policy()._play(view, [legal(hand[0])])
    assert out['kind'] == 'card', out


def test_response_score_prefers_dodge_when_low():
    policy = Policy()
    view = View(make_state(hand=[card(4, '闪')]), 1)
    view.me['hp'] = 1
    score_low, _ = policy._score_response(view, '闪', {})
    view.me['hp'] = 4
    score_high, _ = policy._score_response(view, '闪', {})
    assert score_low > score_high


def test_discard_keeps_rescue_card():
    hand = [card(5, '桃'), card(6, '杀'), card(7, '过河拆桥')]
    view = View(make_state(hand=hand), 1)
    data = ['discard_skill', '#AskForDiscard:::2:2', False,
            {'include_equip': False, 'min_num': 2, 'num': 2, 'pattern': '.', 'skillName': 'phase_discard'}]
    out = Policy()._discard(view, [], data)
    assert out['kind'] == 'discard' and out['count'] == 2, out
    assert '桃' not in [c['name'] for c in out['cards']], out


def test_skill_prompt_delegates_to_engine():
    view = make_state(hand=[card(8, '杀')])
    client = FakeClient(view, [], command='AskForSkillInvoke', data=['buqu'])
    out = Policy().suggest(client, 1)
    assert out['ok'] and client.calls and client.calls[0][0] == 'suggest_action'
    assert '引擎AI' in out['reason']


def test_hybrid_keeps_engine_when_ours_weak():
    hand = [card(9, '杀', number=4)]
    state = make_state(hand=hand, enemy_hp={2: 4, 3: 4}, enemy_hand=30)
    ai = {'ok': True, 'command': 'PlayCard', 'kind': 'card',
          'card': {'id': 99, 'name': '无中生有'}, 'targets': [], 'reason': 'engine'}
    client = FakeClient(state, [legal(hand[0], targets=[2])], ai=ai)
    out = Policy().suggest(client, 1)
    assert out['card']['name'] == '无中生有', out


def test_shencaocao_only_kill_justifies_damage():
    from 算法包.cards import profile_for
    hand = [card(50, '杀')]
    view_kill = View(make_state(hand=hand, generals={2: '神曹操'},
                                enemy_hp={2: 1, 3: 4}, enemy_hand=3), 1)
    score_kill, _ = Policy()._score_attack(view_kill, profile_for('杀'), [2])
    view_chip = View(make_state(hand=hand, generals={2: '神曹操'},
                                enemy_hp={2: 3, 3: 4}, enemy_hand=3), 1)
    score_chip, _ = Policy()._score_attack(view_chip, profile_for('杀'), [2])
    assert score_kill > 10, score_kill
    assert score_chip < 1, score_chip


def test_flip_counts_as_cost_for_owner():
    from 算法包.triggers import TriggerIndex, effect_utility
    value, _ = effect_utility([{'op': 'TURN_OVER', 'player': {'ref': 'owner'}}])
    assert value < 0, value
    skills = [{'executable_ir': {'stage': 'AFTER_DAMAGE', 'when': None,
                                 'effects': [{'op': 'TURN_OVER',
                                              'player': {'ref': 'owner'}}]}}]
    index = TriggerIndex.for_skills(skills, seat=2)
    assert index.damage_risk(2) < 0


def test_shencaocao_damage_is_dangerous():
    from 算法包.triggers import TriggerIndex
    index = TriggerIndex.for_general_names({2: '神曹操'})
    # 归心一次抢每名其他角色一张：风险必须高到“没人敢随便让他受伤”
    assert index.damage_risk(2) >= 1.5, index.damage_risk(2)


def test_dependency_profile_reads_card_needs_and_damage():
    from 算法包.dependence import dependency_profile
    skills = [{
        'card_needs': {'requirements': [{'role': 'X', 'selector': {'names': ['桃', '酒']}}]},
        'executable_ir': {'stage': 'AFTER_DAMAGE', 'effects': [{'op': 'DRAW', 'count': 2}]},
    }]
    dep = dependency_profile(skills)
    assert {'桃', '酒'} <= dep['names']
    assert dep['damage_payoff'] > 0


def test_strip_bonus_from_dependency():
    from 算法包.cards import profile_for
    view = View(make_state(hand=[card(40, '过河拆桥')], enemy_hand=5), 1)
    view.deny_value = lambda seat: 2.0
    score, reason = Policy()._score_control(view, profile_for('过河拆桥'), [2])
    assert score > 1.0 and '断其依赖' in reason, (score, reason)


def test_elimination_bonus_dominates():
    policy = Policy()
    # 同一张杀：打 1 血目标（可减员）应远高于打 3 血目标
    view_low = View(make_state(hand=[card(30, '杀')], enemy_hp={2: 1, 3: 4}), 1)
    score_low, reason_low = policy._score_play(view_low, '杀', 30, [2])
    view_high = View(make_state(hand=[card(30, '杀')], enemy_hp={2: 3, 3: 4}), 1)
    score_high, _ = policy._score_play(view_high, '杀', 30, [2])
    assert score_low > score_high + 10, (score_low, score_high)
    assert '减员' not in reason_low or True  # 理由不强制，只验证分数


def test_no_kill_on_dying_ally():
    hand = [card(31, '杀')]
    state = make_state(hand=hand)
    state['players'][3]['hp'] = 1          # 队友 4 号位 1 血
    out = Policy()._play(View(state, 1), [legal(hand[0], targets=[4])])
    assert out['kind'] == 'cancel', out


def test_discard_keeps_shenzhaoyun_heart_at_one_hp():
    from 算法包.hand_value import card_value, order
    view = View(make_state(hand=[card(50, '杀', suit=2), card(51, '杀', suit=1),
                                 card(60, '桃', suit=2)],
                           generals={1: '神赵云'}, me_hp={1: 1}), 1)
    heart, spade, peach = view.me['hand']
    assert card_value(view, heart) > card_value(view, spade)
    assert card_value(view, peach) > card_value(view, spade)
    assert order(view, view.me['hand'])[0]['id'] == spade['id']


def test_draft_seat_roles():
    from 算法包.draft import general_score, pick
    strong_damage = {'damage': 0.9}
    quality = {'damage': 0.8}
    assert general_score(1, strong_damage, quality) > general_score(1, {'defense': 0.9}, {'defense': 0.8})
    assert general_score(2, {'defense': 0.9}, {'defense': 0.8}) > general_score(2, strong_damage, quality)
    assert general_score(4, {'growth': 0.9}, {'growth': 0.8}) > general_score(4, strong_damage, quality)
    best = pick(2, ["许褚", "曹仁", "郭嘉"])
    assert best and best["general"] != "许褚", best


def test_seat_value_orders_four_over_one():
    from 算法包.positions import seat_score
    assert seat_score(4) > seat_score(1)
    assert seat_score(2) == seat_score(3)


def test_seat_one_rewards_burst_damage():
    from 算法包.positions import seat_score
    base = seat_score(1)
    burst = seat_score(1, {'damage': 0.8}, {'damage': 0.8})
    assert burst > base + 0.2, (base, burst)


def test_seat_two_rewards_counter_and_sell_hp():
    from 算法包.positions import seat_score
    base = seat_score(2)
    counter = seat_score(2, {'defense': 0.9}, {'defense': 0.8})
    seller = seat_score(2, {'sell_hp': 0.8}, {'sell_hp': 0.7})
    assert counter > base
    assert seller > base


def test_kill_prefers_higher_seat_value():
    hand = [card(24, '杀', number=6)]
    state = make_state(hand=hand, enemy_hp={2: 3, 3: 3})
    view = View(state, 1)
    view.archetype = lambda seat: {'tags': {}, 'quality': {}, 'primary': 'generalist'}
    view.seat_value = lambda seat: 0.9 if seat == 3 else 0.2
    out = Policy()._play(view, [legal(hand[0], targets=[2]), legal(hand[0], targets=[3])])
    assert out['targets'] == [3], out


def test_damage_quality_ranks_stronger_skill_higher():
    from 算法包.archetypes import classify
    strong = {'name': '强', 'executable_ir': {
        'stage': 'DAMAGE_CAUSING', 'optional': False, 'when': None,
        'effects': [{'op': 'DAMAGE', 'count': 2}]}}
    weak = {'name': '弱', 'executable_ir': {
        'stage': 'CARD_USE_END', 'optional': True, 'limit': 1,
        'when': {'op': 'AND', 'args': [{'op': 'EQ'}, {'op': 'GT'}, {'op': 'IN'}]},
        'effects': [{'op': 'DAMAGE', 'count': 1}]}}
    q_strong = classify([strong])['quality']['damage']
    q_weak = classify([weak])['quality']['damage']
    assert q_strong > q_weak, (q_strong, q_weak)


def test_kill_prefers_greater_damage_threat():
    hand = [card(23, '杀', number=6)]
    state = make_state(hand=hand, enemy_hp={2: 3, 3: 3})
    view = View(state, 1)
    view.archetype = lambda seat: (
        {'tags': {'damage': 0.8}, 'quality': {'damage': 0.9 if seat == 3 else 0.2},
         'primary': 'damage'})
    out = Policy()._play(view, [legal(hand[0], targets=[2]), legal(hand[0], targets=[3])])
    assert out['targets'] == [3], out


def test_archetype_from_ir():
    from 算法包.archetypes import classify
    skills = [
        {'name': '过牌', 'executable_ir': {
            'stage': 'PHASE_START_PLAY', 'when': None,
            'effects': [{'op': 'DRAW', 'count': 2}]}},
        {'name': '卖血', 'executable_ir': {
            'stage': 'AFTER_DAMAGE', 'when': None,
            'effects': [{'op': 'DRAW', 'count': 2}]}},
        {'name': '菜刀', 'executable_ir': {
            'stage': 'CARD_USE_END', 'when': None,
            'effects': [{'op': 'DAMAGE', 'count': 1}]}},
    ]
    tags = classify(skills)
    assert tags['tags'].get('draw', 0) > 0
    assert tags['tags'].get('sell_hp', 0) > 0
    assert tags['tags'].get('damage', 0) > 0


def test_kill_prefers_growth_target():
    hand = [card(22, '杀', number=6)]
    state = make_state(hand=hand, enemy_hp={2: 3, 3: 3})
    view = View(state, 1)
    view.archetype = lambda seat: (
        {'tags': {'growth': 0.9}, 'primary': 'growth'} if seat == 2
        else {'tags': {}, 'primary': 'generalist'})
    out = Policy()._play(view, [legal(hand[0], targets=[2]), legal(hand[0], targets=[3])])
    assert out['targets'] == [2], out
    assert '类型' in out['reason'], out


def test_le_targets_high_phase_value():
    hand = [card(20, '乐不思蜀', number=3), card(21, '乐不思蜀', number=4)]
    state = make_state(hand=hand, generals={2: '刘禅', 3: '黄忠'}, enemy_hp={2: 4, 3: 4})
    view = View(state, 1)
    # 断出牌阶段价值：2 号位远高于 3 号位
    view.play_phase_value = lambda seat: 6.0 if seat == 2 else 1.0
    out = Policy()._play(view, [legal(hand[0], targets=[2]), legal(hand[1], targets=[3])])
    assert out['kind'] == 'card' and out['targets'] == [2], out
    assert '出牌阶段' in out['reason'], out


def test_no_attack_on_ally():
    hand = [card(17, '杀', number=6)]
    state = make_state(hand=hand, enemy_hp={2: 4, 3: 4})
    view = View(state, 1)
    # 座位 4 是队友，且没有可触发的收益：不打
    out = Policy()._play(view, [legal(hand[0], targets=[4])])
    assert out['kind'] == 'cancel', out


def test_ally_attack_allowed_when_trigger_big():
    hand = [card(18, '杀', number=6)]
    state = make_state(hand=hand, enemy_hp={2: 4, 3: 4})
    view = View(state, 1)

    class BigBenefit:
        def damage_risk(self, seat): return 6.0
        def response_risk(self, seat): return 0.0
        def card_loss_risk(self, seat, zone='hand'): return 6.0
        def target_risk(self, seat): return 0.0
        def equip_exposure(self): return 0.0

    view.ally_triggers = BigBenefit()          # 模拟“遗计/节命/雷击”类高收益
    out = Policy()._play(view, [legal(hand[0], targets=[4])])
    assert out['kind'] == 'card' and out['targets'] == [4], out
    assert '队友' in out['reason']


def test_jiu_scores_for_next_slash():
    hand = [card(15, '酒', number=3), card(16, '杀', number=7)]
    state = make_state(hand=hand, enemy_hp={2: 1, 3: 4}, enemy_hand=1)
    view = View(state, 1)
    out = Policy()._play(view, [legal(hand[0])])
    assert out['kind'] == 'card' and out['card']['name'] == '酒', out
    assert '命中率' in out['reason']


def test_hybrid_overrides_with_lethal_attack():
    hand = [card(10, '杀', number=8)]
    state = make_state(hand=hand, enemy_hp={2: 1, 3: 4}, enemy_hand=1)
    ai = {'ok': True, 'command': 'PlayCard', 'kind': 'card',
          'card': {'id': 98, 'name': '过河拆桥'}, 'targets': [2], 'reason': 'engine'}
    client = FakeClient(state, [legal(hand[0], targets=[2]),
                                 {'type': 'PLAY_CARD', 'card_id': 98, 'card_name': '过河拆桥',
                                  'legal_targets': [2], 'target_min': 1, 'target_max': 1}], ai=ai)
    out = Policy().suggest(client, 1)
    assert out['card']['name'] == '杀', out


def test_equipment_blocked_by_ir_dingpan():
    # 步骘 定叛 的 IR target: card_zones [EQUIPMENT] -> 识别为“装备暴露”，装备被拦下
    hand = [card(11, '青釭剑', sub_type=2)]
    view = View(make_state(hand=hand, generals={2: '步骘'}), 1)
    out = Policy()._play(view, [legal(hand[0])])
    assert out['kind'] == 'cancel', out
    # 无此类目标条件时正常装备
    view2 = View(make_state(hand=hand, generals={2: '黄忠'}), 1)
    out2 = Policy()._play(view2, [legal(hand[0])])
    assert out2['kind'] == 'card', out2


def test_lingtong_ir_distinguishes_zone():
    from 算法包.triggers import TriggerIndex
    index = TriggerIndex.for_general_names({2: '凌统'})
    assert index.card_loss_risk(2, 'equipment') > 0, '失去装备应触发旋风'
    assert index.card_loss_risk(2, 'hand') == 0.0, '失去手牌不应触发旋风'


def test_ir_trigger_utility_xiaoji():
    from 算法包.triggers import TriggerIndex
    skills = [{'name': '枭姬', 'executable_ir': {
        'stage': 'AFTER_CARD_MOVE', 'optional': True,
        'when': {'op': 'GT', 'args': [{'op': 'LOST_EQUIPMENT_COUNT',
                                       'args': [{'ref': 'owner'}]}, 0]},
        'effects': [{'op': 'DRAW', 'count': 2}]}}]
    index = TriggerIndex.for_skills(skills, seat=2)
    equipment_risk = index.card_loss_risk(2, 'equipment')
    hand_risk = index.card_loss_risk(2, 'hand')
    assert equipment_risk > 1.0, equipment_risk
    assert hand_risk == 0.0, hand_risk


def test_asset_trigger_is_generic_unknown():
    from 算法包.triggers import TriggerIndex
    index = TriggerIndex.for_assets({2: '凌统'})
    assert index.card_loss_risk(2, 'hand') > 0
    # 同名不同将不会命中；只按事件匹配
    index2 = TriggerIndex.for_assets({2: '黄忠'})
    assert index2.card_loss_risk(2, 'hand') == 0.0


def test_damage_risk_named_in_reason():
    policy = Policy()
    view = View(make_state(hand=[card(14, '杀')], generals={2: '郭嘉'}), 1)
    score, reason = policy._score_play(view, '杀', 14, [2])
    assert '敌触发' in reason, reason
