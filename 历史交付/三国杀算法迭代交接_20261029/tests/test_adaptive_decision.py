import json,time,unittest
from threading import Barrier
from pathlib import Path
from decision_engine.adaptive_decision import AdaptiveDecision
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy,AIError
from decision_engine.rules import RuleLibrary
from scripts.test_ji_background_pilot import cases

ROOT=Path(__file__).resolve().parents[1]
def body(value):return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(value,ensure_ascii=False)}}]}

class AdaptiveTests(unittest.TestCase):
    def policy(self,choice='A001',judge_mutation=None,limit=8):
        self.stages=[];barrier=Barrier(2)
        cfg=AIConfig('https://api.deepseek.com','test',max_calls=8,lean_decisions=True,compact_decisions=True,knowledge_augmented=True)
        def fast(payload):return body({'candidate_id':choice,'reason_short':'暂定当前动作','team_intent':'比较风险'})
        policy=ModelPolicy(ChatProvider(cfg,fast),RuleLibrary(ROOT/'generals'),planning=False,reasoning=False)
        def factory(stage,config):
            def complete(payload):
                self.stages.append(stage);p=json.loads(payload['messages'][-1]['content'])
                self.assertIn('card_rules',p)
                self.assertIn('ji_zhangchunhua',p['confirmed_rule_supplements'])
                if stage.startswith('branch'):
                    barrier.wait(2)
                    return body({'candidate_id':p['candidate']['candidate_id'],'benefit':'比较弃牌收益','risk':'弃唯一闪会先濒死','immediate_survival':'清绝已用，先看当前杀','future_reward_timing':'绝决回合结束，需要存活'})
                a=next(a for a in p['legal_candidates'] if a['candidate_id']=='A000')
                result={'candidate_id':'A000','action_type':a['type'],'target_ids':a['targets'],'reason_short':'保留闪应对当前杀','team_intent':'活过当前结算','checked_patterns':['FUTURE_REWARD_UNREACHABLE'],
                        'immediate_survival':'保留闪可响应','future_reward_timing':'存活后回合结束绝决','avoid_actions':['A001']}
                if judge_mutation:result.update(judge_mutation)
                return body(result)
            return ChatProvider(config,complete)
        return AdaptiveDecision(policy,factory,max_calls=limit,action_budget_seconds=7)
    def test_parallel_branches_and_final_legal_confirmation(self):
        case=cases()[1];controller=self.policy();action,metadata=controller.choose(case['snapshot'],'P1',case['legal_candidates'])
        self.assertEqual(action['candidate_id'],'A000');self.assertEqual(metadata['adaptive']['calls'],4)
        self.assertEqual(set(self.stages),{'branch_0','branch_1','judge'})
        self.assertEqual(controller.used_calls,4);self.assertEqual(len(controller.audit),1)
    def test_safe_choice_only_one_call(self):
        case=cases()[1];controller=self.policy('A000');_,metadata=controller.choose(case['snapshot'],'P1',case['legal_candidates'])
        self.assertEqual(metadata['adaptive']['path'],'fast');self.assertEqual(self.stages,[]);self.assertEqual(controller.used_calls,1)
    def test_action_mismatch_self_contradiction_missing_check_are_rejected(self):
        case=cases()[1]
        for mutation in ({'action_type':'activate_skill'},{'avoid_actions':['A000']},{'checked_patterns':[]}):
            with self.subTest(mutation=mutation),self.assertRaises(AIError):self.policy(judge_mutation=mutation).choose(case['snapshot'],'P1',case['legal_candidates'])
    def test_budget_does_not_execute_unreviewed_critical_choice(self):
        case=cases()[1];controller=self.policy(limit=1)
        controller.fast.intent['P1']='原有团队目标'
        with self.assertRaises(AIError):controller.choose(case['snapshot'],'P1',case['legal_candidates'])
        self.assertEqual(self.stages,[])
        self.assertEqual(controller.fast.intent['P1'],'原有团队目标')
    def test_wall_clock_deadline_also_applies_to_fast_path(self):
        case=cases()[1];controller=self.policy('A000');controller.budget=.01
        def slow_fast(payload):
            time.sleep(.03)
            return body({'candidate_id':'A000','reason_short':'保存防御','team_intent':'保命'})
        controller.fast.provider.completion=slow_fast
        with self.assertRaisesRegex(AIError,'deadline|timeout'):controller.choose(case['snapshot'],'P1',case['legal_candidates'])

if __name__=='__main__':unittest.main()
