import json
import time
import unittest
from pathlib import Path
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy
from decision_engine.rules import RuleLibrary
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator

class RealtimeTests(unittest.TestCase):
    def make(self,callback,budget=10):
        p=ModelPolicy(ChatProvider(AIConfig('https://api.deepseek.com/v1','fake',realtime_actions=True,action_budget_seconds=budget),callback),RuleLibrary(Path(__file__).resolve().parents[1]/'generals'))
        s=initial_state(1);s['current_phase']='play'
        options=[{'candidate_id':'A001','type':'end_play_phase','actor':'P1'}, {'candidate_id':'A002','type':'end_play_phase','actor':'P1'}]
        return p,s,options

    def test_single_short_reasoning_request(self):
        seen=[]
        def callback(payload):
            seen.append(payload)
            return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'candidate_id':'A002','reason_short':'保存资源','team_intent':'保护队友'})}}]}
        p,s,options=self.make(callback)
        a,m=p.choose(s,'P1',options)
        self.assertEqual(a['candidate_id'],'A002');self.assertEqual(m['source'],'llm')
        self.assertEqual(len(seen),1);self.assertEqual(seen[0]['reasoning_effort'],'low')
        self.assertEqual(seen[0]['max_tokens'],1536)
        self.assertLess(m['action_elapsed_ms'],10000)

    def test_late_reply_cannot_change_intent(self):
        def callback(payload):
            time.sleep(.15)
            return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'candidate_id':'A002','reason_short':'迟到','team_intent':'迟到意图'})}}]}
        p,s,options=self.make(callback,.08)
        before=time.monotonic();a,m=p.choose(s,'P1',options)
        self.assertLess(time.monotonic()-before,.08)
        self.assertEqual(m['source'],'deadline_fallback')
        time.sleep(.2);self.assertEqual(p.intent,{})
        self.assertEqual(p.provider.calls,1)

    def test_invalid_output_also_returns_legal_emergency_action(self):
        p,s,options=self.make(lambda payload:{'choices':[{'finish_reason':'stop','message':{'content':'{}'}}]})
        a,m=p.choose(s,'P1',options)
        self.assertIn(a,options);self.assertEqual(m['source'],'deadline_fallback')
