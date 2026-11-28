import unittest
from threading import Event
from dataclasses import replace
from decision_engine.background_routes import BackgroundRoutes
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy
from decision_engine.rules import RuleLibrary
from decision_engine.lean_packet import lean_decision_packet
from pathlib import Path
from tests.test_ji_zhangchunhua import ji_fixture

ROOT=Path(__file__).resolve().parents[1]
ROUTE={'goal':'条件进攻','when':'有单目标伤害牌','resources':'检查弃牌成本','risks':'防御与救援未知','replan_when':'手牌或血量变化'}

class BackgroundTests(unittest.TestCase):
    def planner(self,callback=None):
        def complete(payload):
            import json
            self.assertIn('json',payload['messages'][0]['content'].lower())
            return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'routes':[ROUTE]},ensure_ascii=False)}}]}
        cfg=AIConfig('https://api.deepseek.com','test',max_calls=1,reasoning_max_tokens=8192)
        return BackgroundRoutes(ChatProvider(cfg,callback or complete),RuleLibrary(ROOT/'generals'))

    def test_bounded_visible_input_changes_and_expiry(self):
        bg=self.planner();s=ji_fixture();self.assertTrue(bg.prepare(s,'P1'));bg.last_thread.join(2)
        self.assertFalse(bg.prepare(s,'P1'))
        v=bg.audit[0]['source_snapshot'];self.assertNotIn('deck',v)
        self.assertNotIn('enemy1',str(v));self.assertNotIn('enemy2',str(v))
        s['players']['P1']['hp']=1
        guidance=bg.guidance(s,'P1');self.assertIn('players',guidance['state_changed_fields'])
        self.assertEqual(guidance['routes'],[ROUTE])
        bg.max_age_seconds=-1;self.assertIsNone(bg.guidance(s,'P1'))

    def test_busy_does_not_block_and_revision_change_rejects(self):
        entered=Event();release=Event()
        def complete(payload):
            entered.set();release.wait(2)
            return {'choices':[{'finish_reason':'stop','message':{'content':'{"routes":[]}'}}]}
        bg=self.planner(complete);s=ji_fixture();bg.prepare(s,'P1');entered.wait(1)
        self.assertFalse(bg.prepare(s,'P2'));self.assertIsNone(bg.guidance(s,'P1'))
        release.set();bg.last_thread.join(2);self.assertEqual(bg.audit[0]['status'],'failed')
        bg=self.planner();bg.prepare(s,'P1');bg.last_thread.join(2)
        s['players']['P2']['skill_revision']='changed';self.assertIsNone(bg.guidance(s,'P1'))

    def test_lean_preserves_advisory_and_foreground_still_calls_model(self):
        import json
        from decision_engine.resolution import ResolutionSimulator
        bg=self.planner();s=ji_fixture();bg.prepare(s,'P1');bg.last_thread.join(2)
        received=[]
        def complete(payload):
            packet=json.loads(payload['messages'][-1]['content']);received.append(packet)
            return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'candidate_id':'A000','reason_short':'保存资源','team_intent':'复核当前局面'})}}]}
        policy=ModelPolicy(ChatProvider(AIConfig('https://api.deepseek.com','test',lean_decisions=True,compact_decisions=True,realtime_actions=True,realtime_reasoning=False),complete),bg.library,planning=False)
        sim=ResolutionSimulator(s);a,_=bg.choose(policy,sim.state,'P1',sim.legal_actions('P1'))
        self.assertEqual(a['type'],'end_play_phase');self.assertEqual(len(received),1)
        self.assertIn('conditional_route_context',received[0]);self.assertIn('legal_candidate_table',received[0])
