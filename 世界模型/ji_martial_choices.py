"""Damage-earned martial quotas, revealed-card choices and exact target effects."""
from .core import RuleError
from .advanced_mechanisms import choose
from .active_mechanisms import round_budget

def r(p):return {'ref':p}
def x(op,*a):return {'op':op,'args':list(a)}
O=r('owner');S=r('event.source');T=r('event.target')
BUDGET={'base':1,'damage_dealt':True,'damage_received':True,'maximum':5}
REVEAL=[{'op':'MARTIAL_REVEAL_LOST_HP'},{'op':'MARTIAL_SELECT_REVEALED'},
 {'op':'MARTIAL_TARGET_CHOICE'},{'op':'MARTIAL_GAIN_REVEALED'},
 {'op':'MARTIAL_REVEALED_RESTRICTION'},{'op':'MARTIAL_CLEANUP_REVEALED'}]
PROGRAMS={
 'ji.dianwei.kangyong':{'active':True,'condition':x('ROUND_SKILL_AVAILABLE'),'round_budget':dict(BUDGET),
  'martial_reveal':{'amount':'LOST_HP','modes':['SELECTED','REST'],'expires':'TURN_END'},
  'continue_after_owner_death':True,
  'effects':[{'op':'MARTIAL_CHARGE'},{'op':'LOSE_HP','target':O,'amount':1}]+REVEAL,
  'listeners':[{'stage':'AFTER_DAMAGE','optional':True,'continue_after_owner_death':True,
   'when':x('AND',x('EQ',T,O),x('GT',r('event.payload.final_amount'),0),x('ROUND_SKILL_AVAILABLE')),
   'effects':[{'op':'MARTIAL_CHARGE'}]+REVEAL}]},
 'ji.dianwei.qingqu':{'stage':'DYING_ENTER','optional':True,'limit':1,'limit_scope':'TURN',
  'when':x('EQ',T,O),
  'effects':[{'op':'MARTIAL_JUDGE_NEW_SUIT'},{'op':'MARTIAL_RECOVER_NEW_SUIT','amount':1}]},
 'ji.zhurong.xiangwei':{'public_turn_marks':['next_damage_bonus'],
  'assault_choice':{'name':'南蛮入侵','modes':['QUOTA','DAMAGE'],'bonus':1,'expires':'TURN_END'},
  'listeners':[
   {'stage':'PHASE_START_PREPARE','optional':True,'when':x('EQ',S,O),
    'effects':[{'op':'MARTIAL_USE_ASSAULT'},{'op':'MARTIAL_ASSAULT_REWARD'}]},
   {'stage':'DAMAGE_CAUSING','optional':False,'persistent_rule':True,'when':x('EQ',S,O),
    'effects':[{'op':'RESERVE_NEXT_DAMAGE_BONUS','mark':'next_damage_bonus'}]}]},
 'ji.zhurong.yanfeng':{'round_budget':dict(BUDGET),
  'martial_conversion':{'name':'火杀','miss_modes':['DAMAGE','DRAW_NULLIFY'],'damage':1,'draw':1,'expires':'TURN_END'},
  'conversion':{'zones':['HAND','EQUIPMENT'],'count':1,'outputs':['火杀'],'active_phase':True},
  'listeners':[
   {'stage':'CARD_USE_END','optional':False,'when':x('MARTIAL_OWN_MISSED_SINGLE_CONVERSION'),
    'effects':[{'op':'MARTIAL_MISS_CHOICE'},{'op':'MARTIAL_MISS_RESPONSE'},{'op':'MARTIAL_MARK_NEXT_SLASH'}]},
   {'stage':'TARGET_EFFECT_BEGIN','optional':False,'persistent_rule':True,'when':x('MARTIAL_NEXT_SLASH_INVALID'),
    'effects':[{'op':'MARTIAL_CONSUME_NEXT_SLASH'}]}]},
}
def st(w,o,s):return w.players[o].character.skill_state.setdefault(s,{})
def program(rt,c,s):return rt.installed[(c['owner'],s)]['program']
def actual_damage(w,eid):return [e for e in w.events if e.event_type=='DAMAGE' and e.payload.get('card_use')==eid and not e.cancelled and e.payload.get('final_amount',0)>0]
def missed(w,c,a):
 e=c['event'];return e.source==c['owner'] and e.skill==c['skill_id'] and e.payload.get('name')=='火杀' and len(e.payload.get('targets',[]))==1 and not actual_damage(w,e.event_id) and w.players[e.payload['targets'][0]].alive
def invalid(w,c,a):
 e=c['event'];target=e.payload.get('current_target')
 return e.source==c['owner'] and e.payload.get('name') in ('杀','火杀','雷杀') and st(w,c['owner'],c['skill_id']).get('invalid_next',{}).get(target)==w.turn_state['number']
def actor_used_suits(w,c,a):
 start=max((i for i,e in enumerate(w.events) if e.event_type=='TURN_START'),default=-1);actor=w.turn_state['actor']
 return sorted({e.payload.get('card_view',{}).get('suit') for e in w.events[start+1:] if e.source==actor and 'CARD_USING' in e.payload.get('timings',[]) and e.payload.get('card_view',{}).get('suit') is not None})
EXPRESSIONS={'MARTIAL_OWN_MISSED_SINGLE_CONVERSION':missed,'MARTIAL_NEXT_SLASH_INVALID':invalid,
 'MARTIAL_TURN_ACTOR_USED_SUITS':actor_used_suits}
def charge(rt,w,c,sid,f):
 p=program(rt,c,sid);number,used,limit=round_budget(w,c['owner'],sid,p)
 if used>=limit:raise RuleError('Martial quota exhausted; actual dealt/received damage required')
 w.usage_counter[(c['owner'],sid,'round',number)]=used+1
def prepare_conversion(rt,w,owner,sid,p,cards,name):
 if not p.get('martial_conversion'):return False
 charge(rt,w,{'owner':owner},sid,{})
 return True
def reveal(rt,w,c,sid,f):
 c['args']['revealed']=[]
 if not w.players[c['owner']].alive:return
 count=max(0,w.players[c['owner']].max_hp-w.players[c['owner']].hp)
 cards=w.take_top_cards(count,reason='skill_reveal');c['args']['revealed']=cards
 if cards:
  e=w._new('CARD_REVEAL',source=c['owner'],payload={'cards':cards,'visible_to':list(w.players)},skill=sid)
  w._stage(e,'CARD_REVEALED');w._end(e)
def select_revealed(rt,w,c,sid,f):
 cards=c['args']['revealed'];others=[p for p,v in w.players.items() if p!=c['owner'] and v.alive]
 if not cards or not others:return
 opts=[{'card':u,'target':p} for u in cards for p in others]
 choice=choose(w,c,sid,'martial_revealed_choice',options=opts)
 if choice not in opts:raise RuleError('Select one actual revealed card and another living player')
 c['args'].update(selected=choice['card'],choice_target=choice['target'],selected_color=w.effective(choice['card'],'color',c['owner']))
def target_choice(rt,w,c,sid,f):
 if not c['args'].get('selected'):return
 opts=program(rt,c,sid)['martial_reveal']['modes'];target=c['args']['choice_target']
 answer=choose(w,c,sid,'martial_mode',choice_owner=target,options=opts,public_context={
  'selected_card':c['args']['selected'],'selected_color':c['args']['selected_color'],
  'revealed_cards':list(c['args']['revealed']),'target':target})
 if answer not in opts:raise RuleError('Unknown revealed-card branch')
 c['args']['mode']=answer
def gain(rt,w,c,sid,f):
 c['args']['gained']=[]
 if not c['args'].get('mode') or not w.players[c['owner']].alive:return
 cards=[u for u in c['args']['revealed'] if (u==c['args']['selected'])==(c['args']['mode']=='SELECTED') and w.locate(u)[0]=='PROCESSING']
 c['args']['gained']=cards
 if cards:w.move_cards(cards,'HAND',c['owner'],reason='skill_gain',actor=c['owner'],source_skill=sid)
def restriction(rt,w,c,sid,f):
 if not c['args'].get('mode'):return
 target=c['args']['choice_target'];spec=program(rt,c,sid)['martial_reveal']
 if c['args']['mode']=='SELECTED':w.add_modifier(property='card_operation_prohibited',value={'color':c['args']['selected_color'],'operations':['USE','PLAY']},player=target,expires=spec['expires'],source_skill=sid)
 else:
  for u in c['args']['gained']:w.add_modifier(property='card_use_overrides',value={'target':target,'distance_unlimited':True,'quota_unlimited':True},player=c['owner'],card=u,expires=spec['expires'],source_skill=sid)
def cleanup(rt,w,c,sid,f):
 cards=[u for u in c['args']['revealed'] if w.locate(u)[0]=='PROCESSING']
 if cards:w.move_cards(cards,'DISCARD_PILE',reason='reveal_cleanup',actor=c['owner'],source_skill=sid)
def judge(rt,w,c,sid,f):
 c['args']['judgment']=w.judge(c['owner'],purpose={'kind':'SKILL','source_skill':sid,'source_player':c['owner']})
def recover_judge(rt,w,c,sid,f):
 suits=actor_used_suits(w,c,[])
 if c['args']['judgment']['suit'] not in suits and w.players[c['owner']].alive:w.recover(c['owner'],f['amount'],source=c['owner'])
def assault(rt,w,c,sid,f):
 from .ji_talent_control import use
 name=program(rt,c,sid)['assault_choice']['name']
 c['args']['child_use']=use(rt,w,c,sid,c['owner'],{'card':None,'name':name,'targets':[]})
def assault_reward(rt,w,c,sid,f):
 spec=program(rt,c,sid)['assault_choice'];damaged={e.target for e in actual_damage(w,c['args']['child_use'])}
 options=[v for v in spec['modes'] if v!='DAMAGE' or damaged]
 mode=choose(w,c,sid,'martial_mode',options=options)
 if mode not in options:raise RuleError('Damage bonus requires an actual damaged recipient')
 if mode=='DAMAGE':w.write_mark(c['owner'],sid,'next_damage_bonus',w.read_mark(c['owner'],sid,'next_damage_bonus')+spec['bonus'])
 else:
  for p,v in w.players.items():
   if p!=c['owner'] and v.alive and p not in damaged:w.add_modifier(property='card_use_overrides',value={'target':p,'distance_unlimited':False,'quota_unlimited':True},player=c['owner'],expires=spec['expires'],source_skill=sid)
def miss_choice(rt,w,c,sid,f):
 target=c['event'].payload['targets'][0];spec=program(rt,c,sid)['martial_conversion']
 answer=choose(w,c,sid,'martial_mode',choice_owner=target,options=spec['miss_modes'])
 if answer not in spec['miss_modes']:raise RuleError('Unknown missed-slash response')
 c['args'].update(miss_mode=answer,choice_target=target)
def miss_response(rt,w,c,sid,f):
 spec=program(rt,c,sid)['martial_conversion']
 if c['args']['miss_mode']=='DAMAGE':w.damage(c['args']['choice_target'],c['owner'],amount=spec['damage'],skill=sid)
 else:w.draw(c['owner'],spec['draw'])
def mark_next(rt,w,c,sid,f):
 if c['args']['miss_mode']=='DRAW_NULLIFY':st(w,c['owner'],sid).setdefault('invalid_next',{})[c['args']['choice_target']]=w.turn_state['number']
def consume_invalid(rt,w,c,sid,f):
 target=c['event'].payload['current_target'];st(w,c['owner'],sid)['invalid_next'].pop(target,None)
 c['event'].payload.setdefault('target_flags',{}).setdefault(target,{})['effect_nullified']=True
EFFECTS={'MARTIAL_CHARGE':charge,'MARTIAL_REVEAL_LOST_HP':reveal,'MARTIAL_SELECT_REVEALED':select_revealed,
 'MARTIAL_TARGET_CHOICE':target_choice,'MARTIAL_GAIN_REVEALED':gain,'MARTIAL_REVEALED_RESTRICTION':restriction,
 'MARTIAL_CLEANUP_REVEALED':cleanup,'MARTIAL_JUDGE_NEW_SUIT':judge,'MARTIAL_RECOVER_NEW_SUIT':recover_judge,
 'MARTIAL_USE_ASSAULT':assault,'MARTIAL_ASSAULT_REWARD':assault_reward,'MARTIAL_MISS_CHOICE':miss_choice,
 'MARTIAL_MISS_RESPONSE':miss_response,'MARTIAL_MARK_NEXT_SLASH':mark_next,'MARTIAL_CONSUME_NEXT_SLASH':consume_invalid}
def choice_values(error,ref):
 if error.request['type'] in ('martial_mode','martial_revealed_choice'):return error.request['options']
 return None
def requirements(p):
 out=[]
 if any(f.get('op')=='MARTIAL_JUDGE_NEW_SUIT' for f in p.get('effects',[])):out.append({'role':'JUDGMENT_SUPPORT','selector':{'attribute_conditions':[x('NOT_IN',r('judgment.suit'),x('MARTIAL_TURN_ACTOR_USED_SUITS'))]},'ir_path':['effects'],'mandatory':False,'conditions':['CURRENT_TURN_ACTOR_USED_SUITS_NOT_OWNER_ALL_HISTORY','FINAL_REPLACED_JUDGMENT_SUIT','ONCE_PER_TURN_DYING_ENTRY']})
 if p.get('martial_reveal'):out.append({'role':'GAIN_CARD','selector':{'zones':['DRAW_PILE'],'count':'LOST_HP'},'ir_path':['martial_reveal'],'mandatory':False,'conditions':['ACTUAL_DAMAGE_EARNED_ROUND_BUDGET','OTHER_PLAYER_DECIDES_SELECTED_OR_REST','EXACT_UID_AND_TARGET_TURN_OVERRIDE_OR_COLOR_USE_PLAY_BAN']})
 if p.get('martial_conversion'):out.append({'role':'CONVERSION_MATERIAL','selector':{'zones':p['conversion']['zones'],'count':1},'ir_path':['conversion'],'outputs':['火杀'],'mandatory':False,'conditions':['MATERIAL_MOVES_AS_USE_NOT_DISCARD','NORMAL_SLASH_QUOTA_AND_DISTANCE','ACTUAL_DAMAGE_EARNED_ROUND_BUDGET','MISS_SINGLE_TARGET_ADVERSARIAL_CHOICE']})
 if p.get('assault_choice'):out.append({'role':'SKILL_PAYOFF_RESOURCE','selector':{'names':['杀','火杀','雷杀']},'ir_path':['assault_choice'],'mandatory':False,'conditions':['ASSAULT_FINISH_BEFORE_BRANCH','NO_ACTUAL_DAMAGE_DISALLOWS_NEXT_DAMAGE_BONUS','QUOTA_TARGETS_EXCLUDE_ACTUAL_DAMAGE_RECIPIENTS']})
 return out
