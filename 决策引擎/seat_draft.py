"""Team-private ballots; server resolves uniqueness using model-ranked preferences."""
from copy import deepcopy
import json
from .draft_policy import DraftPolicy
from .model_policy import AIError

SEATS=('P1','P2','P3','P4')
TEAMS=(('P1','P4'),('P2','P3'))
SYSTEM='''你是三国杀2v2中的一个独立座位，唯一目标是自己阵营获胜。你只能替自己选择一名武将。
从available_generals全库合法候选中比较并选将。技能文本是用户版本事实，tag_evidence是用户手册的候选推断，不能替代技能条件，也不能给标签固定分或重复计收益。不要照搬其他版本，不凭名气选将。
识别核心输出、递牌辅助、资源、控制和保护如何配合。只有队友选将对你可见，敌方选将始终隐藏。重点考虑队友已确认选择、行动顺序、首轮能兑现的收益与持续价值。未知队友只能提出条件配合，不替其选将，也不能假定其一定选某人。敌方只分析一般风险，不猜其具体选择。available_generals不透露敌方占用情况。
逐一核对技能施受方向、触发条件、次数、距离、限定/觉醒/使命或标记机制。初始未满足的分支不可提前使用；技能收益不能假定无成本。主公技等模式专属效果未经确认不可当作可用能力。体力和性别未知，不能补写。
配合与克制需要推理：为了胜利可以牺牲牌、体力或眼前伤害；考虑伤害、出闪、失牌等触发敌方的过牌、回复、雷击或改判，必要时先下牌再进攻。手牌未知不等于没闪；不把下掉一张隐藏牌当作已消除响应。解除队友乐不思蜀通常高优先级，保住出牌阶段才能转化手牌与技能，但当前确定获胜或救命可以更优先。
P1/P4对P2/P3，通常行动顺序P1→P2→P3→P4。P4不能给P1首回合提前供牌，P2可以在P3行动之前兑现合法支援；额外回合或阶段须有当前技能依据。初始手牌牌名及未来摸牌未知，不保证连杀命中、特定配牌或胜率数字。
技能执行未接入不应改变这次全库理论选将资格，但不得声称选完即可模拟其技能。仅输出简短决策摘要，不输出详细思维过程。
全场四人不能选择相同武将版本。为避免重复检查泄露敌方选择，你须独立提交4个不同候选，严格按你的团队获胜偏好排序；后台仅从你的排序中取第一个未被占用的武将，不共享排序、不反馈对手占用详情。不要随意填备选，四项都须认真分析与队友的配合。你不能保证第一偏好被确认。
返回JSON对象，唯一字段ranked_choices，为恰好4个不同候选的有序数组。每项恰有general_id、skill_evidence、reason_short、team_plan、synergy、timing、risk。skill_evidence是该候选真实技能名的非空数组，general_id来自available_generals，其余为简短字符串。reason_short说明该候选的团队收益与排序取舍，team_plan说明按座次可兑现的配合。每个字符串说明最多300字。'''

class SeatDraftPolicy:
    def __init__(self,seat,provider,library):
        if seat not in SEATS:raise AIError('draft_invalid_seat')
        self.seat=seat;self.provider=provider;self.library=library;self.audit=[]

    def packet(self,available,teammate_picks):
        team=next(t for t in TEAMS if self.seat in t)
        if not isinstance(available,(list,tuple)) or len(available)<4 or len(available)!=len(set(available)):
            raise AIError('draft_invalid_available_pool')
        if not isinstance(teammate_picks,dict) or any(s not in team or s==self.seat for s in teammate_picks):
            raise AIError('draft_forbidden_pick_visibility')
        if len(set(teammate_picks.values()))!=len(teammate_picks) or set(available)&set(teammate_picks.values()):
            raise AIError('draft_duplicate_or_taken_general')
        catalog=DraftPolicy(self.provider,self.library)
        def compact(gid):
            e=catalog.entry(gid)
            return {'general_id':gid,'name':e['name'],
                    'skills':[{'name':s['display_name'],'text':s['rule_text']} for s in e['skills']],
                    'mechanism_notes':e['mechanism_notes'],
                    'tag_evidence':[{'tag':t['tag'],'skills':t['skill_evidence']} for t in (e['strategy_hints'] or {}).get('tags',[])],
                    'execution_supported':e['execution_supported']}
        return {'seat':self.seat,'our_team':list(team),'teammate':next(p for p in team if p!=self.seat),
                'normal_turn_order':list(SEATS),'draft_order':list(SEATS),
                'teammate_picks':{s:compact(g) for s,g in teammate_picks.items()},
                'available_generals':[compact(g) for g in available],
                'rules':{'pick_visibility':'teammate_only','duplicate_general_id_allowed':False,
                         'conflict_resolution':'first_unoccupied_model_ranked_choice','preference_count':4,
                         'bans':[],'lord_skills':'not_confirmed_enabled'},
                'unknown':['initial_hands','future_draws','enemy_picks','other_seats_private_analysis',
                           'general_hp_gender_faction','client_mode_specific_skill_adjudication'],
                'source_scope':'用户全库版本，仅理论选将；不宣称全库技能已可执行。'}

    def choose(self,available,teammate_picks):
        packet=self.packet(available,teammate_picks)
        result=self.provider.complete([{'role':'system','content':SYSTEM},
            {'role':'user','content':json.dumps(packet,ensure_ascii=False,separators=(',',':'))}],
            max_output_tokens=self.provider.config.reasoning_max_tokens,reasoning=True)
        self.validate(result,packet['available_generals'])
        output={'seat':self.seat,'ranked_choices':deepcopy(result['ranked_choices']),
                'provider':deepcopy(self.provider.last_metadata)}
        self.audit.append({'request':packet,'result':deepcopy(output)})
        return output

    @staticmethod
    def validate(result,entries):
        if not isinstance(result,dict) or set(result)!={'ranked_choices'}:
            raise AIError('invalid_seat_draft_schema')
        legal={e['general_id']:{s['name'] for s in e['skills']} for e in entries}
        def summary(value):return isinstance(value,str) and bool(value.strip()) and len(value)<=600
        comparisons=result['ranked_choices'];seen=set()
        if not isinstance(comparisons,list) or len(comparisons)!=4:raise AIError('invalid_seat_draft_preferences')
        for row in comparisons:
            if not isinstance(row,dict) or set(row)!={'general_id','skill_evidence','reason_short','team_plan','synergy','timing','risk'}:
                raise AIError('invalid_seat_draft_comparison')
            gid=row['general_id']
            if not isinstance(gid,str) or gid not in legal or gid in seen:raise AIError('invalid_seat_draft_candidate')
            skills=row['skill_evidence']
            if not isinstance(skills,list) or not skills or any(not isinstance(s,str) or s not in legal[gid] for s in skills) or len(skills)!=len(set(skills)):
                raise AIError('invalid_seat_draft_skill_evidence')
            if any(not summary(row[k]) for k in ('reason_short','team_plan','synergy','timing','risk')):raise AIError('invalid_seat_draft_summary')
            seen.add(gid)

class FourSeatDraft:
    def __init__(self,policies,available):
        if set(policies)!=set(SEATS) or any(policies[s].seat!=s for s in SEATS):raise AIError('draft_requires_four_seat_policies')
        if len({id(p) for p in policies.values()})!=4 or len({id(p.provider) for p in policies.values()})!=4:
            raise AIError('draft_requires_isolated_providers')
        if len(available)<6 or len(set(available))!=len(available):raise AIError('draft_invalid_full_pool')
        self.policies=policies;self.pool=tuple(available);self.accepted_picks={};self.results=[]

    def step(self):
        if len(self.results)==4:raise AIError('draft_already_complete')
        seat=SEATS[len(self.results)]
        team=next(t for t in TEAMS if seat in t)
        visible={s:g for s,g in self.accepted_picks.items() if s in team}
        # Never remove enemy picks: the pool itself would disclose their identities.
        available=[g for g in self.pool if g not in visible.values()]
        proposal=self.policies[seat].choose(available,deepcopy(visible))
        rank,choice=next((i,c) for i,c in enumerate(proposal['ranked_choices'],1)
                         if c['general_id'] not in self.accepted_picks.values())
        request_entries=self.policies[seat].audit[-1]['request']['available_generals']
        entry=next(e for e in request_entries if e['general_id']==choice['general_id'])
        result={'seat':seat,'general_id':choice['general_id'],'name':entry['name'],
                'analysis':deepcopy(choice),'submitted_preferences':deepcopy(proposal['ranked_choices']),
                'accepted_preference_rank':rank,'execution_supported':entry['execution_supported'],
                'provider':proposal['provider']}
        self.accepted_picks[seat]=result['general_id'];self.results.append(result)
        self.policies[seat].audit[-1]['accepted_result']=deepcopy(result)
        return deepcopy(result)
