import json
import unittest
from copy import deepcopy
from pathlib import Path
from decision_engine.model_policy import ModelPolicy,ChatProvider,AIConfig,AIError,AIBudgetExhausted
from decision_engine.rules import RuleLibrary
from decision_engine.planning import validate_plan,compact_context
from test_skills_resolution import simulation

def plan(ids):
    return {'routes':[{'first_candidate_id':i,'plan':'观察响应后再规划。','gain':'保留后续机会。','risk':'敌方手牌未知。','replan_when':'摸到新牌或出现响应。'} for i in ids[:2]],'preferred_candidate_id':ids[0]}

class PlanningTests(unittest.TestCase):
    def policy(self,budget=4,invalid=False):
        self.packets=[]
        def complete(payload):
            p=json.loads(payload['messages'][1]['content']);self.packets.append(deepcopy(p))
            ids=[a['candidate_id'] for a in p['legal_candidates']]
            result=plan(ids) if 'planning_summary' not in p else {'candidate_id':ids[-1],'reason_short':'比较后保留资源。','team_intent':'观察变化。'}
            if 'planning_summary' not in p:
                result['matchup_analysis']=[{'player':d['player'],'skill_ids':[s['skill_id'] for s in d['skills']],
                    'threat_or_synergy':'按血线与技能条件比较。','response_plan':'响应后重新核算。'} for d in p['skill_dossiers']]
            if invalid and 'planning_summary' not in p:result['routes'][0]['first_candidate_id']='FAKE'
            return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(result)}}]}
        return ModelPolicy(ChatProvider(AIConfig('https://example.com/v1','fake',max_calls=budget),complete),
                           RuleLibrary(Path(__file__).resolve().parents[1]/'generals'))
    def test_plan_then_choice_and_audit_not_scripted_selection(self):
        s=simulation();p=self.policy();choices=s.legal_actions('P1');before=deepcopy(s.state)
        a,m=p.choose(s.state,'P1',choices)
        self.assertEqual(p.provider.calls,2);self.assertEqual(a,choices[-1]);self.assertEqual(s.state,before)
        self.assertIn('planning_summary',m);self.assertIn('planning_call',m)
        self.assertEqual(self.packets[0]['reward_objective']['terminal_reward']['team_win'],1)
        self.assertEqual([r['tier'] for r in self.packets[1]['reward_objective']['priority_order']],[1,2,3])
        self.assertEqual(self.packets[1]['planning_summary'],m['planning_summary'])
    def test_plan_invalid_id_stops_before_decision(self):
        s=simulation();p=self.policy(invalid=True)
        with self.assertRaises(AIError):p.choose(s.state,'P1',s.legal_actions('P1'))
        self.assertEqual(p.provider.calls,1)
    def test_reserve_budget_for_both_calls(self):
        s=simulation();p=self.policy(budget=1)
        with self.assertRaises(AIBudgetExhausted):p.choose(s.state,'P1',s.legal_actions('P1'))
        self.assertEqual(p.provider.calls,0)
    def test_only_teammate_intent_shared_not_enemy_intent(self):
        s=simulation();p=self.policy();p.intent={'P2':'敌方秘密计划','P4':'队友集中进攻'}
        p.choose(s.state,'P1',s.legal_actions('P1'))
        self.assertEqual(self.packets[0]['teammate_intents'],{'P4':'队友集中进攻'})
        self.assertNotIn('敌方秘密计划',json.dumps(self.packets[0],ensure_ascii=False))
    def test_recent_public_reward_feedback_reaches_planning_and_choice(self):
        from decision_engine.reward import public_snapshot
        s=simulation();p=self.policy();before=public_snapshot(s.state);after=deepcopy(before)
        after['P2']['alive']=False
        p.record_settled_transition(before,after,s.state['teams'],actor='P4')
        p.choose(s.state,'P1',s.legal_actions('P1'))
        for packet in self.packets:
            r=packet['recent_team_outcome']['result']
            self.assertEqual(r['enemy_eliminated'],['P2']);self.assertEqual(r['terminal_reward'],0)
            self.assertNotIn('hands',r);self.assertNotIn('deck',r)
    def test_new_observation_replans_without_reusing_old_ids(self):
        s=simulation();p=self.policy();p.choose(s.state,'P1',s.legal_actions('P1'))
        s.state['hands']['P1'].append({'uid':'new','name':'闪'});s._counts()
        p.choose(s.state,'P1',s.legal_actions('P1'))
        self.assertEqual(p.provider.calls,4);self.assertNotIn('planning_summary',self.packets[2])
        self.assertIn('new',json.dumps(self.packets[2]['visible_state']['visible_hands']['P1']))
    def test_distinct_routes_and_preference_are_validated(self):
        r=plan(['a','b']);r['routes'][1]['first_candidate_id']='a'
        with self.assertRaises(ValueError):validate_plan(r,['a','b'])
        r=plan(['a','b']);r['preferred_candidate_id']='c'
        with self.assertRaises(ValueError):validate_plan(r,['a','b'])
    def test_context_deduplicates_without_ranking_or_dropping_ids(self):
        rows=[{'candidate_id':i,'actor':'P1','paid_cards':[],'resource_exchange':['换牌不净增牌数'],'affected_players':[]} for i in ['a','b']]
        groups=compact_context(rows);self.assertEqual(len(groups),1)
        self.assertEqual(groups[0]['candidate_ids'],['a','b']);self.assertNotIn('score',groups[0])
    def test_reasoning_mode_requests_and_records_evidence_without_raw_trace(self):
        captured=[]
        def complete(payload):
            captured.append(payload)
            return {'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}',
                'reasoning_content':'private reasoning text'}}]}
        p=ChatProvider(AIConfig('https://api.deepseek.com/v1','fake'),complete)
        p.complete([],max_output_tokens=4096,reasoning=True)
        self.assertEqual(captured[0]['thinking'],{'type':'enabled'})
        self.assertEqual(captured[0]['reasoning_effort'],'high')
        self.assertNotIn('temperature',captured[0])
        self.assertTrue(p.last_metadata['reasoning_observed'])
        self.assertNotIn('private reasoning text',json.dumps(p.last_metadata))
    def test_single_action_does_not_call_planner(self):
        s=simulation();p=self.policy()
        _,metadata=p.choose(s.state,'P1',[s.legal_actions('P1')[0]])
        self.assertEqual(metadata['source'],'forced_rule');self.assertEqual(p.provider.calls,0)
    def test_both_stages_receive_high_reasoning_budget(self):
        p=self.policy();s=simulation();payloads=[];completion=p.provider.completion
        def capture(payload):payloads.append(payload);return completion(payload)
        p.provider.completion=capture
        p.choose(s.state,'P1',s.legal_actions('P1'))
        self.assertEqual([r['max_tokens'] for r in payloads],[32768,32768])
    def test_unknown_real_reasoning_provider_cannot_silently_disable_thinking(self):
        p=ChatProvider(AIConfig('https://example.com/v1','fake'))
        with self.assertRaises(AIError):p.complete([],reasoning=True)
        self.assertEqual(p.calls,0)
    def test_direct_reasoning_request_uses_full_budget(self):
        captured=[]
        def complete(payload):
            captured.append(payload)
            return {'choices':[{'finish_reason':'stop','message':{'content':'{}'}}]}
        p=ChatProvider(AIConfig('https://api.deepseek.com/v1','fake'),complete)
        p.complete([],reasoning=True)
        self.assertEqual(captured[0]['max_tokens'],32768)
    def test_environment_controls_validated_without_secret_output(self):
        from unittest.mock import patch
        with patch.dict('os.environ',{'SGS_AI_API_KEY':'fake','SGS_AI_BASE_URL':'https://api.deepseek.com/v1',
                 'SGS_AI_REASONING_EFFORT':'max','SGS_AI_REASONING_MAX_TOKENS':'65536','SGS_AI_REASONING_TIMEOUT':'180'}):
            config=AIConfig.from_env()
            self.assertEqual(config.reasoning_effort,'max');self.assertEqual(config.reasoning_max_tokens,65536)
            self.assertEqual(config.reasoning_timeout_seconds,180)
        with patch.dict('os.environ',{'SGS_AI_API_KEY':'fake','SGS_AI_BASE_URL':'https://api.deepseek.com/v1','SGS_AI_REASONING_TIMEOUT':'invalid'}):
            with self.assertRaises(AIError):AIConfig.from_env()

if __name__=='__main__':unittest.main()

