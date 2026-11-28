import unittest
from copy import deepcopy
from decision_engine.action_evaluator import evaluate_actions,validate_consistency,semantic_action_id
from decision_engine.model_policy import visible_information
from decision_engine.match_demo import initial_state
from decision_engine.attack_risk import JIAO
from decision_engine.decision_packet import compact_decision_packet

class EvaluatorTests(unittest.TestCase):
    def case(self):
        state=initial_state(1);state['players']['P2']['hp']=2
        state['players']['P4']['general_id']=JIAO
        view=visible_information(state,'P3')
        actions=[{'candidate_id':cid,'type':'use_card','actor':'P3','effective_card_name':'杀','targets':[pid]} for cid,pid in [('A1','P4'),('A2','P1')]]
        dossiers=[{'player':'P4','general_id':JIAO,'execution_supported':True}]
        return view,actions,dossiers
    def test_conditional_team_dying_risk_and_compaction(self):
        v,a,d=self.case();before=deepcopy(v);e=evaluate_actions(v,a,d)
        r=e['candidate_evaluations'][0]
        self.assertEqual(r['risk_level'],'HIGH_RISK');self.assertIn('P2',r['branches'][-1]['our_players_in_dying_range'])
        self.assertIsNone(r['branches'][-1]['probability']);self.assertEqual(r['safer_comparisons'],['A2'])
        self.assertEqual(e['dominance'],[]);self.assertEqual(v,before)
        compact=compact_decision_packet({'action_evaluation':e})['action_evaluation']
        self.assertEqual({r['candidate_id'] for r in compact['candidate_identities']},{'A1','A2'})
        self.assertTrue(any(r['risk_level']=='HIGH_RISK' for r in compact['consequence_groups']))
    def test_empty_hand_no_bagua_and_disabled_do_not_trigger_chain(self):
        for disabled in (True,False):
            v,a,d=self.case();v['players']['P4']['hand_count']=0;v['players']['P4']['equipment']=[]
            v['players']['P4']['turn_disabled_nonlocked']=disabled
            self.assertNotEqual(evaluate_actions(v,a,d)['candidate_evaluations'][0]['risk_level'],'HIGH_RISK')
    def test_structured_and_prose_contradictions_rejected(self):
        v,a,d=self.case();e=evaluate_actions(v,a,d)
        with self.assertRaisesRegex(ValueError,'reason_action_contradiction'):
            validate_consistency({'reason_short':'不要杀张角，改打另一人'},a[0],v,e)
        r={'reason_short':'攻击','chosen_action_id':semantic_action_id(a[0]),'action_type':'use_card','target_ids':['P1'],'avoid_actions':[]}
        with self.assertRaisesRegex(ValueError,'action_mismatch'):validate_consistency(r,a[0],v,e)
        r['target_ids']=['P4'];r['avoid_actions']=[r['chosen_action_id']]
        with self.assertRaisesRegex(ValueError,'self_contradiction'):validate_consistency(r,a[0],v,e)
    def test_semantic_id_independent_of_number(self):
        _,a,_=self.case();b=deepcopy(a[0]);b['candidate_id']='A999'
        self.assertEqual(semantic_action_id(b),semantic_action_id(a[0]))

    def test_candidate_avoid_alias_still_rejects_self_contradiction(self):
        v,a,d=self.case();e=evaluate_actions(v,a,d)
        r={'reason_short':'攻击','chosen_action_id':semantic_action_id(a[0]),'action_type':'use_card','target_ids':['P4'],'avoid_actions':['A2']}
        validate_consistency(r,a[0],v,e)
        r['avoid_actions']=['A1']
        with self.assertRaisesRegex(ValueError,'self_contradiction'):validate_consistency(r,a[0],v,e)
