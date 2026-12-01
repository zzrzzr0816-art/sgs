# -*- coding: utf-8 -*-
"""ltk 策略单测：牌堆信念、出牌/响应/弃牌选择、技能委派。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from 算法包.ltk_policy import Policy, View  # noqa: E402


def make_state(hand=None, hand_count=None, seat=1, enemy_hp=None, enemy_hand=4):
    enemy_hp = enemy_hp or {2: 2, 3: 4}
    players = [
        {'seat': 1, 'player_id': 1, 'team': 0, 'hp': 4, 'max_hp': 4, 'alive': True,
         'hand': hand or [], 'hand_count': hand_count or len(hand or []), 'equipment': [], 'judge': []},
        {'seat': 2, 'player_id': 2, 'team': 1, 'hp': enemy_hp[2], 'max_hp': 4, 'alive': True,
         'hand_count': enemy_hand},
        {'seat': 3, 'player_id': 3, 'team': 1, 'hp': enemy_hp[3], 'max_hp': 4, 'alive': True,
         'hand_count': 3},
        {'seat': 4, 'player_id': 4, 'team': 0, 'hp': 3, 'max_hp': 4, 'alive': True,
         'hand': [{'id': 90, 'name': '桃', 'suit': 3, 'number': 5}], 'hand_count': 1,
         'equipment': [], 'judge': []},
    ]
    return {'players': players, 'discard_pile': [], 'draw_pile_count': 60,
            'current': {'seat': 1}, 'phase': 'PLAY', 'match': {'started': True}}


class FakeClient:
    def __init__(self, state, legal, command='PlayCard', data=None):
        self.state, self.legal, self.command, self.data = state, legal, command, data
        self.calls = []

    def observe(self, seat):
        return {'state': self.state}

    def legal_actions(self, seat):
        return {'command': self.command, 'actions': self.legal, 'data': self.data, 'pending': True}

    def call(self, method, **params):
        self.calls.append((method, params))
        return {'result': {'ok': True, 'command': self.command, 'kind': 'button', 'button': '1',
                           'reason': 'engine'}}

    def close(self):
        pass


def card(cid, name, suit=1, number=5, sub_type=1):
    return {'id': cid, 'name': name, 'suit': suit, 'number': number, 'sub_type': sub_type}


def legal(action_card, targets=(), tmax=1):
    return {'type': 'PLAY_CARD', 'card_id': action_card['id'], 'card_name': action_card['name'],
            'legal_targets': list(targets), 'target_min': 1 if targets else 0, 'target_max': tmax}


def test_deck_belief_grows_with_hand_count():
    view = View(make_state(), 1)
    low = view.has_prob({'闪'}, 1)
    high = view.has_prob({'闪'}, 6)
    assert 0 <= low < high <= 0.95


def test_attack_prefers_low_hp_enemy():
    hand = [card(1, '杀', number=7)]
    state = make_state(hand=hand, enemy_hp={2: 1, 3: 4})
    client = FakeClient(state, [legal(hand[0], targets=[2, 3])])
    out = Policy().suggest(client, 1)
    assert out['ok'] and out['kind'] == 'card'
    assert out['targets'] == [2], out
    assert '命中率' in out['reason']


def test_no_positive_action_ends_play():
    hand = [card(2, '杀', number=9)]
    state = make_state(hand=hand, enemy_hp={2: 4, 3: 4})
    # 目标手牌极多 -> 命中期望低，应结束出牌
    state['players'][1]['hand_count'] = 12
    client = FakeClient(state, [legal(hand[0], targets=[2])])
    out = Policy().suggest(client, 1)
    assert out['kind'] == 'cancel', out


def test_equipment_gets_played():
    hand = [card(3, '青釭剑', sub_type=2)]
    state = make_state(hand=hand)
    client = FakeClient(state, [legal(hand[0], targets=[])])
    out = Policy().suggest(client, 1)
    assert out['kind'] == 'card', out


def test_response_uses_dodge():
    hand = [card(4, '闪', number=3)]
    state = make_state(hand=hand)
    client = FakeClient(state, [legal(hand[0])], command='AskForResponseCard', data=['jink'])
    out = Policy().suggest(client, 1)
    assert out['kind'] == 'card' and out['card']['name'] == '闪', out


def test_discard_keeps_rescue_card():
    hand = [card(5, '桃'), card(6, '杀'), card(7, '过河拆桥')]
    state = make_state(hand=hand)
    data = ['discard_skill', '#AskForDiscard:::2:2', False,
            {'include_equip': False, 'min_num': 2, 'num': 2, 'pattern': '.', 'skillName': 'phase_discard'}]
    client = FakeClient(state, [legal(hand[0])], command='AskForUseActiveSkill', data=data)
    out = Policy().suggest(client, 1)
    assert out['kind'] == 'discard' and out['count'] == 2, out
    names = [c['name'] for c in out['cards']]
    assert '桃' not in names, names


def test_skill_prompt_delegates_to_engine():
    state = make_state(hand=[card(8, '杀')])
    client = FakeClient(state, [], command='AskForSkillInvoke', data=['buqu'])
    out = Policy().suggest(client, 1)
    assert out['ok'] and out['kind'] == 'button'
    assert client.calls and client.calls[0][0] == 'suggest_action'
    assert '沿用引擎' in out['reason']
