"""Explicit pre-match hand refresh rules; never infer missing client rules."""
from copy import deepcopy
from dataclasses import dataclass
import json
import random
from .model_policy import AIError
from .slot_draft import SlotDraftPolicy
from .seat_draft import SEATS,TEAMS
from .card_pool import CardPool
from .slot_draft import ROOT
from .hand_combos import hand_combo_hints

SYSTEM='''你是三国杀2v2中的一个独立玩家，在敌方武将全部公开、初始手牌已发、正式回合尚未开始时决策是否刷新手牌。目标是我方阵营获胜，不以刷新次数或刷到酒杀为目标。
只知道visible_hands中自己与队友手牌，敌方手牌及牌堆顺序、新牌均未知。不能根据日志UID推断牌堆位置，不能预设刷新会拿到某张牌。对每名敌将阅读完整技能和状态，识别出杀／出闪／受伤／失牌等会给敌方的收益，寻找下牌、控制、无懈、响应、救援或装备等真实反制；控制与防御也可能优于进攻。
核对自己和队友的技能启动材料、实际牌型、首次可发动窗口、正常座次和合法回合外配合。评价现有手牌能执行什么、哪里缺资源、刷新会失去什么、剩余次数的后续价值。对张角可比较闪与改判风险和先拆顺资源，但不能把拆一张未知手牌写成敌方必然无闪。对多刀／强中敌将区分普通闪与真正覆盖的防御。不保证理想连杀必中。敌方的觉醒使命后能力不得当作开局已经激活。
不要仅列出现有牌名就决定保留。逐张核验能否针对公开敌将兑现价值，以及关键缺口是否更影响团队生存／启动。延时锦囊的控制要到对方实际判定与阶段结算才兑现；放入判定区可能先满足敌将的增益条件，敌方额外出牌阶段也可能在判定前利用这段空档。持有乐不能一律当作完整控制收益，持有杀不能一律当作有效伤害。比较先拆现有判定牌、针对另一敌将或刷新寻找其他资源。
rules明确刷新次数归属、是否整手及旧牌处理方式。整手时不可保留一张关键牌；部分换牌时只能选择自己手中的UID。只可提交keep或refresh。每次只决定当前刷新，观察新手牌后独立再评估，可以少刷或不刷。
返回JSON且仅含action、card_uids、reason_short、team_intent。action=keep时card_uids=[]；action=refresh时card_uids为需刷新的合法手牌UID非空不重复数组；整手必须恰好包含所有自己的手牌UID。reason_short说明敌我技能下保留与刷新的机会成本，team_intent说明队伍首轮计划，各不超过500字。只给决策摘要，不输出详细思维过程。'''
SYSTEM+='''
格式示例：{"action":"keep","card_uids":[],"reason_short":"现有控制与防御牌能阻止敌方启动，整手刷新会丢失确定资源。","team_intent":"先保护核心出牌阶段，再集中攻击。"}
刷新示例：{"action":"refresh","card_uids":["自己手牌UID1","自己手牌UID2"],"reason_short":"当前牌缺少技能启动材料且难以反制公开敌将，接受随机换牌风险。","team_intent":"寻找能保命或打断敌方启动的资源。"}
示例UID只是格式展示，实际必须用请求中的真实UID；不要输出candidate_id、decision、reason、analysis或其他字段。'''

@dataclass(frozen=True)
class MulliganRules:
    quota_owner: str
    hand_mode: str
    old_card_policy: str
    max_refreshes: int=3

    def __post_init__(self):
        if self.quota_owner not in {'seat','team'} or self.hand_mode not in {'whole','partial'}:
            raise AIError('mulligan_rules_not_explicit')
        if self.old_card_policy not in {'return_before_draw','return_after_draw','discard_before_draw'}:
            raise AIError('mulligan_old_card_policy_not_explicit')
        if self.max_refreshes!=3:raise AIError('mulligan_requires_three_chances')

class MulliganPolicy:
    def __init__(self,seat,provider,library):
        self.seat=seat;self.provider=provider;self.audit=[];self.invalid_outputs=[]
        self.source=SlotDraftPolicy(seat,provider,library)

    def decide(self,packet):
        result=self.provider.complete([{'role':'system','content':SYSTEM},
            {'role':'user','content':json.dumps(packet,ensure_ascii=False,separators=(',',':'))}],
            max_output_tokens=self.provider.config.reasoning_max_tokens,reasoning=True)
        try:self.validate(result,packet)
        except AIError as exc:
            self.invalid_outputs.append({'error':str(exc),'returned_fields':list(result) if isinstance(result,dict) else [],
                'allowed_summary_fields':{k:result[k] for k in ['action','card_uids','reason_short','team_intent'] if isinstance(result,dict) and k in result}})
            raise
        self.audit.append({'request':deepcopy(packet),'response':deepcopy(result),
                           'provider':deepcopy(self.provider.last_metadata)})
        return result

    @staticmethod
    def validate(result,packet):
        if not isinstance(result,dict) or set(result)!={'action','card_uids','reason_short','team_intent'}:
            raise AIError('invalid_mulligan_schema')
        uids=result['card_uids'];legal={c['uid'] for c in packet['visible_hands'][packet['seat']]}
        if not isinstance(uids,list) or any(not isinstance(u,str) for u in uids) or len(uids)!=len(set(uids)):
            raise AIError('invalid_mulligan_card_uids')
        if result['action']=='keep':
            if uids:raise AIError('keep_cannot_refresh_cards')
        elif result['action']=='refresh':
            if not uids or not set(uids)<=legal or packet['remaining_chances']<=0:raise AIError('illegal_mulligan_refresh')
            if packet['rules']['hand_mode']=='whole' and set(uids)!=legal:raise AIError('mulligan_must_refresh_whole_hand')
        else:raise AIError('invalid_mulligan_action')
        if any(not isinstance(result[k],str) or not result[k].strip() or len(result[k])>500 for k in ['reason_short','team_intent']):
            raise AIError('invalid_mulligan_summary')

class MulliganSession:
    def __init__(self,state,policies,rules,seed):
        if set(policies)!=set(SEATS) or any(p.seat!=s for s,p in policies.items()):raise AIError('mulligan_four_seats_required')
        if len({id(p.provider) for p in policies.values()})!=4:raise AIError('mulligan_isolated_providers_required')
        if state.get('response_window',{}).get('active'):raise AIError('mulligan_not_allowed_in_response')
        if state.get('phase_id')!='initial' or any(p.get('equipment') or p.get('judgment') for p in state['players'].values()):
            raise AIError('mulligan_only_before_first_turn')
        self.state=state;self.policies=policies;self.rules=rules;self.random=random.Random(seed)
        self.used={self.quota_key(s):0 for s in SEATS};self.finished={s:False for s in SEATS}
        ledger=state.get('opening_refresh_state')
        if ledger:
            if ledger['rules']!=rules.__dict__:raise AIError('mulligan_cannot_reset_with_different_rules')
            self.used=deepcopy(ledger['used']);self.finished=deepcopy(ledger['finished'])
        self.intents={};self.events=[];self.cursor=0
        self.original_uids=self.inventory()
        self.card_rules=CardPool.load(ROOT/'cards/golden_2v2.json').by_name

    def quota_key(self,seat):
        return seat if self.rules.quota_owner=='seat' else '/'.join(next(t for t in TEAMS if seat in t))

    def inventory(self):
        cards=self.state['deck']+self.state.get('discard',[])+[c for h in self.state['hands'].values() for c in h]
        uids=[c['uid'] for c in cards]
        if len(uids)!=len(set(uids)):raise AIError('mulligan_duplicate_physical_card')
        return set(uids)

    @property
    def complete(self):return all(self.finished.values())

    def packet(self,seat):
        team=next(t for t in TEAMS if seat in t);policy=self.policies[seat]
        generals={s:policy.source.entry(self.state['players'][s]['general_id']) for s in SEATS}
        return {'stage':'opening_hand_refresh','seat':seat,'our_team':list(team),
            'normal_turn_order':list(SEATS),'visible_hands':{s:deepcopy(self.state['hands'][s]) for s in team},
            'public_generals':generals,
            'hand_combo_context':{s:hint for s,e in generals.items() if (hint:=hand_combo_hints(e))},
            'public_hand_counts':{s:len(self.state['hands'][s]) for s in SEATS},
            'card_rules':[{'card_name':n,'rule_text':r['rule_text']} for n,r in sorted(self.card_rules.items())],
            'public_state':{s:{k:deepcopy(p[k]) for k in ['hp','max_hp','armor','skill_state','skill_revision'] if k in p} for s,p in self.state['players'].items()},
            'remaining_chances':3-self.used[self.quota_key(seat)],
            'team_remaining_chances':{s:3-self.used[self.quota_key(s)] for s in team},
            'teammate_intent':{s:t for s,t in self.intents.items() if s in team and s!=seat},
            'rules':{'quota_owner':self.rules.quota_owner,'hand_mode':self.rules.hand_mode,
                     'old_card_policy':self.rules.old_card_policy,'max_refreshes':3},
            'output_schema':{'action':'keep|refresh','card_uids':'array of own hand UID strings','reason_short':'string','team_intent':'string','additional_fields_allowed':False},
            'unknown':['enemy_hands','deck_order','next_hand','enemy_refresh_decisions'],
            'scope':'技能原文可用于刷新策略；未实现技能不能宣称已可执行完整对局。'}

    def step(self):
        if self.complete:raise AIError('mulligan_already_complete')
        while self.finished[SEATS[self.cursor%4]]:self.cursor+=1
        seat=SEATS[self.cursor%4];packet=self.packet(seat)
        result=self.policies[seat].decide(packet)
        if result['action']=='keep':self.finished[seat]=True
        else:
            old=[c for c in self.state['hands'][seat] if c['uid'] in result['card_uids']]
            # Check draw capacity before any mutation. No runtime discard reshuffle here.
            available=len(self.state['deck'])+(len(old) if self.rules.old_card_policy=='return_before_draw' else 0)
            if available<len(old):raise AIError('mulligan_insufficient_deck')
            remaining=[c for c in self.state['hands'][seat] if c['uid'] not in result['card_uids']]
            if self.rules.old_card_policy=='return_before_draw':
                self.state['deck'].extend(old);self.random.shuffle(self.state['deck'])
            elif self.rules.old_card_policy=='discard_before_draw':self.state.setdefault('discard',[]).extend(old)
            new=self.state['deck'][:len(old)];del self.state['deck'][:len(old)]
            if self.rules.old_card_policy=='return_after_draw':
                self.state['deck'].extend(old);self.random.shuffle(self.state['deck'])
            self.state['hands'][seat]=remaining+new;self.used[self.quota_key(seat)]+=1
            if self.used[self.quota_key(seat)]==3:
                for s in SEATS:
                    if self.quota_key(s)==self.quota_key(seat):self.finished[s]=True
        self.intents[seat]=result['team_intent'];self.cursor+=1
        event={'seat':seat,'decision':deepcopy(result),'remaining_chances':3-self.used[self.quota_key(seat)],
            'provider':deepcopy(self.policies[seat].provider.last_metadata)}
        if result['action']=='refresh':event.update(old_hand_cards=deepcopy(old),new_hand_cards=deepcopy(new))
        self.events.append(event)
        self.state['opening_refresh_state']={'rules':deepcopy(self.rules.__dict__),
            'used':deepcopy(self.used),'finished':deepcopy(self.finished)}
        if self.inventory()!=self.original_uids:raise AIError('mulligan_card_conservation_failed')
        return deepcopy(event)
