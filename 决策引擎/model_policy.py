"""Model chooses one legal candidate; game facts and rules never come from model text."""
from copy import deepcopy
from dataclasses import dataclass, field, replace
from queue import Queue, Empty
from threading import Thread
import json
import os
import time
import urllib.request
import urllib.error
from urllib.parse import urlsplit
from .tricks import TRICKS
from .action_context import exchange_context
from .planning import PLANNER_INSTRUCTION,validate_plan,compact_context
from .team_value import team_accounts
from .matchup import skill_dossiers,matchup_facts
from .reward import reward_contract,settled_reward
from .key_resources import key_resource_context
from .hand_combos import hand_combo_hints
from .decision_packet import compact_decision_packet
from .lean_packet import lean_decision_packet
from .attack_risk import attack_risk_context
from .action_evaluator import evaluate_actions,validate_consistency
from .hand_utilization import hand_utilization_context,TRIAL_INSTRUCTION

SYSTEM = '''你是三国杀2v2玩家，目标是我方团队获胜。只能依据给定可见事实与合法候选作决策。
先核对attack_risk_context：攻击收益须扣除对手合理响应会触发的反击、回复、摸牌或改判收益。出杀逼闪不自动有利，多刀不自动应当连续攻击；敌人已展示反击后要更新评估。对高风险目标出杀须在摘要中给出承担风险的局势依据，比较改打另一敌人、先拆顺和停手，不把未知闪当确定无闪。
决策标准是局势下的团队获胜机会，不是能出牌就出、不以过牌量或个人存活单独排序。优先核查能结束对局的机会和我方被击杀的威胁；比较对方合理反制后的结果。允许蓄牌、停手、集中击杀、牺牲资源或合理自伤，但必须解释怎样提高团队胜机。
敌方手牌和牌堆顺序未知，不能声称知道敌方没有闪、桃或无懈。不要把理想爆发当确定命中。
自己与队友的手牌在本模式可见；按双方回合顺序考虑集中进攻、保留防御、救援与资源分配。
可以先过牌、重铸一张铁索并保留另一张，观察新牌后再规划；不按使用牌数量奖励。
关注酒与下一杀、属性伤害与连环、指定目标后的手牌条件、阶段次数及放弃响应风险。
资源没有固定兑换率。比较付出、获得、后续能否利用和风险；摸牌、回血、过牌、破坏敌方资源都可能有价值，取决于当前局面。
不要仅以“寻找更优资源”放弃现成可用的牌；先比较直接使用与换牌怎样影响双方资源和后续进攻，允许合理制衡有用牌。
每一步核对自己、队友、敌人和真正受伤对象。action_context提供事实说明，不是分数或推荐；由你结合局面选择。
核对key_resource_context：关键牌须按技能组合和未来机会判断；弃牌、制衡、支付或出牌耗掉最后一张对应资源时，说明为何当前收益更好。不得把保留提示当强制规则，可靠获胜和必要救命仍优先。
伤害自己或队友并非禁止，但应有当前事实支持的技能收益、连环收益或其他明确用途；不能把自伤写成伤害敌人。
已经投入的成本不是继续亏损的理由。火攻展示不弃牌；若支付只会无收益地伤害自己，可放弃支付。
只选当前legal_candidates中的一个candidate_id，不能创造候选或输出整回合脚本。
技能原文只是辅助解释，legal_candidates是当前执行范围的唯一动作集合。
返回JSON对象，基础字段为candidate_id、reason_short、team_intent；动作确认字段按下方要求提供。
输出格式示例：{"candidate_id":"A000","reason_short":"说明当前动作的收益与风险。","team_intent":"我方下一步目标。"}
不要复制候选动作对象；不要输出type、actor、targets、card_uid或effective_card_name等动作字段。
reason_short用一句中文说明当前动作的关键收益和风险，不输出长推理过程。
team_intent是一句短的可修订团队目标。新摸牌、响应、窗口变化后重新决策。'''

class AIError(RuntimeError):pass
class AIBudgetExhausted(AIError):pass

@dataclass
class AIConfig:
    base_url: str
    api_key: str = field(repr=False)
    model: str = 'deepseek-flash'
    timeout_seconds: float = 20
    max_calls: int = 30
    max_output_tokens: int = 450
    reasoning_effort: str = 'high'
    reasoning_timeout_seconds: float = 120
    reasoning_max_tokens: int = 32768
    reasoning_protocol: str = 'auto'
    realtime_actions: bool = False
    action_budget_seconds: float = 10
    realtime_reasoning: bool = True
    compact_decisions: bool = False
    review_counterattacks: bool = False
    hand_utilization_trial: bool = False
    lean_decisions: bool = False
    knowledge_augmented: bool = False
    knowledge_scope: str = "window"

    @classmethod
    def from_env(cls, max_calls=30):
        key=os.environ.get('SGS_AI_API_KEY') or os.environ.get('DEEPSEEK_API_KEY')
        base=os.environ.get('SGS_AI_BASE_URL') or os.environ.get('DEEPSEEK_BASE_URL')
        if not key or not base:raise AIError('missing_model_configuration')
        try:
            config=cls(base_url=base,api_key=key,model=os.environ.get('SGS_AI_MODEL','deepseek-flash'),max_calls=max_calls,
                reasoning_effort=os.environ.get('SGS_AI_REASONING_EFFORT','high'),
                reasoning_timeout_seconds=float(os.environ.get('SGS_AI_REASONING_TIMEOUT','120')),
                reasoning_max_tokens=int(os.environ.get('SGS_AI_REASONING_MAX_TOKENS','32768')),
                reasoning_protocol=os.environ.get('SGS_AI_REASONING_PROTOCOL','auto'),realtime_actions=True,
                action_budget_seconds=7,realtime_reasoning=False,compact_decisions=True,lean_decisions=os.environ.get('SGS_AI_LEAN','0').strip().lower() in {'1','true','yes'},review_counterattacks=False,
                knowledge_augmented=os.environ.get('SGS_AI_KNOWLEDGE','0').strip().lower() in {'1','true','yes'})
        except ValueError:raise AIError('invalid_reasoning_configuration') from None
        if config.reasoning_effort not in {'low','high','max'} or not 0<config.reasoning_timeout_seconds<=600 or not 1024<=config.reasoning_max_tokens<=65536 or config.reasoning_protocol not in {'auto','deepseek','reasoning_effort'}:
            raise AIError('invalid_reasoning_configuration')
        return config

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        raise AIError('provider_redirect_rejected')

class ChatProvider:
    def __init__(self,config,completion=None):
        self.config=config;self.completion=completion;self.calls=0
        parsed=urlsplit(config.base_url)
        if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.scheme!='https' or not parsed.hostname:
            raise AIError('invalid_provider_endpoint')
        self.endpoint=config.base_url.rstrip('/')+'/chat/completions'
        self.last_metadata={}
        self.last_content = None
        self.total_usage = {"prompt_tokens":0,"completion_tokens":0,"total_tokens":0}
        self.failures = []

    def complete(self,messages,max_output_tokens=None,reasoning=False):
        if self.calls>=self.config.max_calls:raise AIBudgetExhausted('ai_call_budget_exhausted')
        protocol=self.config.reasoning_protocol
        official=urlsplit(self.endpoint).hostname=='api.deepseek.com'
        if reasoning and protocol=='auto' and not official and not self.completion:
            raise AIError('reasoning_provider_requires_explicit_protocol')
        self.calls+=1
        payload={'model':self.config.model,'messages':messages,'response_format':{'type':'json_object'},
                 'max_tokens':max_output_tokens or (self.config.reasoning_max_tokens if reasoning else self.config.max_output_tokens),'stream':False,'temperature':0.2}
        thinking=reasoning and (official or protocol in {'deepseek','reasoning_effort'})
        if urlsplit(self.endpoint).hostname=='open.bigmodel.cn':
            payload['thinking']={'type':'enabled' if reasoning else 'disabled'}
            thinking=reasoning
        elif official or protocol=='deepseek':
            payload['thinking']={'type':'enabled' if thinking else 'disabled'}
            if thinking:payload['reasoning_effort']=self.config.reasoning_effort
        elif thinking:payload['reasoning_effort']=self.config.reasoning_effort
        if thinking:payload.pop('temperature',None)
        timeout=self.config.reasoning_timeout_seconds if thinking else self.config.timeout_seconds
        started=time.monotonic()
        try:
            if self.completion:
                body=self.completion(payload)
            else:
                request=urllib.request.Request(self.endpoint,data=json.dumps(payload,ensure_ascii=False).encode(),
                    headers={'Authorization':'Bearer '+self.config.api_key,'Content-Type':'application/json'},method='POST')
                with urllib.request.build_opener(NoRedirect()).open(request,timeout=timeout) as response:
                    body=json.loads(response.read(2_000_000))
            usage=body.get('usage',{})
            for k in self.total_usage:
                if type(usage.get(k)) is int:self.total_usage[k]+=usage[k]
            self.last_usage=deepcopy(usage)
            choice=body['choices'][0]
            if choice.get('finish_reason')!='stop':
                self.failures.append({'request_number':self.calls,'error':'model_output_incomplete',
                    'finish_reason':choice.get('finish_reason'),'thinking_enabled':thinking,'usage':deepcopy(usage)})
                raise AIError('model_output_incomplete')
            self.last_content = choice['message']['content']
            if not isinstance(self.last_content,str):raise TypeError('non_string_model_content')
            normalized=self.last_content.strip()
            if normalized.startswith('```') and normalized.endswith('```'):
                normalized=normalized.split('\n',1)[1].rsplit('```',1)[0].strip()
            result=json.loads(normalized,strict=False)
            elapsed=time.monotonic()-started
            if elapsed>timeout:raise AIError('model_timeout')
            usage=body.get('usage',{})
            self.last_metadata={'requested_model':self.config.model,'returned_model':body.get('model'),
                                'thinking_enabled':thinking,'reasoning_observed':bool(choice['message'].get('reasoning_content') or choice['message'].get('reasoning')),
                                'reasoning_effort':self.config.reasoning_effort if thinking else None,
                                'request_number':self.calls,'elapsed_ms':round(elapsed*1000),
                                'usage':{k:deepcopy(usage[k]) for k in ('prompt_tokens','completion_tokens','total_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens','prompt_tokens_details','completion_tokens_details') if k in usage}}
            return result
        except urllib.error.HTTPError as error:
            self.failures.append({'request_number':self.calls,'error':f'provider_http_{error.code}',
                'thinking_enabled':thinking,'usage_unknown':True})
            raise AIError(f'provider_http_{error.code}') from None
        except (urllib.error.URLError,TimeoutError,OSError):
            self.failures.append({'request_number':self.calls,'error':'provider_unavailable_or_timeout',
                'thinking_enabled':thinking,'elapsed_ms':round((time.monotonic()-started)*1000),
                'usage_unknown':True})
            raise AIError('provider_unavailable_or_timeout') from None
        except (json.JSONDecodeError,TypeError,KeyError,IndexError):
            self.failures.append({'request_number':self.calls,'error':'invalid_provider_output',
                                  'content_length':len(self.last_content) if isinstance(self.last_content,str) else None,
                                  'content':self.last_content[:1000] if isinstance(self.last_content,str) else None,
                                  'prefix':self.last_content[:120] if isinstance(self.last_content,str) else None})
            raise AIError('invalid_provider_output') from None

def visible_information(state,actor,public_history=None):
    """Explicit allowlist. Never serialize simulation state and redact afterwards."""
    team=next(t for t in state['teams'] if actor in t)
    public_fields=('gender','alive','hp','max_hp','hand_count','general_id','skill_revision','skill_state','equipment','judgment','chained','initial_position','turn_disabled_nonlocked','zhichi_active','ji_qingshi_used','ji_empty_hand_seen','ji_qingjue_used','ji_skip_draw')
    players={pid:{k:deepcopy(p[k]) for k in public_fields if k in p} for pid,p in state['players'].items()}
    for pid,p in state['players'].items():
        if p.get('general_id')=='limited.谋刘赪':players[pid]['marks']={'椎':p.get('marks',{}).get('椎')}
    hands={actor:deepcopy(state['hands'][actor] if 'hands' in state else state.get('my_hand',[]))}
    # For runtime observations only explicitly supplied teammate_hand is accepted.
    if 'hands' in state:
        for pid in team:
            if pid!=actor:hands[pid]=deepcopy(state['hands'][pid])
    else:
        for pid,hand in state.get('teammate_hands',{}).items():
            if pid in team and pid!=actor:hands[pid]=deepcopy(hand)
    w=state.get('response_window',{})
    window_fields=('active','window_id','actor','source','target','required_operation','card_name','remaining','kind',
                   'source_hand_count_at_target_specified','target_hand_count_at_target_specified','equipment_choice','ignore_armor','armor_attempted','selected_cards',
                   'trick_choice','trick_name','effect_source','effect_targets','cancellation_active','revealed_card',
                   'skill_choice','followup_card','source_skill','pending_damage','revealed_cards',
                   'judge_card','judged_player','judgment_reason','qingshi_card_targets','qingshi_timing','qingshi_x','qingshi_other','cost_owner','cost_remaining')
    return {'actor':actor,'team':team,'players':players,'visible_hands':hands,
            'seat_order':deepcopy(state['seat_order']),'teams':deepcopy(state['teams']),
            'current_player':state['current_player'],'current_phase':state['current_phase'],
            'phase_id':state.get('phase_id'),'slash_used':state.get('slash_used'),
            'alcohol_used':state.get('alcohol_used'),'drunk':deepcopy(state.get('drunk',{})),
            'skill_counters':deepcopy(state.get('skill_counters',{})),
            'phase_skill_used':deepcopy(state.get('phase_skill_used',{})),
            'round_skill_used':deepcopy(state.get('round_skill_used',{})),'round_id':state.get('round_id'),
            'turn_damaged_roles':deepcopy(state.get('turn_damaged_roles',[])),
            'response_window':{k:deepcopy(w[k]) for k in window_fields if k in w},
            'public_history':deepcopy((public_history or [])[-20:]),
            'harvest_pool':deepcopy(state.get('harvest_pool',[])),
            'turn_skips':deepcopy(state.get('turn_skips',{})),
            'hidden_information':['enemy_hands','deck_order','future_draws']}

class ModelPolicy:
    def __init__(self,provider,library,planning=True,reasoning=None):
        self.provider=provider;self.library=library;self.intent={};self.audit=[];self.planning=planning;self.reward_feedback={}
        self.reasoning=planning if reasoning is None else reasoning
        self.route_guidance=None
        from .card_pool import CardPool
        from pathlib import Path
        self.card_rules=CardPool.load(Path(__file__).resolve().parents[1]/'卡牌数据/golden_2v2.json').by_name

    def record_settled_transition(self,before,after,teams,events=(),actor=None):
        for team in teams:
            self.reward_feedback[tuple(sorted(team))]={'actor':actor,'result':settled_reward(before,after,team,events),
                'scope':'最近一次实际推进的公开结果；不是此前整条计划的最终收益，也不预测尚未结算的响应。'}

    def choose(self,state,actor,candidates,public_history=None):
        if self.provider.config.realtime_actions:
            return self.choose_realtime(state,actor,candidates,public_history)
        return self._choose(state,actor,candidates,public_history)

    def choose_realtime(self,state,actor,candidates,public_history=None):
        started=time.monotonic()
        if not candidates:raise AIError('no_legal_candidates')
        ids=[c['candidate_id'] for c in candidates]
        if len(ids)!=len(set(ids)) or len(ids)>256:raise AIError('candidate_budget_or_identity_error')
        if len(candidates)==1:return self._choose(state,actor,candidates,public_history)
        # Isolate every mutable request object. A late response cannot overwrite
        # the real policy's intent, audit or game state after the deadline.
        budget=min(10,max(.05,self.provider.config.action_budget_seconds))
        wait_budget=max(.01,budget-.75)
        config=replace(self.provider.config,realtime_actions=False,
                       timeout_seconds=wait_budget,reasoning_timeout_seconds=wait_budget,
                       reasoning_effort='low',reasoning_max_tokens=1536,max_output_tokens=350)
        worker=ModelPolicy(ChatProvider(config,self.provider.completion),self.library,planning=False,reasoning=config.realtime_reasoning)
        worker.provider.calls=self.provider.calls
        worker.intent=deepcopy(self.intent);worker.reward_feedback=deepcopy(self.reward_feedback)
        worker.route_guidance=deepcopy(self.route_guidance)
        worker.action_deadline_at=started+wait_budget
        snapshot=deepcopy(state);options=deepcopy(candidates);history=deepcopy(public_history)
        outcome=Queue(maxsize=1)
        def run():
            try:outcome.put(('ok',worker._choose(snapshot,actor,options,history)))
            except Exception as exc:outcome.put(('error',str(exc)))
        self.provider.calls+=int(self.provider.calls<config.max_calls)
        Thread(target=run,daemon=True).start()
        try:
            status,result=outcome.get(timeout=max(.001,wait_budget-(time.monotonic()-started)))
        except Empty:status,result='error','action_deadline_exceeded'
        self.provider.calls=max(self.provider.calls,worker.provider.calls)
        if status=='ok':
            action,metadata=result
            self.intent=worker.intent;self.audit.extend(worker.audit)
            self.provider.last_metadata=deepcopy(worker.provider.last_metadata)
            self.provider.last_content=worker.provider.last_content
            for k,v in worker.provider.total_usage.items():self.provider.total_usage[k]+=v
        else:
            # Emergency action is explicit, legal and never presented as LLM reasoning.
            action=next((c for kind in ('end_play_phase','decline_response') for c in candidates if c.get('type')==kind),candidates[0])
            metadata={'source':'deadline_fallback','candidate_id':action['candidate_id'],
                      'reason_short':'限时内未取得有效模型决策，提交合法应急动作。',
                      'team_intent':self.intent.get(actor,''),'error':result,'usage_unknown':True}
            self.provider.failures.append(deepcopy(metadata))
            self.audit.append({'actor':actor,'decision':deepcopy(metadata)})
        metadata.update(action_elapsed_ms=round((time.monotonic()-started)*1000),action_deadline_ms=round(budget*1000))
        return deepcopy(action),metadata

    def _choose(self,state,actor,candidates,public_history=None):
        if not candidates:raise AIError('no_legal_candidates')
        ids=[c['candidate_id'] for c in candidates]
        if len(ids)!=len(set(ids)) or len(ids)>256:raise AIError('candidate_budget_or_identity_error')
        if len(candidates)==1:
            return deepcopy(candidates[0]),{'source':'forced_rule','reason_short':'当前只有一个合法动作。','team_intent':self.intent.get(actor,'')}
        rules=[]
        for pid,p in state['players'].items():
            if p.get('general_id'):
                e=self.library.get_general(p['general_id'],product_id='wechat_miniprogram_target',
                    ruleset_version='user_text_20261005',mode_id='2v2',skill_revision=p.get('skill_revision'))
                if e:rules.append({'player':pid,'general':e['display_name'],'skills':[{k:s[k] for k in ('display_name','rule_text')} for s in e['skills']]})
        visible=visible_information(state,actor,public_history)
        dossiers=skill_dossiers(visible,self.library)
        relevant={c['name'] for hand in visible['visible_hands'].values() for c in hand}
        relevant.update(c['name'] for p in visible['players'].values() for c in p.get('equipment',[]))
        relevant.update(c['name'] for p in visible['players'].values() for c in p.get('judgment',[]))
        relevant.update(c['name'] for c in visible['harvest_pool'])
        relevant.update(name for name in (visible['response_window'].get('card_name'),visible['response_window'].get('trick_name')) if name)
        relevant.update(a.get('effective_card_name') for a in candidates if a.get('effective_card_name'))
        card_rules=[{'card_name':name,'rule_text':self.card_rules[name]['rule_text']} for name in sorted(relevant) if name in self.card_rules]
        packet={'visible_state':visible,'rules':rules,'card_rules':card_rules,
                'reward_objective':reward_contract(),
                'recent_team_outcome':deepcopy(self.reward_feedback.get(tuple(sorted(visible['team'])))),
                'skill_dossiers':dossiers,'matchup_facts':matchup_facts(visible,candidates,dossiers),
                'planning_constraints':{
                    'counterspell':'无懈只反制锦囊效果或另一张无懈，不能抵消杀。',
                    'response_scope':'闪只能在自己的对应响应窗口打出，不能替队友闪杀。保护队友可通过击杀/控制敌人、合法无懈或桃救援；酒只能救自己，不能用酒救队友。队友手牌可见不等于可代用。',
                    'end_play':'结束出牌后仍需按当前体力弃牌；不能假设超上限手牌全部保留。',
                    'phase_counters':'检查当前技能次数与杀次数，已用制衡不可本阶段再次制衡。',
                    'hand_limit':max(0,visible['players'][actor]['hp']),
                    'excess_cards_now':max(0,len(visible['visible_hands'][actor])-max(0,visible['players'][actor]['hp']))},
                'identities':{'self':actor,'teammates':[p for p in visible['team'] if p!=actor],
                              'enemies':[p for p in visible['players'] if p not in visible['team']]},
                'action_context':compact_context(exchange_context(visible,candidates)),
                'key_resource_context':key_resource_context(visible,candidates,dossiers),
                'hand_combo_context':{d['player']:hint for d in dossiers if (hint:=hand_combo_hints(d))},
                'attack_risk_context':attack_risk_context(visible,candidates,dossiers),
                'team_benefit_accounts':team_accounts(visible,candidates),
                'teammate_intents':{p:self.intent[p] for p in visible['team'] if p!=actor and p in self.intent and visible['players'][p]['alive']},
                'intent_caution':'队友意图是上次决策的可修订目标，可能已过时；必须按当前局势检查，不能当作确定未来动作。',
                'legal_candidates':deepcopy(candidates),'previous_team_intent':self.intent.get(actor,''),
                'execution_limits':['no_dynamic_skills_or_extra_modifiers'],
                'enabled_tricks':sorted(TRICKS)}
        if any(p.get('general_id') in {'boundary.界张角','boundary.界甄姬'} for p in visible['players'].values()):
            packet['confirmed_rule_supplements']={
                'guidao':'用户本轮确认：打出黑色手牌或装备替换判定；界张角获得换下的原判定牌。替换牌成为最终判定牌。',
                'luoshen':'按库内文本：黑判获得并可继续；红判也获得，但停止。鬼道换成黑色后，甄姬获得替换牌，张角获得原牌。',
                'leiji':'仅界张角自己使用或打出闪触发；自己的八卦阵虚拟闪也触发。甄姬倾国闪不触发张角雷击。雷击是技能伤害，不能直接用闪或无懈抵消，鬼道可改判。',
                'team_attack':'合法杀可以指定队友；队友张角若用闪响应可发动雷击。仍须比较用杀和闪的成本、无闪或装备强中风险、敌方削牌及连环伤害，不能默认队友必有闪。'}
        if visible['response_window'].get('trick_choice')=='fire_pay':
            target=visible['response_window']['target']
            packet['response_focus']={'operation':'火攻支付或放弃','damage_target':target,
                'damage_target_relation':'自己' if target==actor else '队友' if target in visible['team'] else '敌方',
                'fact':f'弃同花色牌会伤害{target}，放弃则不伤害任何人；此前展示没有弃牌。'}
        if visible['response_window'].get('trick_choice')=='fire_show':
            packet['response_focus']={'operation':'火攻目标展示一张手牌',
                'fact':'当前仅展示，不弃牌、不支付；由火攻使用者在后续窗口决定是否弃同花色牌造成伤害。选择展示无懈不是打出无懈，也不是放弃响应。'}
        if (visible['response_window'].get('skill_choice')=='boundary_guidao' and
                visible['response_window'].get('judgment_reason')=='洛神'):
            packet['response_focus']={'operation':'鬼道替换洛神判定',
                'fact':'按已确认规则，改黑后甄姬获得替换牌且可继续洛神，张角获得原判定牌；红判虽由甄姬获得但洛神停止。比较转移黑牌与继续过牌的团队收益，不把改判一律当无收益或净损一牌。'}
        if visible['response_window'].get('skill_choice')=='draft_mouyi_target':
            packet['teammate_intents']={}
            packet['response_focus']={'operation':'独立谋弈选择','fact':'发动人的当前选择隐藏，不从其决策摘要、团队意图或内部帧推断。'}
        if any(p.get('general_id')=='ji.张春华' for p in visible['players'].values()):
            packet.setdefault('confirmed_rule_supplements',{})['ji_zhangchunhua']={'scope':'极张春华测试版','user_confirmed':'情逝在单目标指定后、响应前发动；双方各弃手牌或装备，不足全弃；X在发动时确定；该次牌实际造成伤害才摸X张。','simulator_interpretation':'每次用牌结算结束统一摸一次；绝决记录本回合非空手牌变为空，补牌不清除；清绝限定回复至1并跳过下次正常摸牌。ji_qingjue_used表示清绝已使用，true不能再自救。技能次数每个角色回合重置。','source_limit':'缺失的体力上限等由测试局面明确提供，不能当作来源属性。'}
        if self.provider.config.knowledge_augmented:
            from .knowledge import default_knowledge
            packet['decision_knowledge']=default_knowledge().context(visible,candidates,dossiers,scope=self.provider.config.knowledge_scope)
        if self.route_guidance:packet['conditional_route_context']=deepcopy(self.route_guidance)
        evaluation=evaluate_actions(visible,candidates,dossiers)
        packet['action_evaluation']=evaluation
        if self.provider.config.hand_utilization_trial:
            packet['hand_utilization_context']=hand_utilization_context(visible,candidates)
        planning_metadata=None
        if self.provider.config.compact_decisions:packet=compact_decision_packet(packet)
        if self.provider.config.lean_decisions:
            if self.planning or self.provider.config.review_counterattacks or self.provider.config.hand_utilization_trial:raise AIError('lean_mode_requires_single_tactical_choice')
            packet=lean_decision_packet(packet)
        if self.planning:
            if self.provider.config.max_calls-self.provider.calls<2:raise AIBudgetExhausted('ai_budget_requires_plan_and_choice')
            plan=self.provider.complete([{'role':'system','content':PLANNER_INSTRUCTION},
                {'role':'user','content':json.dumps(packet,ensure_ascii=False,separators=(',',':'))}],max_output_tokens=self.provider.config.reasoning_max_tokens,reasoning=True)
            try:validate_plan(plan,ids,dossiers)
            except ValueError as error:raise AIError(str(error)) from None
            planning_metadata=deepcopy(self.provider.last_metadata)
            packet['planning_summary']=plan
        final_system=SYSTEM+'''\n依据action_evaluation逐动作比较条件后果。HIGH_RISK须说明承担风险的收益并与safer_comparisons比较。未知概率不能当确定击杀。推荐返回candidate_id、reason_short、team_intent以及chosen_action_id、action_type、target_ids、avoid_actions；chosen_action_id必须复制该候选评估中的action_id，avoid_actions仅列明确避免的action_id或candidate_id，最多两个，不能含所选动作。reason_short和team_intent各不超过40字。''' +('''\n你现在选择当前一步。先核查planning_summary的方案是否混淆对象或假定未知牌，再比较它们；可修订规划并选择任意当前合法候选。
reason_short说明选择这条路线相对其他路线的关键理由。规划不是固定脚本，新信息后必须重新规划。''' if self.planning else '')
        if self.provider.config.hand_utilization_trial:final_system+=TRIAL_INSTRUCTION
        if self.provider.config.lean_decisions:
            final_system=SYSTEM+'''\n本次合法动作以legal_candidate_table列和索引值对提供，可还原每个候选的完整字段。只返回candidate_id、reason_short、team_intent三个字符串字段，不返回动作确认字段。两个说明各不超过40字。比较当前两三条路线；按规则结算顺序核对响应、反击、濒死救援、摸牌时机。不要先决定出牌再补理由。''' 
        if self.provider.config.knowledge_augmented:final_system+='\n先核查decision_knowledge.MISTAKES中的当前时序、支付与存活条件，再比较候选。SELF是自己玩法，ALLY是配合，ENEMY是反制；知识与标签不是硬规则。若依赖未来收益，说明当前结算如何撑过、收益何时才可发生。'
        if self.route_guidance:final_system+='\nconditional_route_context是后台有条件建议，可能过时。核对最新状态、技能次数与费用；自主比较其他路线，只选当前合法候选。'
        result=self.provider.complete([{'role':'system','content':final_system},
                                       {'role':'user','content':json.dumps(packet,ensure_ascii=False,separators=(',',':'))}],
                                       max_output_tokens=self.provider.config.reasoning_max_tokens if self.reasoning else None,reasoning=self.reasoning)
        def validate_choice(value):
            if not isinstance(value,dict) or set(value) not in ({'candidate_id','reason_short','team_intent'}, {'candidate_id','reason_short','team_intent','chosen_action_id','action_type','target_ids','avoid_actions'}):
                raise AIError('invalid_decision_schema')
            if any(not isinstance(value[k],str) for k in ('candidate_id','reason_short','team_intent')) or value['candidate_id'] not in ids:
                raise AIError('invalid_candidate_id')
            if not value['reason_short'].strip() or len(value['reason_short'])>250 or len(value['team_intent'])>250:
                raise AIError('invalid_decision_explanation')
            selected=next(c for c in candidates if c['candidate_id']==value['candidate_id'])
            try:validate_consistency(value,selected,visible,evaluation)
            except ValueError as error:raise AIError(str(error)) from None
            return selected
        action=validate_choice(result)
        risk_rows=packet.get('attack_risk_context',{}).get('enemy_counterattack_checks',[])
        triggered=[r for r in risk_rows if result['candidate_id'] in r['slash_candidates'] and not r['nonlocked_skills_disabled']]
        review=None
        if self.provider.config.review_counterattacks and triggered:
            proposed=deepcopy(result);first_call=deepcopy(self.provider.last_metadata)
            remaining=getattr(self,'action_deadline_at',float('inf'))-time.monotonic()
            if remaining<1:raise AIError('insufficient_time_for_counterattack_review')
            self.provider.config=replace(self.provider.config,timeout_seconds=min(self.provider.config.timeout_seconds,remaining))
            # A second LLM compares the same legal choices; no target is forbidden.
            observation=packet['visible_state']
            critique={'visible_state':{k:v for k,v in observation.items() if k!='public_history'},'skill_dossiers':packet['skill_dossiers'],
                      'legal_candidates':[{k:v for k,v in a.items() if k!='context'} for a in packet['legal_candidates']],
                      'attack_risk_context':packet['attack_risk_context'],
                      'card_rules':packet.get('card_rules',[]),'proposed_decision':proposed,
                      'confirmed_rule_supplements':packet.get('confirmed_rule_supplements',{})}
            result=self.provider.complete([{'role':'system','content':'''你是三国杀2v2当前行动的复核者，目标是团队获胜。敌方手牌未知，只能选择legal_candidates中的一个candidate_id，不创造动作。不要替初稿补理由。核对拟攻击的最坏合理响应及队友濒死成本，再与另一敌将的合法攻击、先拆顺或停手比较；鬼道获得原判定牌，支付黑牌不自动净损一牌。桃救回仍消耗团队资源，首次试探即可令队友濒死。比较相同杀打另一敌将能否免去反击成本；不能仅凭咆哮、逼闪或有桃救援认为出杀赚。根据完整技能、装备与当前可见状态决定，允许保留或更改初稿，不禁止任何目标。
返回JSON，仅含candidate_id、action_type、target_ids、reason_short、team_intent。action_type是所选候选的type，target_ids是所选候选的targets数组。candidate_id必须指向你真正选择的动作，不能保留初稿编号却写改打其他人。两个说明各不超过80字，说明选定动作与另一条路线的关键差异。不输出思维过程。'''},
                {'role':'user','content':json.dumps(critique,ensure_ascii=False,separators=(',',':'))}],max_output_tokens=350,reasoning=False)
            if not isinstance(result,dict) or set(result)!={'candidate_id','action_type','target_ids','reason_short','team_intent'}:
                raise AIError('invalid_counterattack_review_schema')
            reviewed_action=next((c for c in candidates if c['candidate_id']==result.get('candidate_id')),None)
            if not reviewed_action or result['action_type']!=reviewed_action['type'] or result['target_ids']!=reviewed_action.get('targets',[]):
                raise AIError('counterattack_review_action_mismatch')
            confirmed_action={'action_type':result.pop('action_type'),'target_ids':result.pop('target_ids')}
            action=validate_choice(result)
            review={'proposed_decision':proposed,'first_call':first_call,'confirmed_action':confirmed_action,'changed_choice':result['candidate_id']!=proposed['candidate_id']}
        self.intent[actor]=result['team_intent']
        metadata={'source':'llm',**result,**self.provider.last_metadata}
        if review:metadata['counterattack_review']=review
        if self.planning:metadata.update(planning_summary=plan,planning_call=planning_metadata)
        self.audit.append({'actor':actor,'visible_request':packet,'decision':deepcopy(metadata)})
        return deepcopy(action),metadata
