import unittest
import json
from pathlib import Path
from unittest.mock import patch
from decision_engine.match_demo import run_match

class MatchDemoTests(unittest.TestCase):
    def model_policy(self):
        from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy
        from decision_engine.rules import RuleLibrary
        def complete(payload):
            packet=json.loads(payload['messages'][1]['content'])
            choices=packet['legal_candidates']
            chosen=next((c for c in choices if c['type']=='end_play_phase'),choices[0])
            return {'model':'test','choices':[{'finish_reason':'stop','message':{'content':json.dumps({
                'candidate_id':chosen['candidate_id'],'reason_short':'测试模型选择。','team_intent':'保留资源。'})}}]}
        return ModelPolicy(ChatProvider(AIConfig('https://example.com/v1','fake',max_calls=100),complete),
                           RuleLibrary(Path(__file__).resolve().parents[1]/'generals'),planning=False)
    def test_all_players_use_model_without_fallback(self):
        report,_=run_match(max_turns=4,policy=self.model_policy())
        self.assertEqual(report['ai_players'],['P1','P2','P3','P4'])
        self.assertEqual({a['actor'] for a in report['model_audit']},{'P1','P2','P3','P4'})
        self.assertTrue(all(a['decision']['source'] in {'llm','forced_rule'} for a in report['actions']))
    def test_large_discard_is_selected_by_model_in_stages(self):
        from decision_engine.match_demo import initial_state
        state=initial_state(20261005)
        state['hands']['P1'].extend(state['deck'][:12]);del state['deck'][:12]
        with patch('decision_engine.match_demo.initial_state',return_value=state):
            report,_=run_match(max_turns=1,policy=self.model_policy())
        discards=[a for a in report['actions'] if a['action'].get('context',{}).get('operation')=='discard_card']
        self.assertEqual(len(discards),13)
        self.assertTrue(all(a['decision']['source']=='llm' for a in discards))
        self.assertEqual(len(report['final_state']['hands']['P1']),4)
    def test_fixed_seed_match_finishes_and_preserves_cards(self):
        report,text=run_match()
        self.assertEqual(report['status'],'game_over')
        self.assertEqual(report['winning_team'],['P2','P3'])
        self.assertGreater(report['turn_count'],0)
        self.assertLess(report['turn_count'],80)
        self.assertIn('限定规则范围',text)
        state=report['final_state']
        cards=[c['uid'] for z in ('deck','discard','processing') for c in state[z]]
        cards += [c['uid'] for h in state['hands'].values() for c in h]
        self.assertEqual(len(cards),160)
        self.assertEqual(len(set(cards)),160)
    def test_initial_hands_and_first_draw(self):
        report,_=run_match()
        self.assertEqual([len(report['initial_state']['hands'][p]) for p in ('P1','P2','P3','P4')],[4,4,4,5])
        draw=next(e for e in report['events'] if e['timing_id']=='cards_drawn')
        self.assertEqual(draw['actor'],'P1');self.assertEqual(len(draw['card_uids']),1)
    def test_no_events_after_terminal(self):
        report,_=run_match()
        self.assertEqual(report['events'][-1]['timing_id'],'game_over')
    def test_seed_reproduces_action_sequence(self):
        a,_=run_match();b,_=run_match()
        self.assertEqual(a['actions'],b['actions'])

if __name__=='__main__':unittest.main()
