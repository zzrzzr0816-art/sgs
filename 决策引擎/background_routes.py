"""Bounded model-authored advisory routes, never executable action scripts."""
from copy import deepcopy
from threading import Lock, Thread
import json
import time
from .model_policy import visible_information
from .matchup import skill_dossiers

INSTRUCTION='''你是三国杀2v2后台规划器。仅按可见状态与技能原文推理，敌人手牌和未来摸牌未知。
提供最多3条有条件的团队路线，比较主动技能的费用、响应、伤害后摸牌、濒死、回合结束触发与出牌顺序。
每条包含goal、when、resources、risks、replan_when五个短字符串。不能提供动作编号、固定执行脚本或假定敌人没有防御。
只返回JSON对象{"routes":[...]}，每个字符串最多120字。后续模型将按最新状态重新比较；你的建议没有执行权限。'''

FOCUSED_INSTRUCTION='''你只分析给定的一个决策窗口，不规划整回合或整局。
按完整技能原文与可见事实比较这个问题的两个方向；尤其核对费用先后、已使用牌是否继续结算、伤害后摸牌与濒死、限定技能是否已用。
不分析窗口之后的多条长路线，不猜敌人牌或未来摸牌，不枚举未来动作编号。
输出JSON对象{"routes":[{"goal":"窗口内的条件建议","when":"成立条件","resources":"关键成本","risks":"关键反例或不确定性","replan_when":"哪些变化会使判断失效"}]}。
只允许一条建议，每个字符串最多120字。该建议无执行权限，前台模型将结合最新合法候选重新判断。'''

def next_window_question(visible):
    """Choose analysis scope from explicit event/state; never choose a game action."""
    actor=visible['actor'];w=visible['response_window']
    if w.get('active') and w.get('actor')==actor:
        if w.get('skill_choice')=='ji_zch_offer':
            return '当前单目标牌已指定目标，响应前：发动或不发动情逝，哪种条件下更有利？只比较当前费用、响应与伤害结算，不规划后续回合。'
        return '只分析当前响应/技能选择窗口：支付资源与放弃各有什么直接后果和生存风险？'
    if visible['players'][actor].get('general_id')=='ji.张春华':
        return '预备下一个可能的单目标用牌窗口：若轮到情逝选择，哪些可见条件影响发动与保留资源？尚未发生的牌名、来源、目标都不能假定已知。'
    return '预备下一次自身行动或响应，只分析当前最关键的资源支付与生存取舍，未发生的事件只能写成条件。'

def lineage(v):
    return {p:(x.get('general_id'),x.get('skill_revision'),x.get('skill_state')) for p,x in v['players'].items()}

class BackgroundRoutes:
    def __init__(self, provider, library, max_age_seconds=60, analysis_scope='routes', reasoning=True):
        if analysis_scope not in {'routes','next_window'}:raise ValueError('unknown_analysis_scope')
        self.provider=provider;self.library=library;self.max_age_seconds=max_age_seconds
        self.analysis_scope=analysis_scope
        self.reasoning=reasoning
        self._lock=Lock();self._busy=False;self._plans={};self.audit=[];self.last_thread=None

    def prepare(self,state,actor,public_history=None):
        """Call during other actors' turns; one in-flight job, provider budget shared."""
        visible=visible_information(state,actor,public_history)
        with self._lock:
            if self._busy or self.provider.calls>=self.provider.config.max_calls:return False
            self._busy=True
        dossiers=[{k:deepcopy(d[k]) for k in ('player','general_id','general','relation','skills','mechanism_notes','execution_supported') if k in d} for d in skill_dossiers(visible,self.library)]
        for d in dossiers:
            if visible['players'][d['player']].get('skill_state')=='none_confirmed_fixture':d['skills']=[];d['fixture_note']='测试明确无技能'
        # Static exact rules first: an unchanged lineup can reuse provider prefix cache.
        # RuleLibrary already keeps source entries in memory, keyed by exact revision.
        packet={'skill_dossiers':dossiers,'execution_notes':'情逝先弃双方手牌或装备，再响应，该牌实际伤害才摸牌。ji_qingjue_used=true表示清绝已用，不能自救；ji_qingshi_used本回合已发动次数；ji_empty_hand_seen本回合曾失去所有手牌；伤害后摸牌不能当预先防御。'}
        if self.analysis_scope=='next_window':packet['single_question']=next_window_question(visible)
        packet['visible_state']=visible
        def work():
            started=time.monotonic()
            row={'actor':actor,'source_snapshot':deepcopy(visible),'analysis_scope':self.analysis_scope,'reasoning':self.reasoning,'single_question':packet.get('single_question')}
            try:
                instruction=FOCUSED_INSTRUCTION if self.analysis_scope=='next_window' else INSTRUCTION
                result=self.provider.complete([{'role':'system','content':instruction},{'role':'user','content':json.dumps(packet,ensure_ascii=False,separators=(',',':'))}],reasoning=self.reasoning)
                if not isinstance(result,dict) or set(result)!={'routes'} or not isinstance(result['routes'],list) or not 1<=len(result['routes'])<=3:raise ValueError('invalid_routes')
                if self.analysis_scope=='next_window' and len(result['routes'])!=1:raise ValueError('focused_requires_one_route')
                for route in result['routes']:
                    if not isinstance(route,dict) or set(route)!={'goal','when','resources','risks','replan_when'} or any(not isinstance(v,str) or not v.strip() or len(v)>120 for v in route.values()):raise ValueError('invalid_route_fields')
                plan={'routes':deepcopy(result['routes']),'snapshot':deepcopy(visible),'completed_at':time.monotonic(),'analysis_scope':self.analysis_scope,
                      'specific_window':bool(visible['response_window'].get('active') and visible['response_window'].get('actor')==actor)}
                with self._lock:self._plans[actor]=plan
                row.update(status='ready',routes=deepcopy(result['routes']),provider=deepcopy(self.provider.last_metadata))
            except Exception as error:row.update(status='failed',error=type(error).__name__+': '+str(error))
            finally:
                row['elapsed_ms']=round((time.monotonic()-started)*1000)
                with self._lock:self.audit.append(row);self._busy=False
        thread=Thread(target=work,daemon=True);self.last_thread=thread;thread.start();return True

    def guidance(self,state,actor,public_history=None):
        current=visible_information(state,actor,public_history)
        if not current['players'][actor].get('alive'):return None
        with self._lock:plan=deepcopy(self._plans.get(actor))
        if not plan or time.monotonic()-plan['completed_at']>self.max_age_seconds or lineage(current)!=lineage(plan['snapshot']):return None
        old=plan['snapshot']
        changes=[k for k in current if current[k]!=old.get(k)]
        # A narrow window answer cannot be carried into a different factual window.
        # General routes remain conditional advisory, with their original change list.
        if plan['analysis_scope']=='next_window' and plan['specific_window'] and changes:return None
        return {'routes':plan['routes'],'state_changed_fields':changes,'source_current_player':old['current_player'],
                'analysis_scope':plan['analysis_scope'],
                'age_ms':round((time.monotonic()-plan['completed_at'])*1000),
                'authority':'仅条件建议。最新血量、手牌、次数、窗口及合法候选优先；状态变化时重新判断条件，禁止直接执行旧路线。'}

    def choose(self,foreground,state,actor,candidates,public_history=None):
        foreground.route_guidance=self.guidance(state,actor,public_history)
        return foreground.choose(state,actor,candidates,public_history)
