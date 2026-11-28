"""Five replace-once slots per seat; team-shared picks and private enemy pools."""
from copy import deepcopy
import hashlib
import json
import random
import re
from pathlib import Path
from .seat_draft import SEATS, TEAMS, SeatDraftPolicy, SYSTEM as PICK_SYSTEM
from .draft_policy import DraftPolicy
from .model_policy import AIError

ROOT=Path(__file__).resolve().parents[1]
REVIEW_SYSTEM='''你是三国杀2v2一个独立座位，为自己阵营获胜评估选将框。每人5框，每框只可换一次；队友共享当前10框并可从中互选，被换掉的武将永久不可选。全阵营最多先后见20名，不是同时可选20名。敌方框、换将、最终选择始终不可见。
只决定自己尚未换过的框是否更换，可一次换多个，也可先换部分观察后再决定。不可换队友框。不必用完机会，已存在可靠联动时可以保留。新将随机且未知，不可指定换成某人或假定会换到需要的辅助。ready表示结束自己的换将，最终选择仍在所有人完成换将后独立决策。
按完整技能比较当前10名能组成的队伍、双方座次、首轮启动、持续收益、风险与特殊状态。优先专属触发、定向供牌、次数与范围等互补，不把通用补牌当万能最优。手册标签仅推断，不能替代原文；未激活觉醒使命不可按开局能力使用。体力和标记以source_stats为用户来源事实，未提供的性别不可猜。敌方未知，不臆测敌方将或手牌。敌方影响不通过候选缺口披露。P4未轮到正常回合也可能合法在P1出牌开始发动献图等回合外支援，不能机械按正常行动顺序否定。
保留或更换都须比较现有队友组合和放弃旧将的机会成本；提出多个真正可选的组合。只给简短决策摘要，不输出详细思维过程。
返回JSON，只有action、slot_ids、reason_short、team_intent四字段。action为reroll或ready；reroll的slot_ids为own_replaceable_slots中非空不重复数组；ready时为空数组；两个说明为非空中文短句，最多500字。'''


class SlotDraftPolicy:
    def __init__(self,seat,provider,library):
        self.seat=seat;self.provider=provider;self.library=library;self.audit=[]
        self.catalog=DraftPolicy(provider,library)
        manual=(ROOT/'三国杀351武将_2v2配合与AI决策手册.md').read_bytes()
        handbook=json.loads((ROOT/'docs/strategy-handbook.json').read_text(encoding='utf-8'))
        if hashlib.sha256(manual).hexdigest()!=handbook['handbook_sha256']:
            raise AIError('slot_draft_stale_handbook')
        self.lines=manual.decode('utf-8-sig').splitlines();self.hints=handbook['entries']

    def entry(self,gid):
        e=self.catalog.entry(gid)
        row=self.hints.get(gid)
        if not row:raise AIError('slot_draft_missing_handbook_general')
        start=row['source_line']-1
        stop=next((i for i in range(start+1,len(self.lines)) if self.lines[i].startswith('### ')),len(self.lines))
        block='\n'.join(self.lines[start:stop])
        m=re.search(r'> \*\*体力\*\* (.+?)\s+\*\*护甲\*\* (.+?)\s+\*\*标记\*\* (.+)',block)
        if not m:raise AIError('slot_draft_missing_source_stats')
        e['source_stats']={'initial_hp_and_max':m[1],'armor_source_note':m[2],
            'initial_armor':0,'special_marks':m[3],'mark_initial_count':'only_if_explicit_in_skill_text',
            'evidence':'user_supplied_manual_facts','gender':'unknown'}
        e['skills']=[dict(s,name=s['display_name']) for s in e['skills']]
        return e

    def decide(self,packet):
        system=REVIEW_SYSTEM if packet['stage']=='review' else PICK_SYSTEM+'''
本次限定选将框环境：available_generals仅为本阵营当前共享框中的将，可选择原本属于队友框的将。被换掉的不可再选。source_stats提供初始体力和标记，覆盖上文体力未知的旧说明，性别仍未知。队友已确认选将可见，不推测敌方。四项偏好不得包含队友已选将。
重点比较当前候选的具体联动，不照抄手册推荐名单；名单外组合也可依据原文成立。P4正常回合尚未来临不影响其献图等合法回合外支援。'''
        result=self.provider.complete([{'role':'system','content':system},
            {'role':'user','content':json.dumps(packet,ensure_ascii=False,separators=(',',':'))}],
            max_output_tokens=self.provider.config.reasoning_max_tokens,reasoning=True)
        if packet['stage']=='review':
            if not isinstance(result,dict) or set(result)!={'action','slot_ids','reason_short','team_intent'}:
                raise AIError('invalid_slot_review_schema')
            slots=result['slot_ids']
            if not isinstance(slots,list) or any(not isinstance(s,str) for s in slots) or len(slots)!=len(set(slots)):
                raise AIError('invalid_slot_review_slots')
            if result['action']=='reroll':
                if not slots or not set(slots)<=set(packet['own_replaceable_slots']):raise AIError('illegal_slot_reroll')
            elif result['action']=='ready':
                if slots:raise AIError('ready_cannot_reroll')
            else:raise AIError('invalid_slot_review_action')
            if any(not isinstance(result[k],str) or not result[k].strip() or len(result[k])>500 for k in ['reason_short','team_intent']):
                raise AIError('invalid_slot_review_summary')
        else:SeatDraftPolicy.validate(result,packet['available_generals'])
        self.audit.append({'request':deepcopy(packet),'response':deepcopy(result),'provider':deepcopy(self.provider.last_metadata)})
        return result


class SlotDraft:
    def __init__(self,policies,pool,seed):
        if set(policies)!=set(SEATS) or any(policies[s].seat!=s for s in SEATS):raise AIError('slot_draft_four_seats_required')
        if len({id(p.provider) for p in policies.values()})!=4:raise AIError('slot_draft_isolated_providers_required')
        if len(pool)!=len(set(pool)) or len(pool)<40:raise AIError('slot_draft_pool_too_small_or_duplicate')
        deck=list(pool);random.Random(seed).shuffle(deck)
        # Globally disjoint deals/reserves prevent conflicts without revealing enemy occupancy.
        self.policies=policies;self.seed=seed;self.slots={};self.reserves={}
        for i,s in enumerate(SEATS):
            self.slots[s]=[{'slot_id':f'{s}.{k+1}','owner':s,'general_id':deck[i*5+k],'replaced':False} for k in range(5)]
            self.reserves[s]=deck[20+i*5:25+i*5]
        self.ready={s:False for s in SEATS};self.removed={s:[] for s in SEATS}
        self.intents={};self.picks={};self.events=[];self.results=[];self.cursor=0

    @property
    def complete(self):return len(self.picks)==4

    def packet(self,seat,stage):
        team=next(t for t in TEAMS if seat in t)
        policy=self.policies[seat]
        visible_slots=[deepcopy(row) for s in team for row in self.slots[s]]
        teammate_picks={s:policy.entry(g) for s,g in self.picks.items() if s in team and s!=seat}
        occupied={row['general_id'] for row in teammate_picks.values()}
        return {'stage':stage,'seat':seat,'our_team':list(team),'normal_turn_order':list(SEATS),
            'team_slots':visible_slots,'own_replaceable_slots':[r['slot_id'] for r in self.slots[seat] if not r['replaced']],
            'available_generals':[policy.entry(r['general_id']) for r in visible_slots if r['general_id'] not in occupied],
            'removed_generals':[g for s in team for g in self.removed[s]],
            'teammate_picks':teammate_picks,'teammate_intent':{s:t for s,t in self.intents.items() if s in team and s!=seat},
            'team_ready':{s:self.ready[s] for s in team},
            'rules':{'slots_per_seat':5,'rerolls_per_slot':1,'shared_team_pool':True,
                'can_pick_teammate_slot':True,'removed_unselectable':True,'duplicate_general_id_allowed':False,
                'enemy_visibility':'none','max_distinct_seen_per_team':20,'initial_slots_unique_globally':True},
            'unknown':['enemy_slots','enemy_rerolls','enemy_picks','future_replacements','initial_card_names','future_draws'],
            'scope':'全库随机框选理论测试；选将完成不代表全部技能已可执行。'}

    def step(self):
        if self.complete:raise AIError('slot_draft_already_complete')
        stage='pick' if all(self.ready.values()) else 'review'
        if stage=='review':
            while self.ready[SEATS[self.cursor%4]]:self.cursor+=1
            seat=SEATS[self.cursor%4]
        else:seat=SEATS[len(self.results)]
        packet=self.packet(seat,stage)
        result=self.policies[seat].decide(packet)
        event={'stage':stage,'seat':seat,'decision':deepcopy(result),
               'provider':deepcopy(self.policies[seat].provider.last_metadata)}
        if stage=='review':
            changes=[]
            if result['action']=='ready':self.ready[seat]=True
            else:
                for sid in result['slot_ids']:
                    slot=next(r for r in self.slots[seat] if r['slot_id']==sid)
                    old=slot['general_id'];new=self.reserves[seat][int(sid.split('.')[1])-1]
                    self.removed[seat].append(old);slot.update(general_id=new,replaced=True)
                    changes.append({'slot_id':sid,'old':old,'new':new})
            self.intents[seat]=result['team_intent'];event['changes']=changes;self.cursor+=1
            if not any(not r['replaced'] for r in self.slots[seat]):
                self.ready[seat]=True;event['forced_ready_reason']='all_five_rerolls_spent'
        else:
            choice=next(c for c in result['ranked_choices'] if c['general_id'] not in self.picks.values())
            entry=next(e for e in packet['available_generals'] if e['general_id']==choice['general_id'])
            owner=next(r['owner'] for r in packet['team_slots'] if r['general_id']==choice['general_id'])
            event.update(general_id=choice['general_id'],name=entry['name'],slot_owner=owner,analysis=deepcopy(choice))
            self.picks[seat]=choice['general_id'];self.results.append(deepcopy(event))
        self.events.append(event)
        return deepcopy(event)
