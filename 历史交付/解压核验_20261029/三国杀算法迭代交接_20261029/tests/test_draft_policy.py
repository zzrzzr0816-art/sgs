import json
import unittest
from pathlib import Path
from decision_engine.draft_policy import DraftPolicy
from decision_engine.model_policy import ChatProvider,AIConfig,AIError
from decision_engine.rules import RuleLibrary

class DraftTests(unittest.TestCase):
    def policy(self,wrong=False):
        self.packet=None
        def complete(payload):
            self.packet=json.loads(payload['messages'][1]['content'])
            result={'roles':[{'general_id':e['general_id'],'roles':['输出核心','资源核心'],'basis':'依据当前提供技能原文'} for e in self.packet['available_generals']],
                'comparisons':[{'pair_id':p['pair_id'],'synergy':'配合压血','timing':'根据座次后续兑现','risk':'敌方可能响应'} for p in self.packet['legal_pairs'][:2]],
                'preferred_pair_id':'FAKE' if wrong else self.packet['legal_pairs'][0]['pair_id']}
            return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(result)}}]}
        return DraftPolicy(ChatProvider(AIConfig('https://example.com/v1','fake',max_calls=1),complete),
                           RuleLibrary(Path(__file__).resolve().parents[1]/'generals'))
    def test_both_seat_assignments_are_compared(self):
        p=self.policy();r=p.choose_team(['standard.zhang_fei','standard.sun_quan'])
        self.assertEqual(len(self.packet['legal_pairs']),2)
        self.assertEqual(r['selection']['assignments'],{'1':'standard.zhang_fei','4':'standard.sun_quan'})
        self.assertTrue(r['execution_supported']);self.assertEqual(p.provider.calls,1)
    def test_unimplemented_pair_only_advice(self):
        p=self.policy();r=p.choose_team(['ji.张飞','zhi.孙权'],(2,3),['standard.huang_zhong'])
        self.assertFalse(r['execution_supported'])
        self.assertEqual(self.packet['known_enemy_generals'][0]['skills'][0]['display_name'],'烈弓')
    def test_unknown_general_stops_before_request(self):
        p=self.policy()
        with self.assertRaises(AIError):p.choose_team(['standard.zhang_fei','missing'])
        self.assertEqual(p.provider.calls,0)
    def test_invalid_choice_is_not_replaced_by_score(self):
        p=self.policy(True)
        with self.assertRaises(AIError):p.choose_team(['standard.zhang_fei','standard.sun_quan'])
        self.assertEqual(p.audit,[])

if __name__=='__main__':unittest.main()
