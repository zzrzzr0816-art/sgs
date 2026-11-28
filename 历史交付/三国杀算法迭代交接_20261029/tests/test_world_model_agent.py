import json
import unittest
from dataclasses import replace
from decision_engine.model_policy import AIConfig,ChatProvider,AIError
from decision_engine.world_agent import WorldModelAgent
from scripts.benchmark_world_models import fixtures,verify


class WorldAgentTests(unittest.TestCase):
    def test_same_input_modes_and_canonical_output(self):
        received=[]
        def completion(payload):
            received.append(payload)
            return {'model':'test','choices':[{'finish_reason':'stop','message':{'content':json.dumps({'candidate_id':'A000'})}}]}
        observation={'viewer':'P1','public_history':[]}
        actions=[{'actor':'P1','type':'PASS','operation':'respond','parameters':{},'revision':2,'action_id':'canonical'}]
        config=AIConfig(base_url='https://api.deepseek.com/v1',api_key='test',max_calls=1)
        result=WorldModelAgent(ChatProvider(config,completion)).choose(observation,actions)
        self.assertEqual(result,actions[0]); self.assertIsNot(result,actions[0])
        self.assertEqual(received[0]['thinking']['type'],'disabled')
        self.assertNotIn('reasoning_effort',received[0])
        self.assertEqual(received[0]['max_tokens'],512)
        low_config=replace(config,reasoning_effort='low')
        low_result=WorldModelAgent(ChatProvider(low_config,completion),'low',max_output_tokens=8192).choose(observation,actions)
        self.assertEqual(low_result,actions[0])
        self.assertEqual(received[1]['messages'],received[0]['messages'])
        self.assertEqual(received[1]['thinking']['type'],'enabled')
        self.assertEqual(received[1]['reasoning_effort'],'low')
        self.assertEqual(received[1]['max_tokens'],8192)
        for mode in ('high','unknown'):
            with self.assertRaises(AIError): WorldModelAgent(None,mode)

    def test_invalid_candidate_rejected_without_fallback(self):
        config=AIConfig(base_url='https://api.deepseek.com/v1',api_key='test',max_calls=1)
        provider=ChatProvider(config,lambda p:{'choices':[{'finish_reason':'stop','message':{'content':'{"candidate_id":"invented"}'}}]})
        with self.assertRaises(AIError):
            WorldModelAgent(provider).choose({},[{'type':'PASS','operation':'respond','parameters':{}}])
        self.assertEqual(provider.calls,1)

    def test_zhipu_fast_explicitly_disables_thinking(self):
        received=[]
        def completion(payload):
            received.append(payload)
            return {'model':'glm-4.7','choices':[{'finish_reason':'stop','message':{'content':'{"candidate_id":"A000"}'}}]}
        cfg=AIConfig(base_url='https://open.bigmodel.cn/api/paas/v4',api_key='test',model='glm-4.7')
        provider=ChatProvider(cfg,completion)
        WorldModelAgent(provider).choose({},[{'type':'PASS','operation':'respond','parameters':{}}])
        self.assertEqual(received[0]['thinking'],{'type':'disabled'})
        self.assertFalse(provider.last_metadata['reasoning_observed'])

    def test_oracles_execute_and_replay(self):
        for row in fixtures():
            with self.subTest(case=row[0]): self.assertTrue(verify(row))


if __name__=='__main__': unittest.main()
