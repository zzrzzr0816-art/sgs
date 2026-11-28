import json,unittest
from copy import deepcopy
from pathlib import Path
from scripts.test_lineup_knowledge_latency import mixed_cases
from decision_engine.knowledge import KnowledgeLibrary
from decision_engine.matchup import skill_dossiers
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy,visible_information
from decision_engine.rules import RuleLibrary
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator

ROOT=Path(__file__).resolve().parents[1]

class LineupContextTests(unittest.TestCase):
    def test_four_roles_window_crop_preserves_warning_and_raw_rule_facts(self):
        case=mixed_cases()[0];v=visible_information(case['snapshot'],'P1');lib=RuleLibrary(ROOT/'generals');d=skill_dossiers(v,lib);original=deepcopy(d);k=KnowledgeLibrary()
        full=k.context(v,case['legal_candidates'],d,scope='lineup');small=k.context(v,case['legal_candidates'],d)
        for context in (full,small):
            self.assertEqual(context['missing_packs'],[])
            self.assertEqual([r['player'] for r in context['SELF']],['P1'])
            self.assertEqual([r['player'] for r in context['ALLY']],['P4'])
            self.assertEqual({r['player'] for r in context['ENEMY']},{'P2','P3'})
            self.assertEqual(len(context['MISTAKES']),2)
        self.assertEqual(full['MISTAKES'],small['MISTAKES']);self.assertEqual(d,original)
        self.assertLess(len(json.dumps(small,ensure_ascii=False)),len(json.dumps(full,ensure_ascii=False)))

    def test_current_trick_effect_is_loaded_even_when_not_in_visible_hand(self):
        s=initial_state(20261006);s['current_player']='P2';s['hands']={p:[] for p in s['players']}
        s['hands']['P2']=[{'uid':'nanman','name':'南蛮入侵','suit':'spade','rank':7}]
        s['hands']['P1']=[{'uid':'sha','name':'杀','suit':'heart','rank':2}]
        sim=ResolutionSimulator(s);a=next(a for a in sim.legal_actions('P2') if a.get('effective_card_name')=='南蛮入侵');sim.apply(a)
        while sim.state['response_window']['actor']!='P1':
            actor=sim.state['response_window']['actor'];sim.apply(next(a for a in sim.legal_actions(actor) if a['type']=='decline_response'))
        seen=[]
        def complete(payload):
            seen.append(json.loads(payload['messages'][-1]['content']))
            return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'candidate_id':'A000','reason_short':'测试当前窗口','team_intent':'观察结算'})}}]}
        policy=ModelPolicy(ChatProvider(AIConfig('https://api.deepseek.com','test',lean_decisions=True,compact_decisions=True),complete),RuleLibrary(ROOT/'generals'),planning=False)
        policy.choose(sim.state,'P1',sim.legal_actions('P1'))
        self.assertIn('南蛮入侵',{c['card_name'] for c in seen[0]['card_rules']})
        self.assertFalse(any(c['name']=='南蛮入侵' for h in seen[0]['visible_state']['visible_hands'].values() for c in h))

if __name__=='__main__':unittest.main()
