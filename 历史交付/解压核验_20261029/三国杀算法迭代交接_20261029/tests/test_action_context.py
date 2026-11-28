import copy
import json
import unittest
from decision_engine.world_agent import packet, WorldModelAgent
from decision_engine.model_policy import AIConfig, ChatProvider
from world_model.action_context import action_facts
from decision_engine.context_projection import expand_rule_facts
from scripts.benchmark_world_models import base, give, pick, clear
import test_reactive_skill_primitives as reactive


class ActionContextTests(unittest.TestCase):
    def test_friendly_attack_and_same_name_identity(self):
        w = base(); slash = give(w, '雷杀')
        action = pick(w, 'P1', 'USE_CARD', uid=slash, targets=['P4'])
        before = w.digest()
        data = packet(w.observe('P1'), [action])
        facts = expand_rule_facts(data,data['legal_candidates'][0])
        self.assertEqual(facts['targets'][0]['relation'], 'TEAMMATE')
        self.assertEqual(facts['selected_name'], '雷杀')
        self.assertEqual(facts['living_chained_players'], [])
        self.assertEqual(facts['effect_status'], 'NOT_RESOLVED')
        self.assertEqual(w.digest(), before)

    def test_lightning_target_matches_action_not_reason(self):
        w = base(); card = give(w, '闪电')
        a = pick(w, 'P1', 'USE_CARD', uid=card, targets=['P1'])
        provider = ChatProvider(AIConfig(base_url='https://api.deepseek.com/v1', api_key='test', max_calls=1),
            lambda p: {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(
                {'candidate_id':'A000','reason_short':'给P3装闪电'})}}]})
        agent = WorldModelAgent(provider)
        self.assertEqual(agent.choose(w.observe('P1'), [a]), a)
        self.assertEqual(agent.last_result['action_id'], a['action_id'])
        self.assertEqual(agent.last_result['selected_rule_facts']['targets'][0]['player_id'], 'P1')

    def test_tengjia_rule_and_visible_equipment_reference(self):
        w = base(); armor = give(w, '藤甲', 'P2'); w.command('equip', player='P2', uid=armor)
        slash = give(w, '杀'); a = pick(w, 'P1', 'USE_CARD', uid=slash, targets=['P2'])
        data = packet(w.observe('P1'), [a])
        facts = expand_rule_facts(data,data['legal_candidates'][0])
        self.assertIn('藤甲', facts['card_rule_references'])
        contract = next(r['contract'] for r in data['card_rules'] if r['name']=='藤甲')
        self.assertEqual(contract['equipped_branches'][0]['op'],'PREVENT_NORMAL_SLASH_AND_TWO_ASSAULTS_FIRE_DAMAGE_PLUS_ONE')

    def test_bagua_leiji_explicit_zero_card_selection_cost(self):
        helper = reactive.ReactivePrimitiveTests(); w = helper.game(); helper.bagua_response(w)
        obs = w.observe('P2')
        a = pick(w, 'P2', 'CHOOSE', answer={'activate':True,'target':'P1'})
        f = action_facts(obs, a)
        self.assertEqual(f['skill_name'], '雷击')
        self.assertEqual(f['timing'], 'CARD_USING')
        self.assertEqual(f['card_selection_costs'], [None])
        self.assertFalse(f['requires_card_selection'])
        self.assertEqual(f['selected_cards'], [])
        self.assertEqual(f['targets'][0]['relation'], 'ENEMY')
        self.assertEqual(obs['current_event']['data']['card_view']['name'], '闪')

    def test_guidao_black_material_is_visible_and_cost_is_distinct(self):
        helper = reactive.ReactivePrimitiveTests(); w = helper.game(); black = give(w, '杀', 'P2', suit='spade')
        helper.trigger(w, suit='heart')
        obs = w.observe('P2')
        a = pick(w, 'P2', 'CHOOSE', answer={'activate':True,'cards':[black]})
        f = action_facts(obs,a)
        self.assertEqual(f['skill_name'], '鬼道')
        self.assertTrue(f['requires_card_selection'])
        self.assertEqual(f['selected_cards'][0]['card']['color'], 'black')
        self.assertEqual(f['selected_cards'][0]['card']['suit'], 'spade')
        self.assertEqual(f['card_selection_costs'][0]['color'], 'black')

    def test_hidden_material_never_looked_up_and_swap_refreshes(self):
        w = base(); hidden = give(w, '桃','P2'); slash = give(w,'杀')
        obs = w.observe('P1')
        action = pick(w,'P1','USE_CARD',uid=slash,targets=['P2'])
        before = action_facts(obs,action)
        self.assertNotIn(hidden,json.dumps(before))
        forged = copy.deepcopy(action); forged['parameters']['uid']={'hidden_hand':{'owner':'P2','index':0}}
        self.assertEqual(action_facts(obs,forged)['selected_cards'][0]['attributes'],'UNKNOWN')
        w.command('swap_seats',a='P2',b='P4')
        current = w.observe('P1'); after = action_facts(current,action)
        self.assertEqual(after['targets'][0]['seat'],4)
        self.assertEqual(after['targets'][0]['relation'],'ENEMY')
        self.assertEqual(current['turn_order']['next_actor'],'P4')
        self.assertEqual(current['distances']['P1']['P2'],w.distance('P1','P2'))
        self.assertEqual(current['public_history'][-1]['data']['after'],w.seat_order)
