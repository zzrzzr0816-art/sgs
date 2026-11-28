import copy
import unittest

from test_agent_api import game, give, choose
from test_standard_models import tid
from world_model import RuleError
from world_model.agent_api import fork
from decision_engine.play_policy import choose_play, evaluate_play


class PlayPolicyTests(unittest.TestCase):
    def select(self, world):
        return choose_play(world.observe('P1'), world.legal_actions('P1'))

    def test_draw_is_used_before_ordinary_slash_then_replans(self):
        w = game(['标/虎/张飞', '标/虎/赵云', '标/主/孙权', '标/主/刘备'])
        slash = give(w, '杀')
        draw = give(w, '无中生有')
        action, packet = self.select(w)
        self.assertEqual(action['parameters']['uid'], draw)
        self.assertEqual(len(packet['candidates']), len(w.legal_actions('P1')))
        self.assertFalse(packet['guaranteed_profit'])
        w.step(action)
        with self.assertRaises(RuleError):
            w.step(action)
        self.assertIn(slash, w.cards_in('P1', '手牌'))

    def test_healing_precedes_ordinary_attack_and_applies(self):
        w = game(); w.command('lose_hp', target='P1', amount=1)
        peach = give(w, '桃'); give(w, '杀')
        action, _ = self.select(w)
        self.assertEqual(action['parameters']['uid'], peach)
        w.step(action)
        self.assertEqual(w.players['P1'].hp, w.players['P1'].max_hp)
        self.assertEqual(w.digest(), w.replay().digest())

    def test_attack_enemies_not_teammate_and_prioritize_dying_pressure(self):
        w = game(); give(w, '杀'); w.command('lose_hp', target='P2', amount=3)
        action, packet = self.select(w)
        self.assertEqual(action['parameters']['targets'], ['P2'])
        self.assertTrue(any('RESPONSE_OUTCOME' in r['unknowns'] for r in packet['candidates']))

    def test_empty_slot_equipment_is_used(self):
        w = game(); weapon = give(w, '诸葛连弩')
        action, _ = self.select(w)
        self.assertEqual(action['parameters']['uid'], weapon)
        w.step(action); self.assertIn(weapon, w.cards_in('P1', '装备区的牌'))

    def test_same_slot_equipment_does_not_cycle(self):
        w = game(); first = give(w, '八卦阵'); second = give(w, '八卦阵')
        w.step(choose(w, 'P1', 'USE_CARD', uid=first))
        action, packet = self.select(w)
        self.assertEqual(action['type'], 'END_PLAY_PHASE')
        self.assertIn(second, w.cards_in('P1', '手牌'))

    def test_public_armor_prevention_avoids_wasted_slash(self):
        w = game(); give(w, '杀')
        armor = give(w, '藤甲', 'P2')
        w.command('equip', player='P2', uid=armor)
        # Restrict to a complete supplied tactical comparison: this legal target vs end.
        actions = [a for a in w.legal_actions('P1') if a['type'] == 'END_PLAY_PHASE' or
                   a['type'] == 'USE_CARD' and a['parameters']['targets'] == ['P2']]
        action, packet = choose_play(w.observe('P1'), actions)
        self.assertEqual(action['type'], 'END_PLAY_PHASE')
        self.assertTrue(any(t['kind'] == 'PUBLIC_ARMOR_PREVENTION' for r in packet['candidates'] for t in r['terms']))

    def test_chain_accounts_for_team_damage(self):
        w = game(); give(w, '火杀')
        for pid in ('P1', 'P2', 'P4'):
            w.command('set_chained', player=pid, value=True)
        action, packet = self.select(w)
        self.assertEqual(action['type'], 'END_PLAY_PHASE')
        row = next(r for r in packet['candidates'] if r['facts']['selected_name'] == '火杀' and
                   r['facts']['targets'][0]['player_id'] == 'P2')
        self.assertLess(row['score'], 0)

    def test_conversion_preserves_last_dodge_when_alternative_exists(self):
        w = game(['标/虎/赵云', '标/虎/张飞', '标/主/孙权', '标/主/刘备'])
        give(w, '杀'); dodge = give(w, '闪')
        action, packet = self.select(w)
        self.assertEqual(action['type'], 'USE_CARD')
        row = next(r for r in packet['candidates'] if r['type'] == 'USE_SKILL_CARD' and
                   r['facts']['selected_cards'][0]['card']['name'] == '闪')
        self.assertTrue(any(t['kind'] == 'LAST_DODGE_OPPORTUNITY_COST' for t in row['terms']))
        self.assertIn(dodge, w.cards_in('P1', '手牌'))

    def test_exchange_is_not_free_card_profit(self):
        w = game(['标/主/孙权', '标/虎/张飞', '标/虎/赵云', '标/主/刘备'])
        give(w, '闪')
        action, packet = self.select(w)
        self.assertEqual(action['type'], 'END_PLAY_PHASE')
        self.assertTrue(all(r['score'] <= 0 for r in packet['candidates']))

    def test_hp_cost_does_not_borrow_draw_before_dying(self):
        w = game([tid('黄盖'), '标/虎/张飞', '标/虎/赵云', '标/主/刘备'])
        w.command('lose_hp', target='P1', amount=w.players['P1'].hp - 1)
        action, packet = self.select(w)
        self.assertEqual(action['type'], 'END_PLAY_PHASE')
        self.assertLess(next(r['score'] for r in packet['candidates'] if r['type'] == 'ACTIVATE_SKILL'), 0)

    def test_evaluation_is_pure_and_ignores_deck_order(self):
        w = game(); give(w, '杀'); give(w, '火攻')
        before = w.digest(); obs = w.observe('P1'); actions = w.legal_actions('P1')
        original = copy.deepcopy((obs, actions))
        a, packet = choose_play(obs, actions)
        self.assertEqual((obs, actions), original); self.assertEqual(w.digest(), before)
        other = fork(w); other.zones[('DRAW_PILE', None, None)].reverse()
        self.assertEqual((a, packet), self.select(other))
        self.assertTrue(packet['complete_comparison'])
        self.assertTrue(any('REVEALED_SUIT' in r['unknowns'] for r in packet['candidates']))

    def test_stale_candidates_rejected(self):
        w = game(); give(w, '杀'); obs = w.observe('P1'); actions = w.legal_actions('P1')
        obs['revision'] += 1
        with self.assertRaisesRegex(ValueError, 'stale'):
            evaluate_play(obs, actions)

    def test_wine_slash_route_replans_and_never_uses_stale_followup(self):
        w = game(); slash = give(w, '杀'); wine = give(w, '酒')
        w.command('lose_hp', target='P2', amount=2)
        action, packet = self.select(w)
        self.assertEqual(action['parameters']['uid'], wine)
        stale = next(a for a in w.legal_actions('P1') if a['type'] == 'USE_CARD' and a['parameters']['uid'] == slash)
        w.step(action)
        selected, fresh = self.select(w)
        self.assertEqual(selected['parameters']['uid'], slash)
        self.assertEqual(selected['parameters']['targets'], ['P2'])
        self.assertGreater(fresh['revision'], packet['revision'])
        with self.assertRaises(RuleError):
            w.step(stale)
        w.step(selected)

    def test_wine_without_attack_is_not_free_profit(self):
        w = game(); give(w, '酒')
        action, packet = self.select(w)
        self.assertEqual(action['type'], 'END_PLAY_PHASE')
        self.assertLess(next(r['score'] for r in packet['candidates'] if r['facts']['selected_name'] == '酒'), 0)

    def test_hidden_enemy_hand_identity_cannot_change_choice(self):
        w = game(); give(w, '杀'); hidden = give(w, '桃', 'P2')
        other = fork(w)
        replacement = next(uid for uid in other.zones[('DRAW_PILE', None, None)] if other.cards[uid].printed_name == '闪')
        other.zones[('HAND', 'P2', None)].remove(hidden)
        other.zones[('DRAW_PILE', None, None)].remove(replacement)
        other.zones[('HAND', 'P2', None)].append(replacement)
        other.zones[('DRAW_PILE', None, None)].append(hidden)
        self.assertEqual(w.observe('P1'), other.observe('P1'))
        self.assertEqual(self.select(w), self.select(other))

    def test_world_model_receives_values_and_all_legal_candidates(self):
        from decision_engine.world_agent import packet
        w = game(); give(w, '杀'); give(w, '火攻')
        actions = w.legal_actions('P1')
        data = packet(w.observe('P1'), actions)
        value = data['play_value']
        self.assertEqual({r['candidate_id'] for r in value['candidates']}, {f'A{i:03d}' for i in range(len(actions))})
        self.assertTrue(all(r['score'] is not None for r in value['candidates']))
        self.assertFalse(value['guaranteed_profit'])


if __name__ == '__main__':
    unittest.main()
