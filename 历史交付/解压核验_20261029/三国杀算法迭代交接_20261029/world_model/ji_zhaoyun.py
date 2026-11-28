"""Source-bound Zhao Yun programs: earned reveals, provenance and one revival."""
import itertools
from .core import RuleError
from .advanced_mechanisms import choose
from .active_mechanisms import round_budget

def r(p):return {'ref':p}
def x(op,*a):return {'op':op,'args':list(a)}
O=r('owner');S=r('event.source');T=r('event.target')
DRAGON=[{'op':'ZHAO_CHARGE'},{'op':'ZHAO_CHOOSE_COUNT'},{'op':'ZHAO_REVEAL'},
 {'op':'ZHAO_GIVE_REVEALED'},{'op':'ZHAO_CLEANUP_REVEALED'}]
PROGRAMS={
 'ji.zhaoyun.longyi':{'round_budget':{'base':1,'damage_dealt':True,'damage_received':True,'maximum':5},
  'reveal_grant':{'minimum':0,'maximum':'CEIL_LIVING_HALF','suit':'DIFFERENT_FROM_USED_OR_PLAYED_CARD'},
  'listeners':[{'stage':stage,'optional':True,'continue_after_owner_death':True,
    'when':x('AND',x('EQ',S,O),x('ROUND_SKILL_AVAILABLE')),'effects':DRAGON}
   for stage in ('CARD_USING','CARD_PLAYING')]},
 'ji.zhaoyun.talan':{'provenance_quota':{'from':['DRAW_PILE'],'through_temporary_zones':['PROCESSING','TABLE'],'to':['HAND'],'phase':'OWNER_PLAY','duration':'PERMANENT','requires_enabled':True},
  'public_turn_marks':['next_slash_no_response'],
  'listeners':[
   {'stage':'AFTER_CARD_MOVE','optional':False,'when':x('ZHAO_OWN_PLAY_GAIN_FROM_DECK'),
    'effects':[{'op':'ZHAO_TAG_GAINED'}]},
   {'stage':'CARD_USE_END','optional':False,'when':x('ZHAO_FIRST_WEAPON_IN_PHASE'),
    'effects':[{'op':'ZHAO_ARM_NO_RESPONSE'}]},
   {'stage':'CARD_USING','optional':False,'when':x('AND',x('EQ',S,O),x('IN',r('event.payload.name'),['杀','火杀','雷杀'])),
    'effects':[{'op':'ZHAO_CONSUME_NO_RESPONSE'}]},
   {'stage':'TARGET_CONFIRMED','optional':False,'when':x('ZHAO_PARENT_NO_RESPONSE'),
    'effects':[{'op':'TARGET_FLAG','field':'no_response','value':True}]}]},
 'ji.zhaoyun.jueya':{'limited':True,'limit':1,'limit_scope':'MATCH','stage':'DYING_ENTER','optional':True,
  'when':x('EQ',T,O),'rescue_sequence':{'all_hand_order':'ANY_PERMUTATION','recover_to':1,'source_zones':['HAND','EQUIPMENT'],'extra_turn':1},
  'effects':[{'op':'ZHAO_RECORD_DYING_SOURCE'},{'op':'ZHAO_HAND_TO_TOP'},
   {'op':'ZHAO_RECOVER_TO_ONE'},{'op':'ZHAO_GAIN_DYING_SOURCE_CARD'},{'op':'ZHAO_QUEUE_EXTRA_TURN'}]},
}

def spec(rt,c,s):return rt.installed[(c['owner'],s)]['program']
def deck_origin(w,event,uid,rule):
 origin=event.payload['from'][uid][0]
 if origin in rule['from']:return True
 if origin not in rule['through_temporary_zones']:return False
 index=next(i for i,e in enumerate(w.events) if e.event_id==event.event_id)
 for previous in reversed(w.events[:index]):
  if previous.event_type!='CARD_MOVE' or uid not in previous.payload.get('from',{}) or 'CARD_MOVE_APPLY' not in previous.payload.get('timings',[]):continue
  if previous.payload['to'][0] not in rule['through_temporary_zones']:return False
  origin=previous.payload['from'][uid][0]
  if origin in rule['from']:return True
  if origin not in rule['through_temporary_zones']:return False
 return False
def gained(w,c,a):
 e=c['event'];rule=w.standard_runtime.installed[(c['owner'],c['skill_id'])]['program']['provenance_quota']
 return w.turn_state['actor']==c['owner'] and w.phase_state['phase']=='PLAY' and e.payload.get('to',[])[:2]==('HAND',c['owner']) and any(deck_origin(w,e,u,rule) for u in e.payload.get('from',{}))
def first_weapon(w,c,a):
 e=c['event']
 if e.source!=c['owner'] or w.phase_state['phase']!='PLAY' or e.payload.get('card_view',{}).get('category')!='武器':return False
 start=max((i for i,v in enumerate(w.events) if v.event_type=='PHASE_START'),default=-1)
 uses=[v for v in w.events[start+1:] if v.source==c['owner'] and v.event_type=='CARD_USE' and v.payload.get('card_view',{}).get('category')=='武器' and 'CARD_USE_END' in v.payload.get('timings',[])]
 return bool(uses and uses[0].event_id==e.event_id)
def parent_no_response(w,c,a):
 e=c['event'];use=next((v for v in w.events if v.event_id==e.payload.get('use_id')),None)
 return bool(use and use.source==c['owner'] and use.payload.get('talan_no_response'))
EXPRESSIONS={'ZHAO_OWN_PLAY_GAIN_FROM_DECK':gained,'ZHAO_FIRST_WEAPON_IN_PHASE':first_weapon,'ZHAO_PARENT_NO_RESPONSE':parent_no_response}
def charge(rt,w,c,s,f):
 n,used,limit=round_budget(w,c['owner'],s,spec(rt,c,s))
 if used>=limit:raise RuleError('Damage-earned reveal quota exhausted')
 w.usage_counter[(c['owner'],s,'round',n)]=used+1
def count(rt,w,c,s,f):
 maximum=(sum(v.alive for v in w.players.values())+1)//2
 n=c['args'].get('count')
 if n is None:n=choose(w,c,s,'zhao_reveal_count',minimum=0,maximum=maximum)
 if type(n) is not int or not 0<=n<=maximum:raise RuleError('Reveal count must be 0..ceil(living/2)')
 c['args']['count']=n
def reveal(rt,w,c,s,f):
 cards=w.take_top_cards(c['args']['count'],reason='skill_reveal');c['args']['revealed']=cards
 if cards:
  e=w._new('CARD_REVEAL',source=c['owner'],payload={'cards':cards,'visible_to':list(w.players)},skill=s)
  w._stage(e,'CARD_REVEALED');w._end(e)
def give(rt,w,c,s,f):
 cards=c['args']['revealed'];event=c['event']
 if not cards:return
 suit=event.payload.get('card_view',{}).get('suit')
 if suit is None and event.card in w.cards:suit=w.effective(event.card,'suit',event.source)
 if any(w.effective(u,'suit',c['owner'])==suit for u in cards):return
 recipients=[p for p,v in w.players.items() if v.alive]
 target=choose(w,c,s,'zhao_reveal_recipient',recipients=recipients,cards=cards)
 if target not in recipients:raise RuleError('Revealed cards require a living recipient')
 available=[u for u in cards if w.locate(u)[0]=='PROCESSING']
 if available:w.move_cards(available,'HAND',target,reason='skill_gain',actor=c['owner'],source_skill=s)
def cleanup(rt,w,c,s,f):
 cards=[u for u in c['args']['revealed'] if w.locate(u)[0]=='PROCESSING']
 if cards:w.move_cards(cards,'DISCARD_PILE',reason='reveal_cleanup',actor=c['owner'],source_skill=s)
def tag(rt,w,c,s,f):
 rule=spec(rt,c,s)['provenance_quota']
 for u,origin in c['event'].payload['from'].items():
  if not deck_origin(w,c['event'],u,rule):continue
  for prop in ('card_quota_exempt','card_count_exempt'):
   w.add_modifier(property=prop,player=c['owner'],card=u,value={'requires_enabled':True},expires=rule['duration'],source_skill=s)
def arm(rt,w,c,s,f):w.write_mark(c['owner'],s,'next_slash_no_response',1)
def consume(rt,w,c,s,f):
 if w.read_mark(c['owner'],s,'next_slash_no_response'):
  w.write_mark(c['owner'],s,'next_slash_no_response',0);c['event'].payload['talan_no_response']=True
def dying_source(rt,w,c,s,f):
 parent=c['event'].parent_event;seen=set();source=None
 while parent and parent not in seen:
  seen.add(parent);e=next((v for v in w.events if v.event_id==parent),None)
  if e is None:break
  if e.event_type in ('DAMAGE','LOSE_HP') and e.target==c['owner']:
   source=e.source;break
  parent=e.parent_event
 c['args']['dying_source']=source
def hand_top(rt,w,c,s,f):
 cards=list(w.cards_in(c['owner'],'手牌'));order=c['args'].get('order')
 if order is None:order=choose(w,c,s,'zhao_hand_order',cards=cards)
 if not isinstance(order,list) or len(order)!=len(cards) or len(set(order))!=len(cards) or set(order)!=set(cards):raise RuleError('Revival hand order must be an exact permutation of all own hand cards')
 if order:w.move_cards(order,'DRAW_PILE',top=True,reason='skill_topdeck',actor=c['owner'],source_skill=s)
def recover(rt,w,c,s,f):
 target=spec(rt,c,s)['rescue_sequence']['recover_to']
 if w.players[c['owner']].hp<target:w.recover(c['owner'],target-w.players[c['owner']].hp,source=c['owner'])
def gain_source(rt,w,c,s,f):
 source=c['args'].get('dying_source')
 if source not in w.players or not w.players[source].alive:return
 cards=w.cards_in_zones(source,spec(rt,c,s)['rescue_sequence']['source_zones'])
 if not cards:return
 u=choose(w,c,s,'zhao_source_card',target=source,candidates=cards,public_context={'target':source})
 if u not in cards:raise RuleError('Source gain must choose an actual source hand/equipment card')
 w.move_cards([u],'HAND',c['owner'],reason='skill_gain',actor=c['owner'],source_skill=s)
def queue(rt,w,c,s,f):w.queue_extra_turn(c['owner'],source_skill=s,after_turn=w.turn_state['number'])
EFFECTS={'ZHAO_CHARGE':charge,'ZHAO_CHOOSE_COUNT':count,'ZHAO_REVEAL':reveal,'ZHAO_GIVE_REVEALED':give,
 'ZHAO_CLEANUP_REVEALED':cleanup,'ZHAO_TAG_GAINED':tag,'ZHAO_ARM_NO_RESPONSE':arm,'ZHAO_CONSUME_NO_RESPONSE':consume,
 'ZHAO_RECORD_DYING_SOURCE':dying_source,'ZHAO_HAND_TO_TOP':hand_top,'ZHAO_RECOVER_TO_ONE':recover,
 'ZHAO_GAIN_DYING_SOURCE_CARD':gain_source,'ZHAO_QUEUE_EXTRA_TURN':queue}
def choice_values(error,ref):
 q=error.request;k=q['type']
 if k=='zhao_reveal_count':return list(range(q['minimum'],q['maximum']+1))
 if k=='zhao_reveal_recipient':return q['recipients']
 if k=='zhao_source_card':return [ref(u) for u in q['candidates']]
 if k=='zhao_hand_order':
  cards=q['cards']
  if len(cards)<=4:return [[ref(u) for u in ps] for ps in itertools.permutations(cards)]
  # These are policy candidates, not a legality limit: an explicit structured
  # command may submit any exact permutation, including orders not in this list.
  w=error.decision_world
  variants=[cards,list(reversed(cards)),sorted(cards,key=lambda u:(w.cards[u].printed_rank or 0,u)),sorted(cards,key=lambda u:(w.cards[u].printed_suit or '',w.cards[u].printed_rank or 0,u))]
  out=[]
  for v in variants:
   answer=[ref(u) for u in v]
   if answer not in out:out.append(answer)
  return out
 return None
def requirements(p):
 out=[]
 if p.get('reveal_grant'):out.append({'role':'TRIGGER_CARD','selector':{'zones':['HAND','EQUIPMENT'],'suit':'COMPARE_EFFECTIVE_USED_OR_PLAYED_SUIT'},'ir_path':['reveal_grant'],'mandatory':False,'conditions':['USE_OR_PLAY_OWNER_CARD','ZERO_TO_CEIL_LIVING_HALF','ALL_REVEALED_SUITS_DIFFER_FROM_EVENT_SUIT','SHARED_DAMAGE_EARNED_ROUND_QUOTA']})
 if p.get('provenance_quota'):out.append({'role':'GAIN_CARD','selector':{'zones':['DRAW_PILE'],'destination':'HAND'},'ir_path':['provenance_quota'],'mandatory':False,'conditions':['ACTUAL_UID_GAIN_DURING_OWN_PLAY','UNLIMITED_AND_DOES_NOT_COUNT','PERSISTENT_WHILE_SKILL_ENABLED']})
 if p.get('rescue_sequence'):out.append({'role':'TRANSFER_RESOURCE','selector':{'zones':['HAND'],'count':'ALL','order':'ANY_PERMUTATION'},'ir_path':['rescue_sequence'],'mandatory':False,'conditions':['MATCH_ONCE_DYING','EMPTY_HAND_ALLOWED','REAL_ANCESTOR_DAMAGE_OR_LOSS_SOURCE','OPPONENT_HAND_OPAQUE','EXTRA_TURN_AFTER_CURRENT_NO_NORMAL_ROUND_INCREMENT']})
 return out
