"""Opt-in Fast/Detect/Branch/Judge pilot, bounded calls and wall-clock deadline."""
from copy import deepcopy
from dataclasses import replace
from queue import Queue, Empty
from threading import Thread
import json,time
from .model_policy import AIError,visible_information
from .matchup import skill_dossiers
from .knowledge import default_knowledge
from .action_evaluator import evaluate_actions,validate_consistency

BRANCH='''你只审查一个给定合法候选，不生成整回合脚本。依据原始技能、可见状态与MISTAKES检查支付→当前响应/伤害→濒死/救援→未来触发的时序，以及对方响应反击。知识标签是策略推断，不是硬规则。未知牌保持未知。
返回JSON，恰含candidate_id、benefit、risk、immediate_survival、future_reward_timing五个字符串，后四项各最多120字。不返回长推理过程。'''
JUDGE='''你是三国杀2v2当前动作的裁判。比較两个候选分析与初稿，原始规则、当前状态、MISTAKES优先。核对当前生存条件和未来收益时点；已用牌不会因使用者手牌被弃而撤销。可以选择任意给定合法候选，可承担有依据的战略风险，不能无依据预支未来收益。
返回JSON，恰含candidate_id、action_type、target_ids、reason_short、team_intent、checked_patterns、immediate_survival、future_reward_timing、avoid_actions。checked_patterns是本次检查的错误模式ID数组；avoid_actions是明确避免的候选ID数组，不能含所选ID。action_type和target_ids复制所选候选字段。四个说明字符串各不超过120字，不返回思维过程。'''

class AdaptiveDecision:
    def __init__(self,fast_policy,review_provider_factory,max_calls=8,action_budget_seconds=7):
        self.fast=fast_policy;self.factory=review_provider_factory
        self.max_calls=max_calls;self.used_calls=0;self.budget=action_budget_seconds;self.audit=[]

    def _reserve(self,count):
        if self.used_calls+count>self.max_calls:raise AIError('adaptive_call_budget_exhausted')
        self.used_calls+=count

    def choose(self,state,actor,candidates,public_history=None):
        start=time.monotonic();deadline=start+self.budget
        if not candidates:raise AIError('no_legal_candidates')
        visible=visible_information(state,actor,public_history)
        dossiers=skill_dossiers(visible,self.fast.library)
        knowledge=default_knowledge().context(visible,candidates,dossiers)
        previous_intent=deepcopy(self.fast.intent)
        if len(candidates)>1:self._reserve(1)
        # This is provisional until the risk gate passes; no action is executed here.
        original_config=self.fast.provider.config
        self.fast.provider.config=replace(original_config,action_budget_seconds=min(original_config.action_budget_seconds,self.budget),timeout_seconds=min(original_config.timeout_seconds,self.budget))
        try:provisional,metadata=self.fast.choose(deepcopy(state),actor,deepcopy(candidates),public_history)
        finally:self.fast.provider.config=original_config
        if time.monotonic()>deadline:
            self.fast.intent=previous_intent
            raise AIError('adaptive_action_deadline_exceeded')
        triggered=[r for r in knowledge['MISTAKES'] if r['severity'] in {'CRITICAL','HIGH'} and provisional['candidate_id'] in r['candidate_ids']]
        if not triggered:
            metadata['adaptive']={'path':'fast','calls':int(len(candidates)>1),'elapsed_ms':round((time.monotonic()-start)*1000)}
            return provisional,metadata
        # Critical provisional intent must not reach a teammate before Judge accepts it.
        self.fast.intent=previous_intent
        if self.fast.audit:self.fast.audit[-1]['decision_phase']='provisional_review_required'
        remaining=deadline-time.monotonic()
        if remaining<1 or metadata.get('source')!='llm':raise AIError('critical_review_unavailable')
        self._reserve(3)  # Two independent branch calls + one judge; no automatic retries.
        alternatives=[a for a in candidates if a['candidate_id']!=provisional['candidate_id']]
        # Diversity sampling only, not a utility score or declaration that an alternative wins.
        alternative=next((a for a in alternatives if a.get('effective_card_name')==provisional.get('effective_card_name') and a.get('targets')!=provisional.get('targets')),alternatives[0])
        branches=[provisional,alternative];queue=Queue();providers=[]
        base={'visible_state':visible,'skill_dossiers':[{k:deepcopy(d[k]) for k in ('player','general_id','relation','skills','mechanism_notes') if k in d} for d in dossiers],
              'decision_knowledge':knowledge}
        for d in base['skill_dossiers']:
            if visible['players'][d['player']].get('skill_state')=='none_confirmed_fixture':
                d['skills']=[];d['fixture_note']='测试明确无技能'
        # Reviews inherit the same card wording and user-confirmed timing as Fast.
        original_packet=next((r['visible_request'] for r in reversed(self.fast.audit) if 'visible_request' in r),{})
        for key in ('card_rules','confirmed_rule_supplements','response_focus','attack_risk_context'):
            if key in original_packet:base[key]=deepcopy(original_packet[key])
        def analyse(action,provider):
            try:
                result=provider.complete([{'role':'system','content':BRANCH},{'role':'user','content':json.dumps({**base,'candidate':action},ensure_ascii=False,separators=(',',':'))}],reasoning=False,max_output_tokens=350)
                if not isinstance(result,dict) or set(result)!={'candidate_id','benefit','risk','immediate_survival','future_reward_timing'} or result['candidate_id']!=action['candidate_id'] or any(not isinstance(v,str) or not v.strip() or len(v)>180 for v in result.values()):raise AIError('invalid_branch_analysis')
                queue.put(('ok',result,deepcopy(provider.last_metadata)))
            except Exception as error:queue.put(('error',str(error),{}))
        config=replace(self.fast.provider.config,max_calls=1,realtime_actions=False,timeout_seconds=remaining,reasoning_timeout_seconds=remaining)
        for index,action in enumerate(branches):
            provider=self.factory('branch_'+str(index),config);providers.append(provider)
        branch_started=time.monotonic()
        for action,provider in zip(branches,providers):Thread(target=analyse,args=(deepcopy(action),provider),daemon=True).start()
        analyses=[];branch_metadata=[]
        for _ in branches:
            try:status,value,info=queue.get(timeout=max(.001,deadline-time.monotonic()))
            except Empty:raise AIError('adaptive_branch_deadline_exceeded') from None
            if status!='ok':raise AIError('adaptive_branch_failed: '+value)
            analyses.append(value);branch_metadata.append(info)
        branch_ms=round((time.monotonic()-branch_started)*1000)
        remaining=deadline-time.monotonic()
        if remaining<.2:raise AIError('adaptive_judge_deadline_exceeded')
        provider=self.factory('judge',replace(config,timeout_seconds=remaining,reasoning_timeout_seconds=remaining))
        result=provider.complete([{'role':'system','content':JUDGE},{'role':'user','content':json.dumps({**base,'legal_candidates':candidates,'provisional':metadata,'branch_analyses':analyses},ensure_ascii=False,separators=(',',':'))}],reasoning=False,max_output_tokens=400)
        expected={'candidate_id','action_type','target_ids','reason_short','team_intent','checked_patterns','immediate_survival','future_reward_timing','avoid_actions'}
        if not isinstance(result,dict) or set(result)!=expected:raise AIError('invalid_judge_schema')
        action=next((a for a in candidates if a['candidate_id']==result['candidate_id']),None)
        if not action or result['action_type']!=action['type'] or result['target_ids']!=action.get('targets',[]):raise AIError('judge_action_mismatch')
        checks=result['checked_patterns'];avoid=result['avoid_actions'];ids={a['candidate_id'] for a in candidates}
        pattern_ids={r['pattern_id'] for r in knowledge['MISTAKES']}
        if not isinstance(checks,list) or any(not isinstance(v,str) or v not in pattern_ids for v in checks) or not {r['pattern_id'] for r in triggered}<=set(checks):raise AIError('judge_omitted_required_check')
        if not isinstance(avoid,list) or any(not isinstance(v,str) or v not in ids for v in avoid) or action['candidate_id'] in avoid:raise AIError('judge_self_contradiction')
        if any(not isinstance(result[k],str) or not result[k].strip() or len(result[k])>180 for k in ('reason_short','team_intent','immediate_survival','future_reward_timing')):raise AIError('invalid_judge_explanation')
        if time.monotonic()>deadline:raise AIError('adaptive_action_deadline_exceeded')
        # Target/type and avoid sets above are mechanically checked. Prose checks are limited.
        base_choice={k:result[k] for k in ('candidate_id','reason_short','team_intent')}
        try:validate_consistency(base_choice,action,visible,evaluate_actions(visible,candidates,dossiers))
        except ValueError as error:raise AIError(str(error)) from None
        self.fast.intent[actor]=result['team_intent']
        audit={'actor':actor,'knowledge':knowledge,'provisional':metadata,'branch_analyses':analyses,'branch_metadata':branch_metadata,
               'decision':result,'judge_provider':deepcopy(provider.last_metadata),'branch_parallel_ms':branch_ms,'elapsed_ms':round((time.monotonic()-start)*1000)}
        self.audit.append(deepcopy(audit))
        return deepcopy(action),{'source':'llm',**result,'adaptive':{'path':'branch_judge','calls':4,'branch_parallel_ms':branch_ms,'elapsed_ms':audit['elapsed_ms']}}
