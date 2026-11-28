"""Source-bound rhythm effects and explicitly requested card uses."""
import itertools
from .core import RuleError
from .advanced_mechanisms import choose
from .resource_rhythm_mechanisms import flip


def r(p):return {'ref':p}
def x(op,*a):return {'op':op,'args':list(a)}
O=r('owner');S=r('event.source');T=r('event.target');SLASH=['杀','火杀','雷杀']
PROGRAMS={
 'ji.daqiao.jielie':{'active':True,'limit':1,'target':{'other':True},'talent_command':{'modes':['USE_HAND','COPY_NEXT'],'mandatory_if_legal':True},
  'effects':[{'op':'TALENT_COMMAND_OR_COPY'},{'op':'TALENT_RED_SLASH_COST_AND_RESET'}]},
 'ji.daqiao.xiangzhi':{'active':True,'limit':1,'initial_state':{'rhythm':'平'},'public_states':['rhythm'],
  'talent_rhythm':{'states':['平','仄'],'state_key':'rhythm','draw':1,'recover':1,'copy_from':'ji.大乔.skill_1'},
  'effects':[{'op':'TALENT_RHYTHM_SELF'},{'op':'TALENT_RHYTHM_COPIES'}],
  'listeners':[{'stage':'SKILL_END','optional':False,'when':x('AND',x('EQ',S,O),x('EQ',r('event.skill'),'ji.大乔.skill_1')),
   'effects':[{'op':'TALENT_FLIP'}]}]},
 'ji.diaochan.xiaoshao':{'active':True,'limit':1,'target':{'other':False},'initial_state':{'rhythm':'平'},'public_states':['rhythm'],
  'talent_rhythm':{'states':['平','仄'],'state_key':'rhythm','draw':1,'next_card_invalid':True},
  'effects':[{'op':'TALENT_DISCARD_OR_DRAW'},{'op':'TALENT_SLASH_OR_INVALIDATE'}],
  'listeners':[
   {'stage':'CARD_USE_END','optional':False,'when':x('TALENT_WINE_IN_PLAY'),'effects':[{'op':'TALENT_FLIP'}]},
   {'stage':'CARD_USING','optional':False,'persistent_rule':True,'when':x('TALENT_NEXT_INVALID'), 'effects':[{'op':'TALENT_CONSUME_INVALID'}]}]},
 'ji.diaochan.xianshang':{'active':True,'target':{'other':False},'cards':{'zones':['HAND','EQUIPMENT'],'min':0,'max':'AVAILABLE'},
  'condition':x('TALENT_NO_WINE'),'talent_wine':{'count_scope':'PHASE','first_cost':0,'increment':1},
  'effects':[{'op':'TALENT_WINE_COST'},{'op':'DRAW','player':O,'count':1},{'op':'TALENT_TARGET_WINE'}]},
 'ji.diaochan.nenyan':{'stage':'PHASE_START_FINISH','optional':False,'when':x('TALENT_LOST_THIS_TURN'),
  'effects':[{'op':'DRAW','player':O,'count':1}]},
}


def st(w,o,s):return w.players[o].character.skill_state.setdefault(s,{})
def spec(rt,c,s):return rt.installed[(c['owner'],s)]['program']
def rhythm(w,c):return st(w,c['owner'],c['skill_id'])['rhythm']
def wine_play(w,c,a):return w.phase_state['phase']=='PLAY' and c['event'].payload.get('name')=='酒'
def no_wine(w,c,a):return not any(p.alive and p.wine_bonus for p in w.players.values())
def lost(w,c,a):
 start=max((i for i,e in enumerate(w.events) if e.event_type=='TURN_START'),default=-1)
 return any(e.event_type=='CARD_MOVE' and any(v[1]==c['owner'] and tuple(v)!=tuple(e.payload['to']) for v in e.payload['from'].values()) for e in w.events[start+1:])
def invalid(w,c,a):return st(w,c['owner'],c['skill_id']).get('invalid',{}).get(c['event'].source)==w.turn_state['number']
EXPRESSIONS={'TALENT_WINE_IN_PLAY':wine_play,'TALENT_NO_WINE':no_wine,'TALENT_LOST_THIS_TURN':lost,'TALENT_NEXT_INVALID':invalid}


def flip_effect(rt,w,c,s,f):flip(w,c,s,{'state_key':'rhythm','states':['平','仄']})
def permission(actor,sid,card,**extra):
 d={'owner':actor,'skill_id':sid,'authorized_stage':'SKILL_REQUEST',**extra}
 if isinstance(card,dict):d['name']=card['name']
 else:d['uid']=card
 return d

def options(w,actor,sid,physical=None,name=None,ignore_distance=False,ignore_limit=False):
 from .agent_api import target_sets,fork
 from .standard_runtime import SkillChoiceRequired
 result=[]
 for u in physical if physical is not None else [None]:
  card=w.virtual_card(name,[]) if u is None else u
  if isinstance(card,dict):card.update(source_skill=sid,rank_verification='pending')
  n=w.effective(u,'name',actor) if u is not None else name
  for targets in target_sets(w,actor,n,[u] if u else []):
   probe=fork(w);probe._active_skill_use_permission=permission(actor,sid,card,ignore_distance=ignore_distance,ignore_limit=ignore_limit,count_exempt=ignore_limit)
   try:probe.use_card(actor,card,targets)
   except SkillChoiceRequired:pass
   except RuleError:continue
   result.append({'card':u,'name':n,'targets':targets})
 # target_sets applies normal Slash distance early; authorized unlimited requests
 # enumerate the remaining seats and leave prohibitions to ordinary validation.
 if physical is None and name in SLASH and ignore_distance:
  for target,p in w.players.items():
   if not p.alive or target==actor or any(v['targets']==[target] for v in result):continue
   card=w.virtual_card(name,[]);card.update(source_skill=sid,rank_verification='pending')
   probe=fork(w);probe._active_skill_use_permission=permission(actor,sid,card,ignore_distance=True,ignore_limit=ignore_limit,count_exempt=ignore_limit)
   try:probe.use_card(actor,card,[target])
   except SkillChoiceRequired:pass
   except RuleError:continue
   result.append({'card':None,'name':name,'targets':[target]})
 return result

def use(rt,w,c,s,actor,choice,**kwargs):
 card=choice['card'] if choice['card'] else w.virtual_card(choice['name'],[])
 if isinstance(card,dict):card.update(source_skill=s,rank_verification='pending')
 old=getattr(w,'_active_skill_use_permission',None);w._active_skill_use_permission=permission(actor,s,card,**kwargs)
 try:return w.use_card(actor,card,choice['targets'])
 finally:w._active_skill_use_permission=old

def command(rt,w,c,s,f):
 mode=c['args'].get('reward',{}).get('mode');target=c['args']['target'];p=spec(rt,c,s)
 if mode not in p['talent_command']['modes']:raise RuleError('Explicit command/copy mode required')
 c['args']['red_slash']=False
 if mode=='COPY_NEXT':st(w,c['owner'],s).setdefault('copies',[]).append(target);return
 choices=options(w,target,s,physical=w.cards_in(target,'手牌'))
 if not choices:return
 answer=choose(w,c,s,'talent_use_card',choice_owner=target,options=choices,allow_pass=False)
 if answer not in choices:raise RuleError('Target must select a legal hand-card use')
 card=answer['card'];c['args']['red_slash']=answer['name'] in SLASH and w.effective(card,'color',target)=='red'
 c['args']['child_use']=use(rt,w,c,s,target,answer)

def red_cost(rt,w,c,s,f):
 if c['args'].get('red_slash') and w.players[c['owner']].alive:
  w.usage_counter.pop((c['owner'],s,'phase',w.phase_state['number']),None);w.lose_hp(c['owner'],1)

def self_rhythm(rt,w,c,s,f):
 p=spec(rt,c,s)['talent_rhythm'];c['args']['rhythm_effect']=rhythm(w,c)
 if rhythm(w,c)=='平':w.draw(c['owner'],p['draw'])
 else:w.recover(c['owner'],p['recover'],source=c['owner'])

def copies(rt,w,c,s,f):
 p=spec(rt,c,s)['talent_rhythm'];state=st(w,c['owner'],p['copy_from']);targets=c['args'].setdefault('copy_targets',state.pop('copies',[]));offset=c['args'].get('copy_offset',0)
 for i in range(offset,len(targets)):
  target=targets[i];c['args']['copy_offset']=i+1
  if not w.players[target].alive:continue
  before=w.pending_ids()
  if c['args']['rhythm_effect']=='平':w.draw(target,p['draw'])
  else:w.recover(target,p['recover'],source=c['owner'])
  if w.resolution_stack or w.pending_ids()-before:
   e=w._new('SKILL_CONTINUATION',c['owner'],skill=s);w.pending_skills[e.event_id]={'owner':c['owner'],'sid':s,'remaining':[f],'args':c['args'],'context_event_id':c['event'].event_id,'dependencies':list(w.pending_ids()-before),'continue_after_owner_death':True};e.status='SUSPENDED';w.event_stack.pop();return

def discard_draw(rt,w,c,s,f):
 target=c['args']['target'];c['args']['rhythm_effect']=rhythm(w,c)
 if rhythm(w,c)=='仄':w.draw(target,1);return
 pool=w.cards_in_zones(target,['HAND','EQUIPMENT'])
 if not pool:raise RuleError('Level rhythm needs a discardable target card')
 u=choose(w,c,s,'select_skill_card',target=target,candidates=pool)
 if u not in pool:raise RuleError('Invalid target discard')
 w.move_cards([u],'DISCARD_PILE',reason='discard',actor=c['owner'],source_skill=s)

def slash_invalidate(rt,w,c,s,f):
 target=c['args']['target']
 if c['args']['rhythm_effect']=='仄':st(w,c['owner'],s).setdefault('invalid',{})[target]=w.turn_state['number'];return
 if not w.players[target].alive:return
 choices=options(w,target,s,name='杀',ignore_distance=True,ignore_limit=True)
 if not choices:return
 answer=choose(w,c,s,'talent_use_card',choice_owner=target,options=choices,allow_pass=False)
 if answer not in choices:raise RuleError('Illegal requested virtual Slash')
 selected=list(answer['targets'])
 if c['owner'] in selected:
  candidates=[p for p,v in w.players.items() if v.alive and p!=target and p not in selected]
  extra=choose(w,c,s,'talent_extra_target',candidates=candidates)
  if extra is not None:
   if extra not in candidates:raise RuleError('Invalid additional Slash target')
   selected.append(extra)
 c['args']['child_use']=use(rt,w,c,s,target,{**answer,'targets':selected},ignore_distance=True,ignore_limit=True,count_exempt=True,declared_targets=selected)

def consume_invalid(rt,w,c,s,f):
 st(w,c['owner'],s)['invalid'].pop(c['event'].source,None);c['event'].cancelled=True

def wine_cost(rt,w,c,s,f):
 cards=c['args']['cards'];key=(c['owner'],s,'escalation',w.phase_state['number']);used=w.usage_counter.get(key,0)
 if len(cards)!=used or not no_wine(w,c,[]):raise RuleError('Wine gift cost equals earlier activations in this phase; no wine may be active')
 w.usage_counter[key]=used+1
 if cards:w.move_cards(cards,'DISCARD_PILE',reason='discard',actor=c['owner'],source_skill=s)

def target_wine(rt,w,c,s,f):
 t=c['args']['target']
 if w.players[t].alive:
  choices=options(w,t,s,name='酒')
  if choices:use(rt,w,c,s,t,choices[0])
  else:c['event'].payload['not_used_reason']='TARGET_CANNOT_LEGALLY_USE_WINE'
EFFECTS={'TALENT_COMMAND_OR_COPY':command,'TALENT_RED_SLASH_COST_AND_RESET':red_cost,'TALENT_RHYTHM_SELF':self_rhythm,'TALENT_RHYTHM_COPIES':copies,'TALENT_FLIP':flip_effect,'TALENT_DISCARD_OR_DRAW':discard_draw,'TALENT_SLASH_OR_INVALIDATE':slash_invalidate,'TALENT_CONSUME_INVALID':consume_invalid,'TALENT_WINE_COST':wine_cost,'TALENT_TARGET_WINE':target_wine}


def active_options(w,o,s,p):
 if p.get('talent_command'):return [{'target':t,'reward':{'mode':m}} for t,v in w.players.items() if t!=o and v.alive for m in p['talent_command']['modes']]
 if p.get('talent_rhythm') and not p.get('target'):return [{}]
 if p.get('talent_rhythm'):return [{'target':t} for t,v in w.players.items() if v.alive and (st(w,o,s)['rhythm']=='仄' or w.cards_in_zones(t,['HAND','EQUIPMENT']))]
 if p.get('talent_wine'):
  used=w.usage_counter.get((o,s,'escalation',w.phase_state['number']),0)
  return [{'cards':list(cs),'target':t} for cs in itertools.combinations(w.cards_in_zones(o,['HAND','EQUIPMENT']),used) for t,v in w.players.items() if v.alive]
 return None


def choice_values(error,ref):
 q=error.request
 if q['type']=='talent_use_card':return ([False] if q['allow_pass'] else [])+[{**v,'card':ref(v['card']) if v['card'] else None} for v in q['options']]
 if q['type']=='talent_extra_target':return [None]+q['candidates']
 return None


def requirements(p):
 if p.get('talent_command') or p.get('talent_wine') or p.get('talent_rhythm'):
  return [{'role':'SKILL_PAYOFF_RESOURCE','selector':{'zones':['HAND'],'names':['杀','火杀','雷杀','酒']},'ir_path':[],'mandatory':False,'conditions':['ACTUAL_CARD_USER_CHOOSES_TARGETS','RHYTHM_AND_PHASE_QUOTA_RESET','COLOR_AND_PENDING_USE_CHECKS','NEXT_USE_INVALIDATION_IS_NOT_A_PERMANENT_BAN']}]
 return []
