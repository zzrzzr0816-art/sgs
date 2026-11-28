import unittest
from tests.test_boundary_resolution import fixture,card,act,entities
from decision_engine.ji_zhangchunhua import GID
from decision_engine.resolution import ResolutionSimulator
from decision_engine.model_policy import visible_information

def ji_fixture():
    s=fixture()
    for p in s['players'].values():p['skill_state']='none_confirmed_fixture'
    p=s['players']['P1'];p.update(general_id=GID,skill_state='user_text_enabled',hp=2,max_hp=4)
    s['hands']['P1']=[card('kill','杀'),card('cost1'),card('cost2')]
    s['hands']['P2']=[card('enemy1'),card('enemy2')]
    return s

class JiTests(unittest.TestCase):
    def test_initial_empty_is_not_hand_loss(self):
        s=ji_fixture();s['hands']['P1']=[];s['players']['P1']['hand_count']=3
        sim=ResolutionSimulator(s)
        self.assertFalse(sim.state['players']['P1']['ji_empty_hand_seen'])

    def test_duel_damage_draw_and_short_costs(self):
        s=ji_fixture();s['hands']['P1']=[card('duel','决斗')]
        sim=ResolutionSimulator(s);act(sim,effective_card_name='决斗',targets=['P2'])
        act(sim,type='activate_skill');self.pay(sim)
        act(sim,type='decline_response')
        self.assertEqual(len(sim.state['hands']['P1']),2)

    def pay(self,sim):
        while sim.state['response_window'].get('skill_choice')=='ji_zch_cost':
            sim.apply(sim.legal_actions(sim.state['response_window']['actor'])[0])

    def test_costs_before_dodge_fixed_x_draw_only_actual_card_damage(self):
        sim=ResolutionSimulator(ji_fixture());before=set(entities(sim))
        act(sim,effective_card_name='杀',targets=['P2'])
        self.assertEqual(sim.state['response_window']['skill_choice'],'ji_zch_offer')
        act(sim,type='activate_skill');self.pay(sim)
        self.assertEqual(sim.state['response_window']['kind'],'slash')
        self.assertEqual(sim.state['hands']['P2'],[])
        self.assertEqual(sim.state['players']['P1']['ji_qingshi_used'],1)
        act(sim,type='decline_response')
        self.assertEqual(len(sim.state['hands']['P1']),2)
        self.assertTrue(sim.state['players']['P1']['ji_empty_hand_seen'])
        self.assertEqual(before,set(entities(sim)))
        self.assertEqual(len(entities(sim)),len(before))

    def test_dodge_and_retaliation_do_not_award_original_use(self):
        s=ji_fixture();s['hands']['P2'] += [card('kept')]
        sim=ResolutionSimulator(s);act(sim,effective_card_name='杀',targets=['P2']);act(sim,type='activate_skill');self.pay(sim)
        act(sim,effective_card_name='闪')
        self.assertEqual(sim.state['hands']['P1'],[])
        self.assertFalse(any(e['timing_id']=='cards_drawn' for e in sim.events))

    def test_actual_leiji_damage_is_not_original_sha_damage(self):
        from decision_engine.boundary_skills import JIAO
        s=ji_fixture();s['players']['P1']['hp']=3
        s['players']['P2'].update(general_id=JIAO,skill_state='user_text_enabled')
        s['deck'][0]['suit']='spade'
        sim=ResolutionSimulator(s);act(sim,effective_card_name='杀',targets=['P2']);act(sim,type='activate_skill');self.pay(sim)
        act(sim,effective_card_name='闪');act(sim,targets=['P1'])
        self.assertEqual(sim.state['players']['P1']['hp'],1)
        self.assertFalse(any(e['timing_id']=='cards_drawn' for e in sim.events))

    def test_incoming_offer_exposes_card_source_and_real_target(self):
        s=ji_fixture();s['current_player']='P2';s['hands']['P2']=[card('attack','杀')]
        sim=ResolutionSimulator(s);act(sim,effective_card_name='杀',targets=['P1'])
        v=visible_information(sim.state,'P1')['response_window']
        self.assertEqual(v['card_name'],'杀');self.assertEqual(v['source'],'P2')
        self.assertEqual(v['qingshi_card_targets'],['P1'])

    def test_fatal_offer_does_not_cancel_used_sha_or_draw_before_death(self):
        s=ji_fixture();s['players']['P1'].update(hp=1,ji_qingjue_used=True)
        s['hands']['P1']=[card('only_flash','闪')];s['hands']['P2']=[card('attack','杀')];s['current_player']='P2'
        sim=ResolutionSimulator(s);act(sim,effective_card_name='杀',targets=['P1']);act(sim,type='activate_skill');self.pay(sim)
        self.assertEqual(sim.state['response_window']['kind'],'slash')
        while sim.state['response_window']['active']:act(sim,type='decline_response')
        self.assertFalse(sim.state['players']['P1']['alive'])
        self.assertFalse(any(e['timing_id']=='cards_drawn' and e['actor']=='P1' for e in sim.events))

    def test_enemy_hand_choices_do_not_leak_and_equipment_cost_available(self):
        s=ji_fixture();s['players']['P2']['equipment']=[card('armor','八卦阵')]
        sim=ResolutionSimulator(s);act(sim,effective_card_name='杀',targets=['P2']);act(sim,type='activate_skill')
        self.pay_one(sim);self.pay_one(sim)
        choices=sim.legal_actions('P1')
        self.assertTrue(any(a.get('subcards')==['armor'] for a in choices))
        self.assertNotIn('enemy1',str(choices));self.assertNotIn('enemy2',str(choices))
        self.assertEqual(visible_information(sim.state,'P1')['response_window']['qingshi_x'],2)

    def pay_one(self,sim):sim.apply(sim.legal_actions('P1')[0])

    def test_qingjue_once_and_skips_only_next_normal_draw(self):
        s=ji_fixture();s['players']['P1']['hp']=1;sim=ResolutionSimulator(s)
        sim.inject_effect('lose_hp','P1',3,'P2')
        self.assertEqual(sim.state['response_window']['skill_choice'],'ji_zch_qingjue')
        act(sim,type='activate_skill')
        self.assertEqual(sim.state['players']['P1']['hp'],1)
        sim._push('draw',actor='P1',amount=1);sim._run()
        self.assertEqual(len(sim.state['hands']['P1']),4)
        sim.begin_turn('P1','next');self.assertEqual(len(sim.state['hands']['P1']),4)
        self.assertFalse(sim.state['players']['P1']['ji_skip_draw'])
        sim.inject_effect('lose_hp','P1',1,'P2')
        self.assertEqual(sim.state['response_window']['kind'],'rescue')

    def test_emptied_then_refilled_triggers_any_turn_end_reset_next_turn(self):
        s=ji_fixture();sim=ResolutionSimulator(s)
        sim._take('P1',['kill','cost1','cost2']);sim._push('draw',actor='P1',amount=1);sim._run()
        act(sim,type='end_play_phase');sim.finish_turn([])
        self.assertEqual(sim.state['response_window']['skill_choice'],'ji_zch_juejue')
        before=sim.state['players']['P2']['hp'];act(sim,targets=['P2'])
        self.assertEqual(sim.state['players']['P2']['hp'],before-1)
        sim.begin_turn('P2','other');self.assertFalse(sim.state['players']['P1']['ji_empty_hand_seen'])
        self.assertEqual(sim.state['players']['P1']['ji_qingshi_used'],0)

    def test_two_per_turn_and_incoming_single_target(self):
        s=ji_fixture();s['players']['P1']['ji_qingshi_used']=2;s['current_player']='P2';s['hands']['P2']=[card('attack','杀')]
        sim=ResolutionSimulator(s);act(sim,effective_card_name='杀',targets=['P1'])
        self.assertEqual(sim.state['response_window']['kind'],'slash')
        act(sim,type='decline_response');sim.begin_turn('P2','other')
        sim.state['hands']['P2'].append(card('attack2','杀'));sim._counts()
        act(sim,effective_card_name='杀',targets=['P1'])
        self.assertEqual(sim.state['response_window']['actor'],'P1')
        self.assertEqual(sim.state['response_window']['skill_choice'],'ji_zch_offer')

    def test_nondamage_card_costs_but_no_draw(self):
        s=ji_fixture();s['hands']['P1'][0]=card('trick','过河拆桥')
        sim=ResolutionSimulator(s);act(sim,effective_card_name='过河拆桥',targets=['P2'])
        act(sim,type='activate_skill');self.pay(sim)
        # Resolve any nullification windows without introducing cards.
        while sim.state['response_window']['active']:act(sim,type='decline_response')
        self.assertFalse(any(e['timing_id']=='cards_drawn' for e in sim.events))
