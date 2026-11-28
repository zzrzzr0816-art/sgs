import json
from pathlib import Path
import unittest
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy,AIError
from decision_engine.match_demo import initial_state
from decision_engine.rules import RuleLibrary

class CounterattackReviewTests(unittest.TestCase):
    def setup_case(self,mismatch=False):
        calls=[]
        def complete(payload):
            calls.append(payload)
            result=({'candidate_id':'A001','reason_short':'拟攻击','team_intent':'集火'} if len(calls)==1 else
                    {'candidate_id':'A000','action_type':'end_play_phase','target_ids':['P4'] if mismatch else [],
                     'reason_short':'停手避免反击','team_intent':'保留救援'})
            return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(result)}}]}
        config=AIConfig('https://api.deepseek.com/v1','test',max_calls=2,review_counterattacks=True)
        p=ModelPolicy(ChatProvider(config,complete),RuleLibrary(Path(__file__).resolve().parents[1]/'generals'),planning=False,reasoning=False)
        state=initial_state(1);state['players']['P4']['general_id']='boundary.界张角'
        candidates=[{'candidate_id':'A001','type':'use_card','actor':'P3','effective_card_name':'杀','targets':['P4']},
                    {'candidate_id':'A000','type':'end_play_phase','actor':'P3','targets':[]}]
        return p,state,candidates,calls

    def test_reviewer_can_change_choice_and_both_calls_are_counted(self):
        p,s,c,calls=self.setup_case();a,m=p.choose(s,'P3',c)
        self.assertEqual(a['candidate_id'],'A000')
        self.assertEqual(p.provider.calls,2)
        self.assertTrue(m['counterattack_review']['changed_choice'])
        self.assertEqual(len(calls),2)

    def test_mismatched_review_target_is_rejected(self):
        p,s,c,calls=self.setup_case(True)
        with self.assertRaisesRegex(AIError,'counterattack_review_action_mismatch'):p.choose(s,'P3',c)
