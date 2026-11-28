import unittest
from copy import deepcopy
from test_engine import fixture, NOW
from decision_engine.engine import DecisionEngine, generate_legal_actions
from decision_engine.rules import RuleLibrary
from decision_engine.skills import SkillRuntime
from decision_engine.resolution import ResolutionSimulator
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def state(general=None):
    s=fixture()['payload']['context']
    s.update(phase_id='phase-1',skill_counters={'zhiheng':0,'shemao':0},rescue_order=['P1','P2','P3','P4'])
    if general:
        s['players']['P1'].update(general_id='standard.'+general,skill_state='user_text_enabled',skill_revision='user_text_20261005')
    for p in s['players'].values():p['hand_count']=1
    return s

def simulation(general=None):
    s=state(general)
    s['hands']={pid:([{'uid':'C1','name':'杀'}] if pid=='P1' else []) for pid in s['players']}
    s['deck']=[{'uid':f'D{i}','name':'闪'} for i in range(10)]
    return ResolutionSimulator(s)

class SkillTests(unittest.TestCase):
    def test_zhangfei_quota_and_virtual_range(self):
        s=state('zhang_fei');s['slash_used']=4
        s['my_hand']=[{'uid':'a','name':'杀'},{'uid':'b','name':'闪'}]
        runtime=SkillRuntime(RuleLibrary(ROOT/'generals'))
        a=runtime.extend(s,'P1',generate_legal_actions(s,'P1'))
        self.assertTrue(any(x.get('card_uid')=='a' for x in a))
        virtual=[x for x in a if x.get('virtual')]
        self.assertEqual(len(virtual),3)
        self.assertTrue(any(x['targets']==['P3'] for x in virtual))
        s['skill_counters']['shemao']=1
        self.assertFalse(any(x.get('virtual') for x in runtime.extend(s,'P1',generate_legal_actions(s,'P1'))))
    def test_huangzhong_hand_count_checked_after_use_cost(self):
        s=state('huang_zhong');s['players']['P3']['hand_count']=1
        a=generate_legal_actions(s,'P1')
        self.assertFalse(next(x for x in a if x['targets']==['P3'])['forbid_dodge'])
        s['players']['P3']['hand_count']=0
        a=generate_legal_actions(s,'P1')
        self.assertTrue(next(x for x in a if x['targets']==['P3'])['forbid_dodge'])
        self.assertEqual(len(s['my_hand']),1)
    def test_unknown_revision_blocks(self):
        s=state('huang_gai');s['players']['P1']['skill_revision']='wrong'
        m=fixture();m['payload']['context']=s
        self.assertEqual(DecisionEngine().recommend_latest(m,NOW)['payload']['status'],'unsupported_rules')
    def test_missing_counter_blocks(self):
        s=state('sun_quan');s['skill_counters']={}
        m=fixture();m['payload']['context']=s
        self.assertEqual(DecisionEngine().recommend_latest(m,NOW)['payload']['status'],'need_info')
    def test_skill_advisor_does_not_mutate(self):
        s=state('huang_gai');s['my_hand']=[];s['players']['P1']['hand_count']=0
        m=fixture();m['payload']['context']=s;before=deepcopy(m)
        d=DecisionEngine().recommend_latest(m,NOW)['payload']
        self.assertEqual(d['action']['source_skill'],'standard.huang_gai.skill_1')
        self.assertEqual(m,before)
    def test_huangzhong_response_forbidden_from_original_counts(self):
        s=state();s['players']['P2'].update(general_id='standard.huang_zhong',skill_state='user_text_enabled',skill_revision='user_text_20261005')
        s['my_hand']=[{'uid':'j','name':'闪'}]
        s['response_window']={'active':True,'actor':'P1','source':'P2','target':'P1','card_name':'闪',
            'required_operation':'use_card','window_id':'w','remaining':1,
            'source_hand_count_at_target_specified':1,'target_hand_count_at_target_specified':1,
            'deadline':'2026-10-05T05:00:05+00:00'}
        m=fixture();m['payload']['context']=s
        d=DecisionEngine().recommend_latest(m,NOW)['payload']
        self.assertEqual(d['action']['type'],'decline_response')
        s['response_window'].pop('source_hand_count_at_target_specified')
        self.assertEqual(DecisionEngine().recommend_latest(m,NOW)['payload']['status'],'need_info')
    def test_request_id_is_not_snapshot_identity(self):
        e=DecisionEngine();m=fixture();e.recommend_latest(m,NOW)
        m['request_id']='another-request'
        self.assertEqual(e.recommend_latest(m,NOW)['payload']['status'],'action')
    def test_zhiheng_candidates_include_all_subsets(self):
        s=state('sun_quan');s['my_hand']=[{'uid':'a','name':'闪'},{'uid':'b','name':'杀'},{'uid':'c','name':'桃'}]
        r=SkillRuntime(RuleLibrary(ROOT/'generals'))
        a=r.extend(s,'P1',generate_legal_actions(s,'P1'))
        self.assertEqual(sum(x['type']=='activate_skill' for x in a),7)

class ResolutionTests(unittest.TestCase):
    def pick(self,sim,actor,kind=None,skill=None,card=None,target=None):
        return next(a for a in sim.legal_actions(actor) if (kind is None or a['type']==kind)
                    and (skill is None or a.get('source_skill')==skill) and (card is None or a.get('effective_card_name')==card)
                    and (target is None or a['targets']==[target]))
    def decline(self,sim):
        actor=sim.state['response_window']['actor'];sim.apply(self.pick(sim,actor,'decline_response'))
    def test_slash_not_damage_until_response(self):
        sim=simulation();sim.apply(self.pick(sim,'P1',card='杀',target='P2'))
        self.assertEqual(sim.state['players']['P2']['hp'],3)
        self.assertEqual(len(sim.state['processing']),1)
        self.assertEqual(sim.state['slash_used'],1)
        self.decline(sim)
        self.assertEqual(sim.state['players']['P2']['hp'],2)
        self.assertEqual(len(sim.state['processing']),0)
        self.assertEqual(sim.status,'ready')
    def test_dodge_cancels(self):
        s=simulation().state;s['hands']['P2']=[{'uid':'j','name':'闪'}]
        sim=ResolutionSimulator(s);sim.apply(self.pick(sim,'P1',card='杀',target='P2'))
        sim.apply(self.pick(sim,'P2',card='闪'))
        self.assertEqual(sim.state['players']['P2']['hp'],3)
        self.assertEqual(sim.state['slash_used'],1)
    def test_virtual_subcards_consumed_once(self):
        s=simulation('zhang_fei').state;s['hands']['P1'].append({'uid':'b','name':'闪'})
        sim=ResolutionSimulator(s)
        sim.apply(self.pick(sim,'P1',skill='standard.zhang_fei.skill_2',target='P3'))
        self.assertFalse(sim.state['hands']['P1']);self.assertEqual(len(sim.state['processing']),2)
        self.assertEqual(sim.state['skill_counters']['shemao'],1)
        self.decline(sim);self.assertEqual(len(sim.state['discard']),2)
    def test_zhiheng_discard_is_not_use(self):
        sim=simulation('sun_quan')
        sim.apply(self.pick(sim,'P1',skill='standard.sun_quan.skill_1'))
        self.assertEqual(sim.state['hands']['P1'][0]['uid'],'D0')
        self.assertEqual(sim.state['skill_counters']['zhiheng'],1)
        self.assertFalse(any(e['timing_id']=='card_using' for e in sim.events))
    def test_lose_hp_is_not_damage(self):
        sim=simulation('huang_gai');sim.apply(self.pick(sim,'P1',skill='standard.huang_gai.skill_1'))
        self.assertEqual(sim.state['players']['P1']['hp'],2)
        self.assertEqual(len(sim.state['hands']['P1']),3)
        self.assertTrue(any(e['timing_id']=='hp_lost' for e in sim.events))
        self.assertFalse(any(e['timing_id']=='damage_after' for e in sim.events))
    def test_bitter_meat_draw_after_rescue(self):
        s=simulation('huang_gai').state;s['players']['P1']['hp']=1;s['hands']['P1']=[{'uid':'p','name':'桃'}]
        sim=ResolutionSimulator(s);sim.apply(self.pick(sim,'P1',skill='standard.huang_gai.skill_1'))
        self.assertEqual(sim.status,'await_response');self.assertEqual(len(sim.state['hands']['P1']),1)
        sim.apply(self.pick(sim,'P1',card='桃'))
        self.assertEqual(sim.state['players']['P1']['hp'],1)
        self.assertEqual(len(sim.state['hands']['P1']),2)
        timings=[e['timing_id'] for e in sim.events]
        self.assertLess(timings.index('dying_finished'),timings.index('cards_drawn'))
    def test_negative_hp_requires_multiple_peaches(self):
        s=simulation('huang_gai').state;s['players']['P1']['hp']=1
        s['hands']['P1']=[{'uid':'p1','name':'桃'},{'uid':'p2','name':'桃'}]
        sim=ResolutionSimulator(s);sim.inject_effect('damage','P1',2,'P2')
        self.assertEqual(sim.state['players']['P1']['hp'],-1)
        sim.apply(self.pick(sim,'P1',card='桃'));self.assertEqual(sim.state['players']['P1']['hp'],0)
        self.assertEqual(sim.status,'await_response')
        sim.apply(self.pick(sim,'P1',card='桃'));self.assertEqual(sim.state['players']['P1']['hp'],1)
    def test_death_reward_without_identity_rules(self):
        s=simulation('huang_gai').state;s['players']['P1']['hp']=1
        sim=ResolutionSimulator(s);sim.apply(self.pick(sim,'P1',skill='standard.huang_gai.skill_1'))
        for _ in range(4):self.decline(sim)
        self.assertFalse(sim.state['players']['P1']['alive'])
        self.assertEqual(len(sim.state['hands']['P4']),1)
        self.assertFalse(sim.state['hands']['P1'])
    def test_terminal_stops_reward(self):
        s=simulation('huang_gai').state;s['players']['P1']['hp']=1;s['players']['P4']['alive']=False
        sim=ResolutionSimulator(s);sim.apply(self.pick(sim,'P1',skill='standard.huang_gai.skill_1'))
        for _ in range(3):self.decline(sim)
        self.assertEqual(sim.status,'game_over')
        self.assertFalse(any(e['timing_id']=='cards_drawn' for e in sim.events))
    def test_unknown_draw_suspends(self):
        s=simulation('sun_quan').state;s['deck']=[]
        sim=ResolutionSimulator(s);sim.apply(self.pick(sim,'P1',skill='standard.sun_quan.skill_1'))
        self.assertEqual(sim.status,'await_draw');self.assertFalse(sim.legal_actions('P1'))
        sim.provide_draw_cards([{'uid':'new','name':'闪'}]);self.assertEqual(sim.status,'ready')
        self.assertEqual(sim.state['hands']['P1'][0]['uid'],'new')
    def test_missing_rescue_order_suspends(self):
        s=simulation('huang_gai').state;s.pop('rescue_order');s['players']['P1']['hp']=1
        sim=ResolutionSimulator(s);sim.apply(self.pick(sim,'P1',skill='standard.huang_gai.skill_1'))
        self.assertEqual(sim.status,'need_info')
        sim.provide_rescue_order(['P1','P2','P3','P4']);self.assertEqual(sim.status,'await_response')
    def test_huangzhong_no_dodge_window(self):
        sim=simulation('huang_zhong');sim.apply(self.pick(sim,'P1',card='杀',target='P3'))
        self.assertEqual(sim.state['players']['P3']['hp'],2)
        self.assertEqual(sim.status,'ready')
    def test_phase_reset_does_not_reset_hp(self):
        sim=simulation('sun_quan');sim.apply(self.pick(sim,'P1',skill='standard.sun_quan.skill_1'))
        sim.apply(self.pick(sim,'P1','end_play_phase'))
        before=deepcopy(sim.state['players'])
        sim.begin_play_phase('P1','phase-2')
        self.assertEqual(sim.state['skill_counters']['zhiheng'],0)
        self.assertEqual(sim.state['slash_used'],0)
        self.assertEqual(sim.state['players'],before)
    def test_no_phase_switch_during_response(self):
        sim=simulation();sim.apply(self.pick(sim,'P1',card='杀',target='P2'))
        with self.assertRaises(ValueError):sim.begin_play_phase('P1','phase-2')
    def test_self_wine_rescue_does_not_consume_normal_quota(self):
        s=simulation('huang_gai').state;s['players']['P1']['hp']=1
        s['hands']['P1']=[{'uid':'wine','name':'酒'}]
        sim=ResolutionSimulator(s);sim.apply(self.pick(sim,'P1',skill='standard.huang_gai.skill_1'))
        sim.apply(self.pick(sim,'P1',card='酒'))
        self.assertEqual(sim.state['players']['P1']['hp'],1)
        self.assertEqual(sim.state['slash_used'],0)
    def test_missing_critical_huangzhong_count(self):
        s=state('huang_zhong');s['players']['P2'].pop('hand_count')
        m=fixture();m['payload']['context']=s
        self.assertEqual(DecisionEngine().recommend_latest(m,NOW)['payload']['status'],'need_info')
    def test_source_hash_drift_rejected(self):
        r=RuleLibrary(ROOT/'generals')
        e=next(e for e in r.entries.values() if e['general_id']=='standard.sun_quan')
        e['source']['sha256']='changed'
        self.assertTrue(SkillRuntime(r).blockers(state('sun_quan')['players']))
    def test_stale_action_rejected(self):
        sim=simulation('sun_quan');a=self.pick(sim,'P1',skill='standard.sun_quan.skill_1');sim.apply(a)
        with self.assertRaises(ValueError):sim.apply(a)

if __name__=='__main__':unittest.main()
