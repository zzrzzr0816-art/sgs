import unittest
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator
from decision_engine.drafted_skills import DIAO,CHEN,MA,CAO
from decision_engine.model_policy import visible_information
from decision_engine.rules import distance
from decision_engine.action_context import exchange_context

def card(uid,name='闪',rank=2):return {'uid':uid,'name':name,'suit':'heart','rank':rank}
def fixture():
    s=initial_state(20261006)
    for pid,gid in zip(s['players'],(DIAO,CHEN,MA,CAO)):s['players'][pid]['general_id']=gid
    s['hands']={p:[] for p in s['players']};s['deck']=[card('deck'+str(i)) for i in range(30)]
    return s
def select(sim,actor=None,**fields):
    actor=actor or (sim.state['response_window']['actor'] if sim.state['response_window']['active'] else sim.state['current_player'])
    return next(a for a in sim.legal_actions(actor) if all(a.get(k)==v for k,v in fields.items()))
def apply(sim,**fields):sim.apply(select(sim,**fields))

class DraftedResolutionTests(unittest.TestCase):
    def test_lijian_two_enemies_cost_zero_and_two_real_duels(self):
        sim=ResolutionSimulator(fixture());apply(sim,type='activate_skill',targets=['P2','P3'])
        self.assertEqual(sim.state['response_window']['actor'],'P3')
        apply(sim,type='decline_response')
        self.assertTrue(sim.state['players']['P3']['turn_disabled_nonlocked'] is False)
        self.assertEqual(sim.state['response_window']['actor'],'P2')
        apply(sim,type='decline_response')
        self.assertEqual(sim.state['players']['P2']['hp'],3);self.assertEqual(sim.state['players']['P3']['hp'],3)
        self.assertEqual(len([e for e in sim.events if e['timing_id']=='card_using' and e['card_name']=='决斗']),2)
        self.assertEqual(sim.state['turn_damaged_roles'],['P3','P2'])
        self.assertFalse(any(a.get('source_skill')==DIAO+'.skill_1' for a in sim.legal_actions('P1')))
    def test_lijian_three_targets_requires_one_cost(self):
        s=fixture();s['hands']['P1']=[card('cost')];sim=ResolutionSimulator(s)
        a=select(sim,type='activate_skill',targets=['P2','P3','P4']);self.assertEqual(a['subcards'],['cost'])
        sim.apply(a);self.assertIn('cost',[c['uid'] for c in sim.state['discard']])
    def test_biyue_after_discard_counts_distinct_roles_and_locked_survives_disable(self):
        s=fixture();s['turn_damaged_roles']=['P2','P3','P4'];s['players']['P1']['turn_disabled_nonlocked']=True
        sim=ResolutionSimulator(s);apply(sim,type='end_play_phase');sim.finish_turn([])
        self.assertEqual(len(sim.state['hands']['P1']),4)
        self.assertEqual(sim.events[-1]['timing_id'],'turn_finished')
    def test_mingce_gives_real_card_then_recipient_controls_choice(self):
        s=fixture();s['current_player']='P2';s['hands']['P2']=[card('give','杀')];sim=ResolutionSimulator(s)
        apply(sim,type='activate_skill',targets=['P3','P4'],subcards=['give'])
        self.assertEqual(sim.state['hands']['P3'][0]['uid'],'give')
        self.assertEqual(sim.state['response_window']['actor'],'P3')
        apply(sim,option='draw_one');self.assertEqual(len(sim.state['hands']['P3']),2)
        self.assertFalse(any(a.get('source_skill')==CHEN+'.skill_1' for a in sim.legal_actions('P2')))
    def test_mingce_factual_context_warns_about_actual_horse_distance(self):
        s=fixture();s['current_player']='P2';s['hands']['P2']=[card('give','杀')]
        s['players']['P1']['equipment']=[card('horse','骅骝')];sim=ResolutionSimulator(s)
        action=select(sim,type='activate_skill',targets=['P3','P1'],subcards=['give'])
        row=exchange_context(visible_information(sim.state,'P2'),[action])[0]
        self.assertEqual(row['mingce_branches']['distance'],2)
        self.assertFalse(row['mingce_branches']['virtual_slash_option_available'])
        sim.apply(action);self.assertEqual(len(sim.legal_actions('P3')),1)
    def test_mingce_virtual_slash_triggers_tieqi_and_not_p2_slash_quota(self):
        s=fixture();s['current_player']='P2';s['hands']['P2']=[card('give','杀')];sim=ResolutionSimulator(s)
        apply(sim,type='activate_skill',targets=['P3','P1'],subcards=['give'])
        apply(sim,type='use_card');self.assertEqual(sim.state['response_window']['skill_choice'],'draft_tieqi')
        self.assertEqual(sim.state['slash_used'],0)
        apply(sim,type='activate_skill');apply(sim,option='扰阵疲敌')
        view=visible_information(sim.state,'P1')
        self.assertNotIn('mouyi_source_choice',str(view));self.assertNotIn('frame',view['response_window'])
        apply(sim,option='直取敌营')
        self.assertEqual(len(sim.state['hands']['P3']),3)
        self.assertTrue(sim.state['players']['P1']['turn_disabled_nonlocked'])
        self.assertTrue(any(e['timing_id']=='response_forbidden' for e in sim.events))
        self.assertEqual(sim.state['players']['P1']['hp'],3)
    def test_mouyi_equal_choices_no_gain_and_target_cannot_dodge(self):
        s=fixture();s['current_player']='P3';s['hands']['P3']=[card('kill','杀')];s['hands']['P1']=[card('dodge')]
        sim=ResolutionSimulator(s);apply(sim,effective_card_name='杀',targets=['P1'])
        apply(sim,type='activate_skill');apply(sim,option='扰阵疲敌');apply(sim,option='扰阵疲敌')
        self.assertEqual(len(sim.state['hands']['P3']),0)
        self.assertFalse(sim.state['response_window']['active'])
        self.assertEqual(len(sim.state['hands']['P1']),1)
        self.assertEqual(sim.state['players']['P1']['hp'],3)
    def test_mashu_stacks_horse_and_remains_when_nonlocked_disabled(self):
        s=fixture();s['players']['P3']['turn_disabled_nonlocked']=True;s['players']['P1']['equipment']=[card('horse','绝影')]
        self.assertEqual(distance(s,'P3','P1'),2)
        s['players']['P3']['equipment']=[card('off','赤兔')];self.assertEqual(distance(s,'P3','P1'),1)
    def test_zhichi_only_after_out_of_turn_damage_blocks_trick_not_direct_damage(self):
        s=fixture();s['hands']['P1']=[card('duel','决斗'),card('delay','乐不思蜀')];sim=ResolutionSimulator(s)
        sim.inject_effect('damage','P2',1,'P1');self.assertTrue(sim.state['players']['P2']['zhichi_active'])
        apply(sim,effective_card_name='决斗',targets=['P2']);self.assertEqual(sim.state['players']['P2']['hp'],3)
        apply(sim,effective_card_name='乐不思蜀',targets=['P2']);self.assertEqual(len(sim.state['players']['P2']['judgment']),1)
        sim.inject_effect('damage','P2',1,'P1');self.assertEqual(sim.state['players']['P2']['hp'],2)
    def test_chengxiang_only_sum_at_most_13_and_entities_conserved(self):
        s=fixture();s['deck']=[card('r'+str(i),rank=v) for i,v in enumerate((1,4,8,13))]
        sim=ResolutionSimulator(s);sim.inject_effect('damage','P4',1,'P1');apply(sim,type='activate_skill')
        actions=sim.legal_actions('P4');self.assertIn(['r0','r1','r2'],[a['subcards'] for a in actions])
        self.assertNotIn(['r0','r3'],[a['subcards'] for a in actions])
        apply(sim,subcards=['r0','r1','r2']);self.assertEqual(len(sim.state['hands']['P4']),3)
        self.assertEqual([c['uid'] for c in sim.state['discard']],['r3'])
    def test_chengxiang_waits_until_rescue_finishes_and_not_on_lost_hp(self):
        s=fixture();s['players']['P4']['hp']=1;s['hands']['P1']=[card('peach','桃')]
        sim=ResolutionSimulator(s);sim.inject_effect('damage','P4',1,'P1')
        self.assertEqual(sim.state['response_window']['kind'],'rescue');apply(sim,effective_card_name='桃')
        self.assertEqual(sim.state['response_window']['skill_choice'],'draft_chengxiang_start')
        apply(sim,type='decline_skill');sim.inject_effect('lose_hp','P4',1,'P1')
        self.assertEqual(sim.state['response_window']['kind'],'rescue')
    def test_renxin_transfer_once_per_round_and_lose_hp_not_transferable(self):
        s=fixture();s['players']['P1']['hp']=1;s['hands']['P4']=[card('cost')];sim=ResolutionSimulator(s)
        sim.inject_effect('damage','P1',1,'P2');self.assertEqual(sim.state['response_window']['skill_choice'],'draft_renxin')
        apply(sim,type='activate_skill');self.assertEqual(sim.state['players']['P1']['hp'],1)
        self.assertEqual(sim.state['players']['P4']['hp'],3);self.assertEqual(sim.state['round_skill_used']['P4'],1)
        apply(sim,type='decline_skill');sim.state['hands']['P4']=[card('cost2')];sim._counts()
        sim.inject_effect('damage','P1',1,'P2');self.assertEqual(sim.state['response_window']['kind'],'rescue')
    def test_renxin_does_not_double_apply_guding_bonus(self):
        s=fixture();s['players']['P1']['hp']=2;s['players']['P2']['equipment']=[card('weapon','古锭刀')]
        s['hands']['P2']=[card('kill','杀')];s['hands']['P4']=[card('cost')];s['current_player']='P2'
        sim=ResolutionSimulator(s);apply(sim,effective_card_name='杀',targets=['P1']);apply(sim,type='decline_response')
        apply(sim,type='activate_skill');self.assertEqual(sim.state['players']['P4']['hp'],2)
    def test_disabled_nonlocked_blocks_renxin_chengxiang_and_phase_skills(self):
        s=fixture();s['players']['P1']['turn_disabled_nonlocked']=True;s['players']['P4']['turn_disabled_nonlocked']=True
        sim=ResolutionSimulator(s);self.assertFalse(any(a.get('source_skill')==DIAO+'.skill_1' for a in sim.legal_actions('P1')))
        sim.inject_effect('damage','P4',1,'P1');self.assertFalse(sim.state['response_window']['active'])

if __name__=='__main__':unittest.main()
