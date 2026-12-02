"""逐鹿机制族：多人拼点（PINDIAN_SUBTYPE=ZHULU）及其角色程序。

机制本身只依赖 GameWorld.zhulu()/zhulu_end() 的 PINDIAN 生命周期：
所有参与者先私下提交一张手牌，全部提交后同时亮出，唯一最大点数者获胜，
平局最高点无人获胜。这里只放通用原语和三名极将的已审核程序，不含身份分派。
"""
import itertools
from .core import RuleError
from .advanced_mechanisms import choose
from .active_mechanisms import round_info

def r(path): return {'ref': path}
OWNER=r('owner'); SOURCE=r('event.source'); TARGET=r('event.target')

# ---------------------------------------------------------------------------
# 角色程序（可由 PROGRAMS 注册表按 program_key 精确选取）
# ---------------------------------------------------------------------------
PROGRAMS={
 # 极刘备 圭志：准备阶段与至多三名其他角色逐鹿；胜者下个出牌阶段前X张牌不计次数；
 # 若刘备未赢，从牌堆随机获得一张点数大于其逐鹿牌的牌。
 'ji.liubei.guizhi':{
  'stage':'PHASE_START_PREPARE','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},{'op':'ZHULU_CAN_START'}]},
  'effects':[
   {'op':'ZHULU_CONTEST','participants':'CHOICE_OTHER_PLAYERS','max_targets':3},
   {'op':'ZHULU_WINNER_QUOTA_GRANT'},
   {'op':'ZHULU_OWNER_NONWINNER_GAIN'},
   {'op':'ZHULU_CLEANUP'}],
  'listeners':[
   {'stage':'PHASE_START_PLAY','optional':False,
    'when':{'op':'ZHULU_HAS_PENDING_QUOTA'},
    'effects':[{'op':'ZHULU_GRANT_PENDING_QUOTA'}]}]},

 # 极刘备 恒毅：每回合一次，失去手牌中点数最大的牌后，令一名其他角色获得此牌或摸一张。
 'ji.liubei.hengyi':{
  'stage':'AFTER_CARD_MOVE','optional':True,'limit':1,'limit_scope':'TURN',
  'when':{'op':'LOST_PRE_MOVE_MAX_RANK_HAND'},
  'effects':[{'op':'HENGYI_LOST_CARD'}]},

 # 极孙权 纵阅：出牌阶段限一次，将至多三张牌按任意顺序置于牌堆顶，
 # 令X名角色逐鹿（X=置顶牌数+1），赢者摸两张，然后孙权获得其他角色的逐鹿牌。
 'ji.sunquan.zongyue':{
  'active':True,'limit':1,'limit_scope':'PHASE',
  'zhulu':{'selection':'OWN_CARDS_THEN_PARTICIPANTS','min_cards':1,'max_cards':3},
  'cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':3},
  'target':{'other':True,'min':1,'max':3,'requires_hand':True},
  'effects':[
   {'op':'ZHULU_TOPDECK_OWN_CARDS'},
   {'op':'ZHULU_CONTEST','participants':'OWNER_AND_TARGETS'},
   {'op':'ZHULU_WINNER_DRAW','count':2},
   {'op':'ZHULU_OWNER_GAIN_SUBMITTED'},
   {'op':'ZHULU_RECORD_TURN_PARTICIPANTS'},
   {'op':'ZHULU_CLEANUP'}]},

 # 极孙权 戮衡：结束阶段，若本回合发动过纵阅，可视为对一名本回合参与逐鹿且
 # 手牌数最多的其他角色使用一张杀。
 'ji.sunquan.luheng':{
  'stage':'PHASE_START_FINISH','optional':True,
  'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},{'op':'ZHULU_LUHENG_AVAILABLE'}]},
  'effects':[{'op':'LUHENG_VIRTUAL_SLASH'}]},

 # 极曹丕 朝威：出牌阶段限一次，摸一张牌并与至多三名角色逐鹿；
 # 胜者使用的下三张杀无次数限制，没赢的角色选择交给曹丕一张牌或受到1点伤害。
 'ji.caopi.chaowei':{
  'active':True,'limit':1,'limit_scope':'PHASE','requires_hand':True,
  'target':{'other':True,'min':1,'max':3,'requires_hand':True},
  'zhulu':{'selection':'TARGETS','min':1,'max':3},
  'effects':[
   {'op':'DRAW','player':OWNER,'count':1},
   {'op':'ZHULU_CONTEST','participants':'OWNER_AND_TARGETS'},
   {'op':'ZHULU_WINNER_SLASH_CHARGE','count':3},
   {'op':'ZHULU_PUNISH_NONWINNERS','amount':1},
   {'op':'ZHULU_CLEANUP'}]},

 # 极曹丕 恩赦：锁定提升自己的逐鹿牌点数；每轮每名角色限一次，
 # 对一名角色造成伤害时可获得其手牌中点数最大的所有牌、防止此伤害并禁用其类别。
 'ji.caopi.enshe':{
  'initial_state':{'enshe_obtained_from':[]},
  'listeners':[
   {'stage':'PINDIAN_MODIFY','optional':False,
    'when':{'op':'ZHULU_OWNER_PARTICIPANT'},
    'effects':[{'op':'ENSHE_RANK_BONUS'}]},
   {'stage':'DAMAGE_CAUSING','optional':True,
    'when':{'op':'AND','args':[{'op':'EQ','args':[SOURCE,OWNER]},{'op':'ENSHE_AVAILABLE'}]},
    'effects':[{'op':'ENSHE_PREVENT_GAIN'}]}]},
}

# ---------------------------------------------------------------------------
# 通用表达式
# ---------------------------------------------------------------------------
def can_start(w,ctx,args):
    owner=ctx['owner']
    return bool(w.cards_in(owner,'手牌')) and any(
        p!=owner and v.alive and w.cards_in(p,'手牌') for p,v in w.players.items())

def owner_participant(w,ctx,args):
    event=ctx['event']
    return event.payload.get('subtype')=='ZHULU' and ctx['owner'] in event.payload.get('participants',[])

def lost_pre_move_max(w,ctx,args):
    owner=ctx['owner']; event=ctx['event']; moved=[]
    for uid,old in event.payload.get('from',{}).items():
        if old[0]=='HAND' and old[1]==owner and tuple(event.payload.get('to'))!=tuple(old):
            moved.append(uid)
    if not moved:return False
    pre=list(w.cards_in(owner,'手牌'))
    pre.extend(uid for uid in moved if w.locate(uid)[0]!='HAND')
    ranks={uid:w.effective(uid,'rank',owner,'pindian') for uid in pre}
    if not ranks:return False
    maximum=max(ranks.values())
    return any(ranks.get(uid)==maximum for uid in moved)

def has_pending_quota(w,ctx,args):
    player=ctx['event'].source
    return w.usage_counter.get((player,ctx['skill_id'],'pending_count_exempt',0),0)>0

def luheng_targets(w,owner):
    participants=w.turn_marks.get((owner,'zhulu','participants')) or []
    others=[p for p in participants if p!=owner and p in w.players and w.players[p].alive]
    if not others:return []
    maximum=max(len(w.cards_in(p,'手牌')) for p in others)
    allowed=[p for p in others if len(w.cards_in(p,'手牌'))==maximum]
    slash={'name':'杀','suit':None,'rank':None,'color':None,'category':'基本牌','is_virtual':True}
    return [p for p in allowed if w.distance(owner,p)<=w.attack_range(owner)
            and w.target_allowed(owner,p,slash)]

def luheng_available(w,ctx,args):
    owner=ctx['owner']
    if not w.turn_marks.get((owner,'zhulu','zongyue_activated')):return False
    return bool(luheng_targets(w,owner))

def enshe_available(w,ctx,args):
    event=ctx['event']; target=event.target
    if target not in w.players or not w.players[target].alive or not w.cards_in(target,'手牌'):
        return False
    number=round_info(w)[0]
    return w.usage_counter.get((ctx['owner'],ctx['skill_id'],'round',number,target),0)<1

EXPRESSIONS={'ZHULU_CAN_START':can_start,'ZHULU_OWNER_PARTICIPANT':owner_participant,
 'LOST_PRE_MOVE_MAX_RANK_HAND':lost_pre_move_max,'ZHULU_HAS_PENDING_QUOTA':has_pending_quota,
 'ZHULU_LUHENG_AVAILABLE':luheng_available,'ENSHE_AVAILABLE':enshe_available}

# ---------------------------------------------------------------------------
# 选项生成与选择答案
# ---------------------------------------------------------------------------
def active_options(w,owner,sid,program):
    spec=program.get('zhulu')
    if not spec:return None
    others=[p for p,v in w.players.items() if p!=owner and v.alive and w.cards_in(p,'手牌')]
    if spec['selection']=='OWN_CARDS_THEN_PARTICIPANTS':
        pool=w.cards_in_zones(owner,['HAND','EQUIPMENT'])
        options=[]
        for n in range(spec['min_cards'],min(spec['max_cards'],len(pool))+1):
            if n>len(others):continue
            for cards in itertools.permutations(pool,n):
                for targets in itertools.combinations(others,n):
                    options.append({'cards':list(cards),'target':list(targets)})
        return options
    if spec['selection']=='TARGETS':
        options=[]
        for n in range(spec['min'],min(spec['max'],len(others))+1):
            for targets in itertools.combinations(others,n):
                options.append({'target':list(targets)})
        return options
    return None

def option_values(error,ref):
    if error.request['type']!='zhulu_option':return None
    answers=[]
    for option in error.request['options']:
        value=dict(option)
        if value.get('card') is not None:value['card']=ref(value['card'])
        answers.append(value)
    return answers

def choice_values(error,ref):
    if error.request['type']=='zhulu_commit':
        return [ref(uid) for uid in error.request['candidates']]
    return option_values(error,ref)

def requirements(program):
    """Declare zhulu material/trigger dependencies for decision support only."""
    needs=[]
    def walk(value,path):
        if isinstance(value,dict):
            op=value.get('op')
            if op=='ZHULU_CONTEST':
                entry={'role':'PINDIAN_MATERIAL','selector':{'owner':'EACH_PARTICIPANT',
                    'zones':['HAND'],'count':1},'ir_path':path,'mandatory':False,
                    'resource_direction':'EACH_PARTICIPANT_SUBMITS_OWN_HAND_CARD',
                    'conditions':['LEGAL_PINDIAN_PARTICIPANT','UNIQUE_MAX_EFFECTIVE_RANK_WINS',
                                  'TWO_OR_MORE_PARTICIPANTS']}
                if entry not in needs:needs.append(entry)
            elif op=='HENGYI_LOST_CARD':
                entry={'role':'TRIGGER_EVENT_CARD','selector':{'zones':['HAND'],'count':1},
                    'ir_path':path,'mandatory':False,
                    'conditions':['LOST_PRE_MOVE_MAX_RANK_HAND','OBTAINABLE_AFTER_MOVE'],
                    'resource_direction':'LOST_OWN_CARD_NOT_PREDECLARED_MATERIAL'}
                if entry not in needs:needs.append(entry)
            elif op=='LUHENG_VIRTUAL_SLASH':
                entry={'role':'ACTIVE_PRECONDITION','selector':{'zones':['HAND'],'min':1},
                    'ir_path':path,'mandatory':False,
                    'conditions':['PRIOR_ZONGYUE_THIS_TURN','MAX_HAND_ZHULU_PARTICIPANT',
                                  'NORMAL_SLASH_DISTANCE_AND_QUOTA'],
                    'resource_direction':'VIRTUAL_SLASH_NOT_A_HAND_COST'}
                if entry not in needs:needs.append(entry)
            for key,item in value.items():walk(item,path+[key])
        elif isinstance(value,list):
            for index,item in enumerate(value):walk(item,path+[index])
    walk(program,[])
    return needs

# ---------------------------------------------------------------------------
# 事件原语
# ---------------------------------------------------------------------------
def _event(w,args):
    event_id=args.get('zhulu_event')
    event=next((e for e in w.events if e.event_id==event_id),None)
    if event is None:raise RuleError('Zhulu event missing')
    return event

def _contest(rt,w,ctx,sid,effect):
    owner=ctx['owner']
    if effect.get('participants')=='CHOICE_OTHER_PLAYERS':
        others=[p for p,v in w.players.items() if p!=owner and v.alive and w.cards_in(p,'手牌')]
        if not others:raise RuleError('Zhulu requires another participant with a hand card')
        options=[{'targets':list(ts)} for n in range(1,min(effect.get('max_targets',3),len(others))+1)
                 for ts in itertools.combinations(others,n)]
        answer=choose(w,ctx,sid,'zhulu_option',options=options)
        targets=list(answer['targets'])
    else:
        targets=list(ctx['args'].get('target') or [])
    participants=[owner]+[p for p in targets if p!=owner]
    if len(participants)<2 or len(set(participants))!=len(participants):
        raise RuleError('Zhulu requires 2..X distinct participants')
    for player in participants:
        if player not in w.players or not w.players[player].alive or not w.cards_in(player,'手牌'):
            raise RuleError('Zhulu participant needs a hand card')
    submitted={}
    for player in participants:
        pool=list(w.cards_in(player,'手牌'))
        uid=choose(w,ctx,sid,'zhulu_commit',choice_owner=player,candidates=pool,
                    participants=participants)
        if uid not in pool:raise RuleError('Each participant commits one own hand card')
        submitted[player]=uid
    event=w.zhulu(owner,participants,submitted,source_skill=sid)
    ctx['args']['zhulu_event']=event.event_id
    ctx['args']['zhulu_participants']=participants

def _topdeck(rt,w,ctx,sid,effect):
    cards=ctx['args'].get('cards') or []
    if not cards:raise RuleError('Zongyue requires at least one top-deck card')
    for uid in cards:
        if w.locate(uid)[1]!=ctx['owner'] or w.locate(uid)[0] not in ('HAND','EQUIPMENT'):
            raise RuleError('Zongyue top-deck cards must be own hand/equipment cards')
    w.move_cards(cards,'DRAW_PILE',top=True,reason='skill_topdeck',actor=ctx['owner'],source_skill=sid)

def _winner_draw(rt,w,ctx,sid,effect):
    event=_event(w,ctx['args']);winner=event.payload.get('winner')
    if winner and w.players[winner].alive:w.draw(winner,effect['count'])

def _owner_gain(rt,w,ctx,sid,effect):
    event=_event(w,ctx['args']);owner=ctx['owner']
    cards=[]
    for player in event.payload['participants']:
        if player==owner:continue
        uid=event.payload['committed'].get(player)
        if uid is not None and w.locate(uid)[0]=='PROCESSING':cards.append(uid)
    if cards:
        w.move_cards(cards,'HAND',owner,reason='skill_gain',actor=owner,source_skill=sid)

def _record(rt,w,ctx,sid,effect):
    event=_event(w,ctx['args']);owner=ctx['owner']
    w.write_mark(owner,'zhulu','participants',list(event.payload['participants']))
    w.write_mark(owner,'zhulu','zongyue_activated',True)

def _winner_quota(rt,w,ctx,sid,effect):
    event=_event(w,ctx['args']);winner=event.payload.get('winner')
    if not winner:return
    count=len(event.payload['non_winners'])
    key=(winner,sid,'pending_count_exempt',0)
    w.usage_counter[key]=w.usage_counter.get(key,0)+count

def _grant_pending(rt,w,ctx,sid,effect):
    player=ctx['event'].source
    key=(player,sid,'pending_count_exempt',0)
    count=w.usage_counter.pop(key,0)
    if count:w.grant_rule_charge(player,'card_count_exempt',count)

def _nonwinner_gain(rt,w,ctx,sid,effect):
    event=_event(w,ctx['args']);owner=ctx['owner']
    if owner not in event.payload['non_winners']:return
    uid=event.payload['committed'].get(owner)
    rank=w.effective(uid,'rank',owner,'pindian')
    candidates=[card for card in w.zones[('DRAW_PILE',None,None)]
                if w.cards[card].printed_rank>rank]
    if candidates:
        w.move_cards([w.rng.choice(candidates)],'HAND',owner,reason='skill_gain',
                      actor=owner,source_skill=sid)

def _winner_slash_charge(rt,w,ctx,sid,effect):
    event=_event(w,ctx['args']);winner=event.payload.get('winner')
    if winner:w.grant_rule_charge(winner,'slash_limit_unlimited',effect['count'])

def _loop(w,ctx,sid,effect,players,operation):
    for index in range(effect.get('offset',0),len(players)):
        before=w.pending_ids();operation(players[index])
        dependencies=w.pending_ids()-before
        if (w.resolution_stack or dependencies) and index+1<len(players):
            event=w._new('SKILL_CONTINUATION',ctx['owner'],skill=sid)
            w.pending_skills[event.event_id]={'owner':ctx['owner'],'sid':sid,
                'remaining':[{**effect,'offset':index+1}],'args':ctx['args'],
                'context_event_id':ctx['event'].event_id,'dependencies':list(dependencies),
                'continue_after_owner_death':False}
            event.status='SUSPENDED';w.event_stack.pop();return

def _punish(rt,w,ctx,sid,effect):
    event=_event(w,ctx['args']);owner=ctx['owner']
    players=[p for p in w.seat_order if p in event.payload['non_winners']]
    def resolve(player):
        if not w.players[player].alive:return
        options=[{'mode':'DAMAGE'}]
        options.extend({'mode':'GIVE','card':uid}
                       for uid in w.cards_in_zones(player,['HAND','EQUIPMENT']))
        answer=choose(w,ctx,sid,'zhulu_option',choice_owner=player,options=options,
                      public_context={'target':player})
        if answer.get('mode')=='GIVE':
            uid=answer.get('card')
            if w.locate(uid)[1]!=player or w.locate(uid)[0] not in ('HAND','EQUIPMENT'):
                raise RuleError('Non-winner must give an own hand/equipment card')
            w.move_cards([uid],'HAND',owner,reason='skill_gain',actor=player,source_skill=sid)
        elif answer.get('mode')=='DAMAGE':
            w.damage(owner,player,amount=effect['amount'],skill=sid)
        else:raise RuleError('Non-winner must give a card or take damage')
    _loop(w,ctx,sid,effect,players,resolve)

def _hengyi(rt,w,ctx,sid,effect):
    event=ctx['event'];owner=ctx['owner'];moved=[]
    for uid,old in event.payload.get('from',{}).items():
        if old[0]=='HAND' and old[1]==owner and tuple(event.payload.get('to'))!=tuple(old):
            moved.append(uid)
    pre=list(w.cards_in(owner,'手牌'))
    pre.extend(uid for uid in moved if w.locate(uid)[0]!='HAND')
    ranks={uid:w.effective(uid,'rank',owner,'pindian') for uid in pre}
    maximum=max(ranks.values())
    lost=[uid for uid in moved if ranks.get(uid)==maximum]
    options=[{'mode':'DRAW'}]
    for target,player in w.players.items():
        if target==owner or not player.alive:continue
        for uid in lost:
            zone,holder,_=w.locate(uid)
            if (zone=='HAND' and holder==target) or zone in ('PROCESSING','DISCARD_PILE','TABLE'):
                options.append({'mode':'GIVE','target':target,'card':uid})
    if not options:raise RuleError('Hengyi has no legal option')
    answer=choose(w,ctx,sid,'zhulu_option',options=options)
    if answer.get('mode')=='DRAW':
        w.draw(owner,1)
    elif answer.get('mode')=='GIVE':
        uid=answer.get('card');target=answer.get('target')
        if target not in w.players or not w.players[target].alive:
            raise RuleError('Hengyi recipient must be another living player')
        if uid not in lost:raise RuleError('Hengyi transfers the lost highest-rank card')
        zone,holder,_=w.locate(uid)
        if not ((zone=='HAND' and holder==target) or zone in ('PROCESSING','DISCARD_PILE','TABLE')):
            raise RuleError('Hengyi card is no longer obtainable')
        w.move_cards([uid],'HAND',target,reason='give',actor=owner,source_skill=sid)
    else:raise RuleError('Hengyi must choose draw or give')

def _luheng(rt,w,ctx,sid,effect):
    owner=ctx['owner']
    allowed=luheng_targets(w,owner)
    if not allowed:raise RuleError('Luheng has no legal zhulu participant')
    answer=choose(w,ctx,sid,'zhulu_option',options=[{'target':p} for p in allowed])
    target=answer.get('target')
    if target not in allowed:raise RuleError('Luheng target must be a max-hand zhulu participant')
    card=w.virtual_card('杀',[])
    card.update(source_skill=sid,rank_verification='pending')
    permission={'owner':owner,'skill_id':sid,'name':'杀','authorized_stage':'PHASE_START_FINISH',
                'declared_targets':[target]}
    previous=getattr(w,'_active_skill_use_permission',None)
    w._active_skill_use_permission=permission
    try:w.use_card(owner,card,[target])
    finally:w._active_skill_use_permission=previous

def _enshe_bonus(rt,w,ctx,sid,effect):
    event=ctx['event'];owner=ctx['owner']
    state=w.players[owner].character.skill_state.setdefault(sid,{}).setdefault('enshe_obtained_from',[])
    bonus=len({p for p in state if p in w.players})
    if not bonus:return
    ranks=event.payload.get('ranks_by_player',{})
    if owner not in ranks:raise RuleError('Enshe owner is not a zhulu participant')
    ranks[owner]=min(13,ranks[owner]+bonus)

def _enshe_prevent(rt,w,ctx,sid,effect):
    event=ctx['event'];owner=ctx['owner'];target=event.target
    if target==owner or target not in w.players or not w.players[target].alive:
        raise RuleError('Enshe damage target must be another living player')
    cards=list(w.cards_in(target,'手牌'))
    if not cards:raise RuleError('Enshe target has no hand cards')
    maximum=max(w.effective(uid,'rank',target) for uid in cards)
    highest=[uid for uid in cards if w.effective(uid,'rank',target)==maximum]
    categories=sorted({w.effective(uid,'category',target) for uid in highest})
    w.move_cards(highest,'HAND',owner,reason='skill_gain',actor=owner,source_skill=sid)
    event.cancelled=True
    state=w.players[owner].character.skill_state.setdefault(sid,{}).setdefault('enshe_obtained_from',[])
    if target not in state:state.append(target)
    w.add_modifier(property='card_category_prohibited',operation='SET',
                   value={'categories':categories},player=target,
                   expires='TARGET_NEXT_TURN_START',source_skill=sid)
    w.usage_counter[(owner,sid,'round',round_info(w)[0],target)]=1

EFFECTS={'ZHULU_CONTEST':_contest,'ZHULU_TOPDECK_OWN_CARDS':_topdeck,
 'ZHULU_WINNER_DRAW':_winner_draw,'ZHULU_OWNER_GAIN_SUBMITTED':_owner_gain,
 'ZHULU_RECORD_TURN_PARTICIPANTS':_record,'ZHULU_CLEANUP':lambda rt,w,ctx,sid,effect:w.zhulu_end(_event(w,ctx['args'])),
 'ZHULU_WINNER_QUOTA_GRANT':_winner_quota,'ZHULU_GRANT_PENDING_QUOTA':_grant_pending,
 'ZHULU_OWNER_NONWINNER_GAIN':_nonwinner_gain,'ZHULU_WINNER_SLASH_CHARGE':_winner_slash_charge,
 'ZHULU_PUNISH_NONWINNERS':_punish,'HENGYI_LOST_CARD':_hengyi,'LUHENG_VIRTUAL_SLASH':_luheng,
 'ENSHE_RANK_BONUS':_enshe_bonus,'ENSHE_PREVENT_GAIN':_enshe_prevent}
