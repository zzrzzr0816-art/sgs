import unittest
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator
from decision_engine.boundary_skills import JIAO,ZHEN
from decision_engine.model_policy import visible_information

def card(uid,name='闪',suit='heart',rank=2):return dict(uid=uid,name=name,suit=suit,rank=rank)
def fixture():
    s=initial_state(20261006)
    for pid,gid in zip(s['players'],(ZHEN,'standard.sun_quan','standard.zhang_fei',JIAO)):
        s['players'][pid]['general_id']=gid
    s['hands']={p:[] for p in s['players']};s['deck']=[card('d'+str(i)) for i in range(20)]
    return s
def act(sim,**fields):
    w=sim.state['response_window'];actor=w['actor'] if w['active'] else sim.state['current_player']
    a=next(a for a in sim.legal_actions(actor) if all(a.get(k)==v for k,v in fields.items()))
    sim.apply(a)
def entities(sim):
    s=sim.state
    return [c['uid'] for z in ('deck','discard','processing','harvest_pool') for c in s.get(z,[])]+[c['uid'] for h in s['hands'].values() for c in h]+[c['uid'] for p in s['players'].values() for z in ('equipment','judgment') for c in p[z]]

class BoundaryResolutionTests(unittest.TestCase):
    def test_luoshen_precedes_judgment_and_normal_draw_red_also_obtained(self):
        s=fixture();s['deck']=[card('black',suit='club'),card('red'),card('normal')];sim=ResolutionSimulator(s)
        sim.begin_turn('P1','new',True)
        self.assertEqual(sim.state['current_phase'],'prepare');self.assertFalse(any(e['timing_id']=='draw_phase_started' for e in sim.events))
        act(sim,type='activate_skill');act(sim,type='activate_skill')
        self.assertEqual([c['uid'] for c in sim.state['hands']['P1']],['black','red','normal'])
        self.assertEqual(sim.state['current_phase'],'play')
        self.assertEqual(len([e for e in sim.events if e['timing_id']=='judge_finished']),2)
    def test_guidao_red_luoshen_exchange_original_to_jiao_new_to_zhen(self):
        s=fixture();s['hands']['P4']=[card('cost','杀','spade')];s['deck']=[card('red'),card('normal')]
        sim=ResolutionSimulator(s);before=set(entities(sim));sim.begin_turn('P1','new',True);act(sim,type='activate_skill')
        self.assertEqual(sim.state['response_window']['skill_choice'],'boundary_guidao')
        v=visible_information(sim.state,'P4');self.assertEqual(v['response_window']['judge_card']['uid'],'red')
        self.assertNotIn('deck',v);self.assertNotIn('frame',v['response_window'])
        act(sim,subcards=['cost']);self.assertEqual(sim.state['response_window']['skill_choice'],'boundary_luoshen')
        act(sim,type='decline_skill')
        self.assertEqual([c['uid'] for c in sim.state['hands']['P4']],['red'])
        self.assertEqual([c['uid'] for c in sim.state['hands']['P1']],['cost','normal'])
        self.assertEqual(set(entities(sim)),before);self.assertEqual(len(entities(sim)),len(before))
    def test_qingguo_only_black_hand_converts_and_does_not_trigger_teammate_leiji(self):
        s=fixture();s['current_player']='P3';s['hands']['P3']=[card('kill','杀')]
        s['players']['P3']['equipment']=[card('bow','麒麟弓')]
        s['hands']['P1']=[card('black','桃','club'),card('red','杀')]
        s['players']['P1']['equipment']=[card('equip','青釭剑','spade')]
        sim=ResolutionSimulator(s);act(sim,effective_card_name='杀',targets=['P1'])
        self.assertEqual([a['subcards'] for a in sim.legal_actions('P1') if a.get('source_skill')==ZHEN+'.skill_2'],[['black']])
        act(sim,source_skill=ZHEN+'.skill_2')
        self.assertEqual(sim.state['players']['P1']['hp'],4)
        self.assertFalse(any(e.get('source_skill')==JIAO+'.skill_1' for e in sim.events))
    def test_real_dodge_leiji_spade_two_damage(self):
        s=fixture();s['current_player']='P3';s['hands']['P3']=[card('kill','杀')];s['hands']['P4']=[card('flash')]
        s['deck']=[card('judge',suit='spade')];sim=ResolutionSimulator(s)
        act(sim,effective_card_name='杀',targets=['P4']);act(sim,effective_card_name='闪')
        self.assertEqual(sim.state['response_window']['skill_choice'],'boundary_leiji')
        act(sim,targets=['P3']);self.assertEqual(sim.state['players']['P3']['hp'],2)
        self.assertEqual(sim.state['players']['P4']['hp'],4)
    def test_leiji_club_heals_then_chain_damage_and_guidao_equipment(self):
        s=fixture();s['current_player']='P3';s['hands']['P3']=[card('kill','杀')];s['hands']['P4']=[card('flash')]
        s['players']['P4']['hp']=2;s['players']['P4']['equipment']=[card('equip','青釭剑','club')]
        for p in ('P2','P3'):s['players'][p]['chained']=True
        s['deck']=[card('red')];sim=ResolutionSimulator(s);before=set(entities(sim))
        act(sim,effective_card_name='杀',targets=['P4']);act(sim,effective_card_name='闪');act(sim,targets=['P3']);act(sim,subcards=['equip'])
        self.assertEqual(sim.state['players']['P4']['hp'],3)
        self.assertEqual([sim.state['players'][p]['hp'] for p in ('P2','P3')],[3,3])
        self.assertEqual([c['uid'] for c in sim.state['hands']['P4']],['red']);self.assertFalse(sim.state['players']['P4']['equipment'])
        self.assertEqual(set(entities(sim)),before);self.assertEqual(len(entities(sim)),len(before))
    def test_bagua_guidao_then_virtual_flash_triggers_leiji(self):
        s=fixture();s['current_player']='P3';s['hands']['P3']=[card('kill','杀')];s['hands']['P4']=[card('black','杀','club')]
        s['players']['P4']['equipment']=[card('armor','八卦阵')];s['deck']=[card('red')]
        sim=ResolutionSimulator(s);act(sim,effective_card_name='杀',targets=['P4']);act(sim,type='activate_equipment')
        self.assertEqual(sim.state['response_window']['judgment_reason'],'八卦阵')
        act(sim,type='decline_skill');self.assertEqual(sim.state['response_window']['skill_choice'],'boundary_leiji')
        act(sim,type='decline_skill');self.assertEqual(sim.state['players']['P4']['hp'],4)
    def test_leiji_before_axe_choice(self):
        s=fixture();s['current_player']='P3';s['hands']['P3']=[card('kill','杀'),card('x'),card('y')]
        s['players']['P3']['equipment']=[card('axe','贯石斧')];s['hands']['P4']=[card('flash')]
        sim=ResolutionSimulator(s);act(sim,effective_card_name='杀',targets=['P4']);act(sim,effective_card_name='闪')
        self.assertEqual(sim.state['response_window']['skill_choice'],'boundary_leiji')
        act(sim,type='decline_skill');self.assertEqual(sim.state['response_window']['equipment_choice'],'axe')
    def test_guidao_saves_ally_lightning_and_can_make_enemy_skip_play(self):
        for reason,suit,rank,expected_skip in [('闪电','club',3,False),('乐不思蜀','spade',3,True)]:
            with self.subTest(reason=reason):
                s=fixture();s['hands']['P4']=[card('black','杀',suit,rank)]
                s['players']['P2']['judgment']=[card('delay',reason)]
                s['deck']=[card('bad',suit='spade',rank=5),card('n1'),card('n2')]
                sim=ResolutionSimulator(s);sim.begin_turn('P2','new')
                act(sim,subcards=['black'])
                self.assertEqual(sim.state['players']['P2']['hp'],4)
                self.assertEqual(bool(sim.state['turn_skips'].get('play')),expected_skip)
    def test_wanjian_qingguo_and_bagua_flash_leiji(self):
        s=fixture();s['current_player']='P2';s['hands']['P2']=[card('arrows','万箭齐发')]
        s['hands']['P1']=[card('black','杀','club')];s['hands']['P4']=[card('flash')];sim=ResolutionSimulator(s)
        act(sim,effective_card_name='万箭齐发');act(sim,type='decline_response')
        act(sim,effective_card_name='闪');self.assertEqual(sim.state['response_window']['skill_choice'],'boundary_leiji')
        act(sim,type='decline_skill');act(sim,source_skill=ZHEN+'.skill_2')
        self.assertEqual(sim.state['players']['P1']['hp'],4);self.assertEqual(sim.state['players']['P4']['hp'],4)

if __name__=='__main__':unittest.main()
