import json
import unittest
from copy import deepcopy
from pathlib import Path
from decision_engine.background_routes import BackgroundRoutes,next_window_question
from decision_engine.model_policy import AIConfig,ChatProvider,visible_information
from decision_engine.rules import RuleLibrary
from scripts.test_ji_background_pilot import cases
from tests.test_background_routes import ROUTE

ROOT=Path(__file__).resolve().parents[1]

class FocusedTests(unittest.TestCase):
    def planner(self,results=None):
        self.requests=[]
        def complete(payload):
            self.requests.append(deepcopy(payload))
            return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'routes':results or [ROUTE]},ensure_ascii=False)}}]}
        provider=ChatProvider(AIConfig('https://api.deepseek.com','test',max_calls=1,reasoning_effort='low',reasoning_max_tokens=2048),complete)
        return BackgroundRoutes(provider,RuleLibrary(ROOT/'generals'),analysis_scope='next_window')

    def test_one_question_original_skills_and_private_data_boundary(self):
        case=cases()[0];bg=self.planner();bg.prepare(case['snapshot'],'P1');bg.last_thread.join(2)
        packet=json.loads(self.requests[0]['messages'][-1]['content'])
        self.assertIn('情逝',packet['single_question']);self.assertIn('JSON',self.requests[0]['messages'][0]['content'])
        entry=next(d for d in packet['skill_dossiers'] if d['player']=='P1')
        expected=next(e for e in bg.library.entries.values() if e['general_id']=='ji.张春华')
        self.assertEqual([s['rule_text'] for s in entry['skills']],[s['rule_text'] for s in expected['skills']])
        self.assertNotIn('unknown1',str(packet));self.assertNotIn('unknown2',str(packet));self.assertNotIn('deck',packet['visible_state'])
        self.assertEqual(next(iter(packet)),'skill_dossiers')
        self.assertEqual(bg.guidance(case['snapshot'],'P1')['analysis_scope'],'next_window')

    def test_specific_answer_invalidated_by_new_window_hp_or_hand(self):
        case=cases()[1];bg=self.planner();bg.prepare(case['snapshot'],'P1');bg.last_thread.join(2)
        for field in ('hp','window','hand'):
            s=deepcopy(case['snapshot'])
            if field=='hp':s['players']['P1']['hp']=2
            elif field=='window':s['response_window']['window_id']='new_window'
            else:s['hands']['P1']=[]
            self.assertIsNone(bg.guidance(s,'P1'))

    def test_scope_rejects_multiple_routes(self):
        case=cases()[1];bg=self.planner([ROUTE,ROUTE]);bg.prepare(case['snapshot'],'P1');bg.last_thread.join(2)
        self.assertEqual(bg.audit[-1]['status'],'failed');self.assertIsNone(bg.guidance(case['snapshot'],'P1'))

    def test_fast_analysis_really_disables_thinking(self):
        case=cases()[1];bg=self.planner();bg.reasoning=False
        bg.prepare(case['snapshot'],'P1');bg.last_thread.join(2)
        self.assertEqual(self.requests[0]['thinking'],{'type':'disabled'})
        self.assertNotIn('reasoning_effort',self.requests[0])
        self.assertEqual(bg.audit[-1]['status'],'ready')

    def test_future_event_is_conditional_advice_with_change_disclosure(self):
        case=cases()[1];s=deepcopy(case['snapshot']);s['response_window']={'active':False}
        bg=self.planner();bg.prepare(s,'P1');bg.last_thread.join(2)
        packet=json.loads(self.requests[0]['messages'][-1]['content'])
        self.assertIn('不能假定已知',packet['single_question'])
        guidance=bg.guidance(case['snapshot'],'P1');self.assertIn('response_window',guidance['state_changed_fields'])
        self.assertIn('禁止直接执行',guidance['authority'])

if __name__=='__main__':unittest.main()
