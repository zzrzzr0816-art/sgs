"""Source-bound grants, delayed retaliation and equipped-card combat programs."""
from .core import RuleError
from .advanced_mechanisms import choose
from .active_mechanisms import round_info


def r(p):return {'ref':p}
def x(op,*a):return {'op':op,'args':list(a)}
O=r('owner');S=r('event.source');T=r('event.target')
SLASH=['杀','火杀','雷杀'];EQUIP=['武器','防具','坐骑（-1）','坐骑（+1）']
PROGRAMS={
 'ji.wangyi.zuoqing':{'active':True,'target':{'other':False},'cards':{'zones':['HAND','EQUIPMENT'],'min':0,'max':1},
  'guard_grant':{'quota':'PER_TARGET_PHASE','hp_cost':1,'equipment_cost':1,'names':SLASH,'draw':2,'minimum_uses':1,'modes':['USE','PLAY']},
  'effects':[{'op':'GUARD_PAY_GRANT_COST'},{'op':'GUARD_GAIN_SLASH'},{'op':'GUARD_SET_GRANT'}],
  'listeners':[{'stage':stage,'optional':False,'persistent_rule':True,'when':x('GUARD_MATCHING_GRANTED_SLASH',mode),
   'effects':[{'op':'GUARD_CONSUME_GRANT_DRAW','mode':mode}]} for stage,mode in [('CARD_USING','USE'),('CARD_PLAYING','PLAY')]]},
 'ji.wangyi.jianchou':{'stage':'AFTER_DAMAGE','optional':True,'limit':2,'limit_scope':'ROUND',
  'when':x('GUARD_REAL_CARD_DAMAGE',SLASH+['决斗']),
  'retaliation':{'name':'决斗','timing':'CARD_USE_END','user':'DAMAGE_TARGET','target':'DAMAGE_SOURCE'},
  'effects':[{'op':'GUARD_QUEUE_RETALIATION'}],
  'listeners':[{'stage':'CARD_USE_END','optional':False,'persistent_rule':True,'when':x('GUARD_QUEUED_USE'),
   'effects':[{'op':'GUARD_FLUSH_RETALIATION'},{'op':'GUARD_FLUSH_RETALIATION'}]}]},
 'ji.xuchu.huhou':{'conversion':{'zones':['HAND','EQUIPMENT'],'count':1,'categories':EQUIP,'outputs':['杀']},
  'blocked_opponent_responses':{'use_names':['决斗'],'names':SLASH,'operation':'play_card'},
  'equipment_damage':{'names':SLASH+['决斗'],'per_material':1,'duel_materials':'ACTUAL_CONVERTED_RESPONSES_IN_THIS_USE'},
  'stage':'DAMAGE_CAUSING','optional':False,'when':x('GUARD_EQUIPMENT_DAMAGE'),
  'effects':[{'op':'EVENT_ADD','field':'amount','value':x('GUARD_EQUIPMENT_BONUS')}]},
 'ji.xuchu.wuwei':{'stage':'PHASE_START_FINISH','optional':True,'when':x('EQ',S,O),'choice_target':{'other':False},
  'public_states':['protected'],'guard_protection':{'expiry':'NEXT_OWNER_TURN_START','hp_condition':'TARGET_NOT_GREATER_THAN_OWNER','name':'决斗'},
  'effects':[{'op':'GUARD_PROTECT'}],
  'listeners':[
   {'stage':'TURN_START','optional':False,'persistent_rule':True,'when':x('EQ',S,O),'effects':[{'op':'GUARD_EXPIRE'}]},
   {'stage':'AFTER_BECOME_TARGET','optional':False,'persistent_rule':True,'when':x('GUARD_PROTECTED_DAMAGE_CARD'),
    'effects':[{'op':'TARGET_FLAG','field':'effect_nullified','value':True},{'op':'GUARD_QUEUE_PROTECTION_DUEL'}]},
   {'stage':'CARD_USE_END','optional':False,'persistent_rule':True,'when':x('GUARD_QUEUED_USE'),
    'effects':[{'op':'GUARD_FLUSH_RETALIATION'}]}]},
}


def st(w,o,s):return w.players[o].character.skill_state.setdefault(s,{})
def spec(rt,o,s,key):return rt.installed[(o,s)]['program'][key]
def quota(w,o,s,t):return (o,s,'grant',w.phase_state['number'],t)
def state(c,w):return st(w,c['owner'],c['skill_id'])
def use_event(w,e):
 uid=e.payload.get('card_use') or e.payload.get('use_id')
 return next((u for u in w.events if u.event_id==uid and u.event_type=='CARD_USE'),None)
def real_damage(w,c,a):
 e=c['event'];return e.payload.get('final_amount',0)>0 and e.source in w.players and e.target in w.players and e.payload.get('card_view',{}).get('name') in a[0] and use_event(w,e) is not None

def grant_match(w,c,a):
 e=c['event'];buffs=state(c,w).get('grants',{}).get(e.source,[])
 return e.payload.get('card_view',{}).get('name') in SLASH and any(buff.get('mode')==a[0] and buff.get('remaining',0)>0 for buff in buffs)

def queued(w,c,a):return bool(state(c,w).get('queue',{}).get(c['event'].event_id))
def protected(w,c,a):
 e=c['event'];target=state(c,w).get('protected');v=e.payload.get('card_view',{});source_use=use_event(w,e)
 if not target or e.target!=target or not w.players[target].alive or w.players[target].hp>w.players[c['owner']].hp:return False
 if source_use and source_use.skill==c['skill_id']:return False
 from .card_models import rule_for
 try:effects=rule_for(v.get('name'))['effects']
 except KeyError:return False
 return any(effect['op']=='DAMAGE' for effect in effects)

def equipment_bonus(w,c,a):
 e=c['event'];o=c['owner'];use=use_event(w,e)
 if e.source!=o or not use or e.payload.get('card_view',{}).get('name') not in SLASH+['决斗']:return 0
 if use.payload['name'] in SLASH:
  return len(use.payload.get('subcards',[])) if use.skill==c['skill_id'] else 0
 return sum(len(v.payload.get('subcards',[])) for v in w.events if v.event_type=='CARD_RESPONSE' and v.source==o and
  v.payload.get('responds_to')==use.event_id and v.payload.get('card_view',{}).get('source_skill')==c['skill_id'])
EXPRESSIONS={'GUARD_REAL_CARD_DAMAGE':real_damage,'GUARD_MATCHING_GRANTED_SLASH':grant_match,'GUARD_QUEUED_USE':queued,
 'GUARD_PROTECTED_DAMAGE_CARD':protected,'GUARD_EQUIPMENT_BONUS':equipment_bonus,
 'GUARD_EQUIPMENT_DAMAGE':lambda w,c,a:equipment_bonus(w,c,a)>0}


def pay(rt,w,c,sid,f):
 o=c['owner'];t=c['args']['target'];cards=c['args']['cards'];data=spec(rt,o,sid,'guard_grant')
 if w.usage_counter.get(quota(w,o,sid,t)):raise RuleError('Grant already used on this target this phase')
 if cards and (len(cards)!=data['equipment_cost'] or any(w.effective(u,'category',o) not in EQUIP for u in cards)):raise RuleError('Grant needs equipment material or HP')
 w.usage_counter[quota(w,o,sid,t)]=1
 if cards:w.move_cards(cards,'DISCARD_PILE',reason='discard',actor=o,source_skill=sid)
 else:w.lose_hp(o,data['hp_cost'])

def gain(rt,w,c,sid,f):
 t=c['args']['target'];data=spec(rt,c['owner'],sid,'guard_grant')
 if not w.players[t].alive:return
 uid=next((u for u in w.zones[('DRAW_PILE',None,None)] if w.effective(u,'name',t) in data['names']),None)
 if uid:w.move_cards([uid],'HAND',t,reason='skill_gain',actor=c['owner'],source_skill=sid)

def set_grant(rt,w,c,sid,f):
 t=c['args']['target'];data=spec(rt,c['owner'],sid,'guard_grant')
 mode=c['args'].get('reward',{}).get('mode')
 if mode not in data['modes']:raise RuleError('Grant needs explicit use/play mode')
 n=max(data['minimum_uses'],w.players[c['owner']].max_hp-w.players[c['owner']].hp)
 state({**c,'skill_id':sid},w).setdefault('grants',{}).setdefault(t,[]).append({'mode':mode,'remaining':n})

def grant_draw(rt,w,c,sid,f):
 buffs=[buff for buff in state(c,w)['grants'][c['event'].source] if buff['mode']==f['mode'] and buff['remaining']>0]
 for buff in buffs:buff['remaining']-=1
 if w.players[c['event'].source].alive:w.draw(c['event'].source,len(buffs)*spec(rt,c['owner'],sid,'guard_grant')['draw'])

def queue(rt,w,c,sid,f):
 e=c['event'];uid=e.payload['card_use']
 state(c,w).setdefault('queue',{}).setdefault(uid,[]).append({'user':e.target,'target':e.source})

def protect(rt,w,c,sid,f):state(c,w)['protected']=c['args']['target']
def expire(rt,w,c,sid,f):state(c,w).pop('protected',None)
def queue_protection(rt,w,c,sid,f):
 e=c['event'];state(c,w).setdefault('queue',{}).setdefault(e.payload['use_id'],[]).append({'user':e.source,'target':c['owner']})

def flush(rt,w,c,sid,f):
 q=state(c,w).get('queue',{}).get(c['event'].event_id,[])
 if not q:return
 request=q.pop(0);o=request['user'];t=request['target']
 if not w.players[o].alive or not w.players[t].alive or o==t:return
 v=w.virtual_card('决斗',[]);v.update(source_skill=sid,rank_verification='pending',category='锦囊牌')
 permission={'owner':o,'skill_id':sid,'name':'决斗','authorized_stage':'SKILL_REQUEST'}
 old=getattr(w,'_active_skill_use_permission',None);w._active_skill_use_permission=permission
 try:
  eid=w.use_card(o,v,[t]);next(e for e in w.events if e.event_id==eid).payload['guard_generated_by']=sid
 finally:w._active_skill_use_permission=old
EFFECTS={'GUARD_PAY_GRANT_COST':pay,'GUARD_GAIN_SLASH':gain,'GUARD_SET_GRANT':set_grant,'GUARD_CONSUME_GRANT_DRAW':grant_draw,
 'GUARD_QUEUE_RETALIATION':queue,'GUARD_PROTECT':protect,'GUARD_EXPIRE':expire,'GUARD_QUEUE_PROTECTION_DUEL':queue_protection,'GUARD_FLUSH_RETALIATION':flush}


def active_options(w,o,s,p):
 if not p.get('guard_grant'):return None
 return [{'cards':cards,'target':t,'reward':{'mode':m}} for t,v in w.players.items() if v.alive and not w.usage_counter.get(quota(w,o,s,t))
  for cards in [[]]+[[u] for u in w.cards_in_zones(o,['HAND','EQUIPMENT']) if w.effective(u,'category',o) in EQUIP] for m in p['guard_grant']['modes']]


def requirements(p):
 needs=[]
 if p.get('guard_grant'):needs.append({'role':'SKILL_COST','selector':{'categories':EQUIP,'zones':['HAND','EQUIPMENT']},'ir_path':['guard_grant'],'mandatory':False,'conditions':['ALTERNATIVE_ONE_HP_COST','PER_TARGET_PHASE_QUOTA','USE_OR_PLAY_GRANT_DISTINCT','X_AFTER_COST_MINIMUM_ONE']})
 if p.get('equipment_damage'):needs.append({'role':'CONVERSION_MATERIAL','selector':{'categories':EQUIP,'zones':['HAND','EQUIPMENT']},'ir_path':['equipment_damage'],'mandatory':False,'conditions':['MATERIAL_COUNT_IN_THIS_SLASH_OR_DUEL','NEVER_CARRY_BONUS_TO_UNRELATED_USE']})
 return needs
