import json
import unittest
from copy import deepcopy
from pathlib import Path
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy,AIError,AIBudgetExhausted,visible_information
from decision_engine.rules import RuleLibrary
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator
from test_skills_resolution import simulation,state

ROOT=Path(__file__).resolve().parents[1]

def response(result):
    return {'model':'fake-model','choices':[{'finish_reason':'stop','message':{'content':json.dumps(result)}}],
            'usage':{'prompt_tokens':10,'completion_tokens':10,'total_tokens':20}}

class ModelPolicyTests(unittest.TestCase):
    def policy(self,reply=None):
        def complete(payload):
            packet=json.loads(payload['messages'][1]['content'])
            result=reply or {'candidate_id':packet['legal_candidates'][-1]['candidate_id'],'reason_short':'保留闪，先过牌。','team_intent':'集中攻击黄忠。'}
            return response(result)
        return ModelPolicy(ChatProvider(AIConfig('https://example.com/v1','test-key',max_calls=2),complete),RuleLibrary(ROOT/'generals'),planning=False)
    def test_actual_choice_from_model_not_heuristic(self):
        sim=simulation('zhang_fei');p=self.policy()
        options=sim.legal_actions('P1')
        a,metadata=p.choose(sim.state,'P1',options)
        self.assertEqual(a,options[-1]);self.assertEqual(metadata['source'],'llm')
        self.assertEqual(metadata['usage']['total_tokens'],20)
    def test_single_call_keeps_high_thinking_without_separate_planner(self):
        received=[]
        def complete(payload):
            received.append(payload);packet=json.loads(payload['messages'][1]['content'])
            return response({'candidate_id':packet['legal_candidates'][0]['candidate_id'],'reason_short':'比较团队收益后选择。','team_intent':'保护队友。'})
        config=AIConfig('https://example.com/v1','test-key',max_calls=1,reasoning_protocol='deepseek')
        p=ModelPolicy(ChatProvider(config,complete),RuleLibrary(ROOT/'generals'),planning=False,reasoning=True)
        sim=simulation();_,metadata=p.choose(sim.state,'P1',sim.legal_actions('P1'))
        self.assertEqual(len(received),1);self.assertEqual(received[0]['thinking'],{'type':'enabled'})
        self.assertEqual(received[0]['reasoning_effort'],'high');self.assertTrue(metadata['thinking_enabled'])
    def test_no_hidden_hands_or_future_deck(self):
        s=initial_state(20261005);view=visible_information(s,'P2')
        text=json.dumps(view)
        self.assertEqual(set(view['visible_hands']),{'P2','P3'})
        for pid in ('P1','P4'):
            for card in s['hands'][pid]:self.assertNotIn(card['uid'],text)
        for card in s['deck']:self.assertNotIn(card['uid'],text)
        self.assertNotIn('deck',view);self.assertNotIn('hands',view)
    def test_observer_never_invents_teammate_hand(self):
        s=state();v=visible_information(s,'P1')
        self.assertEqual(set(v['visible_hands']),{'P1'})
    def test_invalid_candidate_rejected(self):
        sim=simulation();p=self.policy({'candidate_id':'NONEXISTENT','reason_short':'x','team_intent':'y'})
        with self.assertRaises(AIError):p.choose(sim.state,'P1',sim.legal_actions('P1'))
    def test_extra_action_fields_rejected(self):
        sim=simulation();p=self.policy({'candidate_id':'A000','reason_short':'x','team_intent':'y','targets':['P3']})
        with self.assertRaises(AIError):p.choose(sim.state,'P1',sim.legal_actions('P1'))
    def test_budget_no_extra_network_requests(self):
        p=self.policy();sim=simulation()
        for _ in range(2):p.choose(sim.state,'P1',sim.legal_actions('P1'))
        with self.assertRaises(AIBudgetExhausted):p.choose(sim.state,'P1',sim.legal_actions('P1'))
        self.assertEqual(p.provider.calls,2)
    def test_forced_rule_does_not_call_model(self):
        p=self.policy();sim=simulation()
        options=[sim.legal_actions('P1')[0]]
        _,m=p.choose(sim.state,'P1',options)
        self.assertEqual(m['source'],'forced_rule');self.assertEqual(p.provider.calls,0)
    def test_policy_does_not_mutate_game_facts(self):
        sim=simulation();before=deepcopy(sim.state);p=self.policy()
        p.choose(sim.state,'P1',sim.legal_actions('P1'))
        self.assertEqual(before,sim.state)
    def test_secret_not_logged(self):
        p=self.policy();sim=simulation();p.choose(sim.state,'P1',sim.legal_actions('P1'))
        self.assertNotIn('test-key',json.dumps(p.audit));self.assertNotIn('test-key',repr(p.provider.config))
    def test_core_model_choice_and_duplicate_cache(self):
        from test_engine import fixture,NOW
        from decision_engine.engine import DecisionEngine
        p=self.policy();engine=DecisionEngine(model_policy=p)
        m=fixture();d=engine.recommend_latest(m,NOW)
        self.assertEqual(d['payload']['decision_source']['source'],'llm')
        m['request_id']='new-request'
        again=engine.recommend_latest(m,NOW)
        self.assertEqual(again['request_id'],'new-request')
        self.assertEqual(again['payload']['action'],d['payload']['action'])
        self.assertEqual(p.provider.calls,1)
    def test_invalid_model_selection_stops_without_heuristic_move(self):
        from test_engine import fixture,NOW
        from decision_engine.engine import DecisionEngine
        p=self.policy({'candidate_id':'BAD','reason_short':'x','team_intent':'y'})
        d=DecisionEngine(model_policy=p).recommend_latest(fixture(),NOW)
        self.assertEqual(d['payload']['status'],'model_error')
        self.assertEqual(d['payload']['decision_source']['source'],'llm_failed')
        self.assertIsNone(d['payload']['action'])
    def test_new_observation_supplies_public_reward_feedback(self):
        from test_engine import fixture,NOW
        from decision_engine.engine import DecisionEngine
        p=self.policy();p.provider.config.max_calls=3;engine=DecisionEngine(model_policy=p);m=fixture()
        engine.recommend_latest(m,NOW)
        m['observation_revision']+=1
        context=m['payload'].get('matchinfo',m['payload'].get('context'))
        context['players']['P2']['alive']=False;context['players']['P2']['hp']=0
        engine.recommend_latest(m,NOW)
        feedback=p.audit[-1]['visible_request']['recent_team_outcome']['result']
        self.assertEqual(feedback['enemy_eliminated'],['P2'])
        self.assertEqual(feedback['terminal_reward'],0)
        m['session_id']='new-session'
        engine.recommend_latest(m,NOW)
        self.assertIsNone(p.audit[-1]['visible_request']['recent_team_outcome'])
    def test_invalid_endpoint(self):
        with self.assertRaises(AIError):ChatProvider(AIConfig('https://user:password@example.com','test'))
        with self.assertRaises(AIError):ChatProvider(AIConfig('http://example.com','test'))
    def test_timeout_keeps_failure_without_claiming_zero_usage(self):
        def timeout(payload):raise TimeoutError()
        provider=ChatProvider(AIConfig('https://api.deepseek.com/v1','test'),timeout)
        with self.assertRaises(AIError):provider.complete([],reasoning=True)
        self.assertEqual(provider.failures[0]['request_number'],1)
        self.assertTrue(provider.failures[0]['thinking_enabled'])
        self.assertTrue(provider.failures[0]['usage_unknown'])

class ChainAlcoholTests(unittest.TestCase):
    def pick(self,sim,card,kind='use_card',targets=None):
        return next(a for a in sim.legal_actions('P1') if a['type']==kind and a.get('effective_card_name')==card
                    and (targets is None or a['targets']==targets))
    def test_recast_is_not_use_and_draws_one(self):
        s=simulation().state;s['hands']['P1']=[{'uid':'chain','name':'铁索连环'}]
        sim=ResolutionSimulator(s);sim.apply(self.pick(sim,'铁索连环','recast_card'))
        self.assertEqual(len(sim.state['hands']['P1']),1)
        self.assertEqual(sim.state['hands']['P1'][0]['uid'],'D0')
        self.assertFalse(any(e['timing_id']=='card_using' for e in sim.events))
    def test_wine_fire_chain_two_targets(self):
        s=simulation('zhang_fei').state
        s['hands']['P1']=[{'uid':'chain','name':'铁索连环'},{'uid':'wine','name':'酒'},{'uid':'fire','name':'火杀'}]
        sim=ResolutionSimulator(s)
        sim.apply(self.pick(sim,'铁索连环',targets=['P2','P3']))
        sim.apply(self.pick(sim,'酒'))
        self.assertEqual(sim.state['alcohol_used'],1)
        sim.apply(self.pick(sim,'火杀',targets=['P2']))
        sim.apply(next(a for a in sim.legal_actions('P2') if a['type']=='decline_response'))
        self.assertEqual(sim.state['players']['P2']['hp'],1)
        self.assertEqual(sim.state['players']['P3']['hp'],1)
        self.assertFalse(sim.state['players']['P2']['chained']);self.assertFalse(sim.state['players']['P3']['chained'])
        self.assertNotIn('P1',sim.state['drunk'])
    def test_wine_not_reapplied_to_second_slash(self):
        s=simulation('zhang_fei').state;s['hands']['P1']=[{'uid':'wine','name':'酒'},{'uid':'s1','name':'杀'},{'uid':'s2','name':'杀'}]
        sim=ResolutionSimulator(s);sim.apply(self.pick(sim,'酒'))
        for _ in range(2):
            sim.apply(self.pick(sim,'杀',targets=['P2']))
            sim.apply(next(a for a in sim.legal_actions('P2') if a['type']=='decline_response'))
        self.assertEqual(sim.state['players']['P2']['hp'],0)
    def test_dying_resolves_before_chain_transfer(self):
        s=simulation().state;s['hands']['P1']=[{'uid':'fire','name':'火杀'}]
        s['players']['P2']['hp']=1;s['players']['P2']['chained']=True;s['players']['P3']['chained']=True
        sim=ResolutionSimulator(s);sim.apply(self.pick(sim,'火杀',targets=['P2']))
        sim.apply(next(a for a in sim.legal_actions('P2') if a['type']=='decline_response'))
        self.assertEqual(sim.state['players']['P3']['hp'],3)
        while sim.state['response_window']['active']:
            actor=sim.state['response_window']['actor'];sim.apply(next(a for a in sim.legal_actions(actor) if a['type']=='decline_response'))
        self.assertEqual(sim.state['players']['P3']['hp'],2)
        times=[e['timing_id'] for e in sim.events]
        death=times.index('player_died')
        hits=[i for i,e in enumerate(sim.events) if e['timing_id']=='damage_after' and e['target']=='P3']
        self.assertGreater(hits[0],death)

if __name__=='__main__':unittest.main()
