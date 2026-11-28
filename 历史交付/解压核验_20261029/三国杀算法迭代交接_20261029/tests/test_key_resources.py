import unittest
from decision_engine.key_resources import resource_groups,key_resource_context,JIAO,ZHEN,SP,SP_HASH

def c(uid,name='杀',suit='spade',rank=2):return dict(uid=uid,name=name,suit=suit,rank=rank)
def fixture(gid=JIAO):
    v={'actor':'P4','team':['P1','P4'],'visible_hands':{'P4':[c('s9',rank=9),c('s10',rank=10),c('flash','闪','heart')]},
       'players':{'P4':{'alive':True,'hp':3,'equipment':[],'judgment':[]},'P1':{'alive':True,'equipment':[],'judgment':[]},
                  'P2':{'alive':True,'equipment':[],'judgment':[c('light','闪电')]}},'response_window':{'active':False}}
    ds=[{'player':'P4','general_id':gid,'execution_supported':gid!=SP,'source_sha256':SP_HASH}]
    return v,ds
def discard(uids):return {'candidate_id':'D0','type':'choose_cards','subcards':uids,'context':{'operation':'discard_card'}}

class KeyResourcesTests(unittest.TestCase):
    def test_spade_nine_lightning_and_high_rank_still_leiji(self):
        v,ds=fixture();r=key_resource_context(v,[],ds)['visible_player_resources'][0]
        groups={g['resource']:g for g in r['resources']}
        self.assertEqual(groups['lightning_three_damage']['card_uids'],['s9'])
        self.assertEqual(groups['leiji_two_damage']['count'],2)
        self.assertTrue(r['leiji_control_bundle_available'])
        self.assertEqual(r['lightning_judgments'],[{'player':'P2','relation':'enemy'}])
    def test_discard_last_flash_exposes_trigger_cost_without_forbidding(self):
        v,ds=fixture();r=key_resource_context(v,[discard(['flash'])],ds)
        g=r['candidate_opportunity_costs'][0]['resource_changes'][0]
        self.assertEqual((g['resource'],g['before'],g['after'],g['last_resource_removed']),('leiji_trigger',1,0,True))
        self.assertNotIn('recommended_candidate',r)
    def test_black_equipment_stays_guidao_but_leaves_qingguo(self):
        a={'candidate_id':'A1','type':'use_card','card_uid':'s9','effective_card_name':'青釭剑'}
        v,ds=fixture();v['visible_hands']['P4'][0]['name']='青釭剑'
        r=key_resource_context(v,[a],ds)
        self.assertFalse(r['candidate_opportunity_costs'])
        ds[0]['general_id']=ZHEN;r=key_resource_context(v,[a],ds)
        self.assertEqual(r['candidate_opportunity_costs'][0]['resource_changes'][0]['after'],1)
    def test_guidao_received_black_original_replenishes_resource(self):
        v,ds=fixture();v['visible_hands']['P4']=[c('s9')]
        v['response_window']={'active':True,'judge_card':c('old',rank=12)}
        a={'candidate_id':'A1','type':'play_card','subcards':['s9'],'source_skill':JIAO+'.skill_2'}
        r=key_resource_context(v,[a],ds)['candidate_opportunity_costs'][0]['resource_changes']
        self.assertEqual([x['resource'] for x in r],['lightning_three_damage'])
    def test_showing_fire_card_is_not_a_cost_but_payment_is(self):
        v,ds=fixture();v['response_window']={'active':True,'trick_choice':'fire_show'}
        a={'candidate_id':'A1','type':'choose_cards','subcards':['flash']}
        self.assertFalse(key_resource_context(v,[a],ds)['candidate_opportunity_costs'])
        v['response_window']['trick_choice']='fire_pay'
        self.assertTrue(key_resource_context(v,[a],ds)['candidate_opportunity_costs'])
    def test_staged_discard_accounts_for_previously_selected_cards(self):
        v,ds=fixture();a=discard(['s10']);a['context']['selected_cards']=['s9']
        r=key_resource_context(v,[a],ds)['candidate_opportunity_costs'][0]['resource_changes']
        self.assertTrue(next(x for x in r if x['resource']=='leiji_two_damage')['last_resource_removed'])
    def test_sp_text_hints_are_version_pinned_and_not_execution_claim(self):
        v,ds=fixture(SP);r=key_resource_context(v,[],ds)['visible_player_resources'][0]
        self.assertFalse(r['execution_supported'])
        g={g['resource']:g['count'] for g in r['resources']}
        self.assertEqual((g['longdan_slash'],g['longdan_dodge']),(2,1))
        ds[0]['source_sha256']='changed';self.assertFalse(key_resource_context(v,[],ds)['visible_player_resources'])
    def test_enemy_hidden_hands_not_in_profile(self):
        v,ds=fixture();ds.append({'player':'P2','general_id':JIAO,'execution_supported':True})
        self.assertEqual(len(key_resource_context(v,[],ds)['visible_player_resources']),1)
    def test_context_reaches_single_high_thinking_model_request(self):
        import json
        from pathlib import Path
        from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy
        from decision_engine.match_demo import initial_state
        from decision_engine.resolution import ResolutionSimulator
        from decision_engine.rules import RuleLibrary
        captured=[]
        def complete(payload):
            captured.append(json.loads(payload['messages'][-1]['content']))
            return {'model':'test','choices':[{'finish_reason':'stop','message':{'reasoning_content':'synthetic-test-marker',
                'content':json.dumps({'candidate_id':'A000','reason_short':'测试保留资源上下文。','team_intent':'测试。'})}}]}
        s=initial_state(20261006);s['players']['P4']['general_id']=JIAO;s['current_player']='P4'
        sim=ResolutionSimulator(s);provider=ChatProvider(AIConfig('https://api.deepseek.com/v1','test'),completion=complete)
        policy=ModelPolicy(provider,RuleLibrary(Path(__file__).resolve().parents[1]/'generals'),planning=False,reasoning=True)
        policy.choose(sim.state,'P4',sim.legal_actions('P4'))
        r=captured[0]['key_resource_context']['visible_player_resources']
        self.assertEqual(next(p for p in r if p['player']=='P4')['general_id'],JIAO)
        self.assertEqual(provider.calls,1)


if __name__=='__main__':unittest.main()
