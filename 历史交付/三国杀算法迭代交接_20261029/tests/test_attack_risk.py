from copy import deepcopy
import unittest
from decision_engine.attack_risk import attack_risk_context,JIAO
from decision_engine.decision_packet import compact_decision_packet

class AttackRiskTests(unittest.TestCase):
    def observation(self):
        return {'actor':'P3','team':['P2','P3'],'players':{
            'P3':{'hp':2,'alive':True},'P2':{'hp':4,'alive':True},
            'P4':{'hp':3,'hand_count':0,'equipment':[{'name':'八卦阵','suit':'spade'}]}},
            'public_history':[{'timing_id':'skill_triggered','actor':'P4','source_skill':JIAO+'.skill_1'}]}

    def context(self,v=None,d=None):
        return attack_risk_context(v or self.observation(),[{'candidate_id':'A002','effective_card_name':'杀','targets':['P4']}],
                 d or [{'player':'P4','general_id':JIAO,'execution_supported':True}])

    def test_empty_hand_bagua_and_recent_trigger_remain_risks(self):
        r=self.context()['enemy_counterattack_checks'][0]
        self.assertTrue(r['enemy_has_bagua']);self.assertTrue(r['lethal_counter_risk'])
        self.assertEqual(r['recent_observed_leiji'],1)
        self.assertEqual(r['enemy_public_black_equipment'],['八卦阵'])
        self.assertEqual(r['slash_candidates'],['A002'])
        self.assertEqual(r['our_team_in_two_damage_dying_range'],['P3'])

    def test_ally_and_unsupported_version_are_not_enemy_risk(self):
        v=self.observation();v['team'].append('P4')
        self.assertEqual(self.context(v)['enemy_counterattack_checks'],[])
        d=[{'player':'P4','general_id':JIAO,'execution_supported':False}]
        self.assertEqual(self.context(d=d)['enemy_counterattack_checks'],[])

    def test_disabled_skill_is_not_assumed_active(self):
        v=self.observation();v['players']['P4']['turn_disabled_nonlocked']=True
        self.assertFalse(self.context(v)['enemy_counterattack_checks'][0]['lethal_counter_risk'])

    def test_context_is_preserved_by_compaction_and_does_not_mutate_state(self):
        v=self.observation();before=deepcopy(v);risk=self.context(v)
        self.assertEqual(v,before)
        self.assertEqual(compact_decision_packet({'attack_risk_context':risk})['attack_risk_context'],risk)
