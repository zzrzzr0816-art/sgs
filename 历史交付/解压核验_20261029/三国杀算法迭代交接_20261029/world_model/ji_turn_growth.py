"""Parameterized revealed-deck growth, turn penalties and duel advancement."""
import itertools
from .core import RuleError
from .advanced_mechanisms import choose
from .active_mechanisms import category,round_info

def r(p):return {'ref':p}
def x(op,*args):return {'op':op,'args':list(args)}
O=r('owner');S=r('event.source')
PROGRAMS={
 'ji.caozhi.caiyi':{'stage':'AFTER_CARD_MOVE','optional':True,'limit':1,'limit_scope':'TURN',
  'enabled_when':x('GROWTH_NOT_BLOCKED','ROUND'),'public_states':['activations','blocked_round'],
  'growth_reveal':{'extra_per_activation':1,'maximum_extra':3,'colors':['red','black']},
  'when':x('GROWTH_LAST_HAND_CATEGORY_USED'),
  'continue_after_owner_death':True,
  'effects':[{'op':'GROWTH_REVEAL_TOP'},{'op':'GROWTH_GAIN_REVEALED_COLOR'},{'op':'GROWTH_CLEANUP_REVEALED'}]},
 'ji.caozhi.aoxiang':{'active':True,'limit':1,'limit_scope':'TURN',
  'granted_use':{'name':'酒','self_rescue':True,'limit':1,'scope':'TURN'},
  'penalty':{'target_skill':'ji.曹植.skill_1','expires':'ROUND_END','options':['TURN_OVER','DISABLE']},
  'effects':[{'op':'GROWTH_USE_VIRTUAL','name':'酒','self_target':True},
   {'op':'GROWTH_GAIN_MISSING_CATEGORY','selection':'UNIFORM_RANDOM','zones':['DRAW_PILE']},
   {'op':'GROWTH_REGISTER_PENALTY'}],
  'listeners':[{'stage':'TURN_END','optional':False,'persistent_rule':True,'when':x('GROWTH_PENALTY_DUE'),
   'effects':[{'op':'GROWTH_RESOLVE_PENALTY'}]}]},
 'ji.sunce.taoni':{'stage':'PHASE_START_PLAY','optional':True,'when':x('EQ',S,O),
  'quantity_domain':{'type':'INTEGER','min':1,'max':None,'policy_candidates':'UP_TO_CURRENT_HP_NOT_LEGALITY_CAP'},
  'effects':[{'op':'GROWTH_CHOOSE_HP'},{'op':'LOSE_HP','target':O,'amount':r('args.amount')},
   {'op':'DRAW','player':O,'count':r('args.amount')},
   {'op':'GROWTH_DISTRIBUTE_MARK','mark':'讨逆'},
   {'op':'MODIFIER','property':'hand_limit','operation':'SET','value':x('GROWTH_MAX_HP'),'expires':'TURN_END','player':O}]},
 'ji.sunce.dingye':{'stage':'PHASE_START_FINISH','optional':False,'when':x('EQ',S,O),
  'effects':[{'op':'RECOVER','target':O,'amount':x('GROWTH_DAMAGED_OTHER_COUNT')}]},
 'ji.sunce.pingjiang':{'active':True,'limit':1,'limit_scope':'TURN','target':{'other':True},
  'enabled_when':x('GROWTH_NOT_BLOCKED','TURN'),'public_states':['blocked_turn'],
  'marked_duel':{'mark':'讨逆','name':'决斗','response_bonus':1,'damage_bonus':1,'expires':'TURN_END'},
  'condition':x('GROWTH_NOT_BLOCKED','TURN'),
  'effects':[{'op':'GROWTH_SPEND_MARK'},{'op':'GROWTH_USE_VIRTUAL','name':'决斗','self_target':False},
   {'op':'GROWTH_DUEL_OUTCOME'}],
  'listeners':[{'stage':'DAMAGE_CAUSING','optional':False,'persistent_rule':True,'when':x('GROWTH_OWN_UPGRADED_DUEL_DAMAGE'),
   'effects':[{'op':'EVENT_ADD','field':'amount','value':x('GROWTH_DUEL_DAMAGE_BONUS')}]}]},
}

def st(w,owner,sid):return w.players[owner].character.skill_state.setdefault(sid,{})
def program(w,c):return w.standard_runtime.installed[(c['owner'],c['skill_id'])]['program']
def last_category(w,c,a):
 e=c['event'];owner=c['owner']
 if e.payload.get('reason')!='use_card' or e.source!=owner:return False
 lost=[u for u,loc in e.payload.get('from',{}).items() if loc[0]=='HAND' and loc[1]==owner]
 return bool(lost) and any(not any(category(w,v,owner)==category(w,u,owner) for v in w.cards_in(owner,'手牌')) for u in lost)
def not_blocked(w,c,a):
 state=st(w,c['owner'],c['skill_id']);scope=a[0]
 return state.get('blocked_round')!=round_info(w)[0] if scope=='ROUND' else state.get('blocked_turn')!=w.turn_state['number']
def penalty_due(w,c,a):return w.players[c['owner']].alive and st(w,c['owner'],c['skill_id']).get('penalty_turn')==w.turn_state['number']
def turn_events(w):
 n=max((i for i,e in enumerate(w.events) if e.event_type=='TURN_START'),default=-1);return w.events[n+1:]
def other_damaged(w,c,a):return len({e.target for e in turn_events(w) if e.event_type=='DAMAGE' and e.target!=c['owner'] and not e.cancelled and e.payload.get('final_amount',0)>0})
def duel_bonus(w,c,a):
 state=st(w,c['owner'],c['skill_id']);return state.get('damage_bonus',0) if state.get('bonus_turn')==w.turn_state['number'] else 0
def own_duel_damage(w,c,a):
 e=c['event'];use=next((v for v in w.events if v.event_id==e.payload.get('card_use')),None)
 return bool(use and use.source==c['owner'] and e.payload.get('card_view',{}).get('name')=='决斗' and duel_bonus(w,c,a)>0)
EXPRESSIONS={'GROWTH_LAST_HAND_CATEGORY_USED':last_category,'GROWTH_NOT_BLOCKED':not_blocked,
 'GROWTH_PENALTY_DUE':penalty_due,'GROWTH_MAX_HP':lambda w,c,a:w.players[c['owner']].max_hp,
 'GROWTH_DAMAGED_OTHER_COUNT':other_damaged,'GROWTH_OWN_UPGRADED_DUEL_DAMAGE':own_duel_damage,
 'GROWTH_DUEL_DAMAGE_BONUS':duel_bonus}

def reveal_top(rt,w,c,sid,f):
 state=st(w,c['owner'],sid);spec=program(w,{**c,'skill_id':sid})['growth_reveal']
 state['activations']=state.get('activations',0)+1
 n=len({category(w,u,c['owner']) for u in w.cards_in(c['owner'],'手牌')})+min(spec['maximum_extra'],state['activations']*spec['extra_per_activation'])
 cards=w.take_top_cards(n,reason='skill_reveal')
 c['args']['revealed_cards']=cards
 if not cards:return
 e=w._new('CARD_REVEAL',source=c['owner'],payload={'cards':cards,'visible_to':list(w.players)},skill=sid)
 w._stage(e,'CARD_REVEALED');w._end(e)
def gain_color(rt,w,c,sid,f):
 cards=c['args']['revealed_cards']
 if not cards or not w.players[c['owner']].alive:return
 spec=program(w,{**c,'skill_id':sid})['growth_reveal']
 color=choose(w,c,sid,'growth_color',options=spec['colors'],cards=cards)
 if color not in spec['colors']:raise RuleError('Invalid revealed color')
 selected=[u for u in cards if w.locate(u)[0]=='PROCESSING' and w.effective(u,'color',c['owner'])==color]
 if selected:w.move_cards(selected,'HAND',c['owner'],reason='skill_gain',actor=c['owner'],source_skill=sid)
def cleanup_revealed(rt,w,c,sid,f):
 cards=c['args']['revealed_cards']
 remaining=[u for u in cards if w.locate(u)[0]=='PROCESSING']
 if remaining:w.move_cards(remaining,'DISCARD_PILE',reason='reveal_cleanup',actor=c['owner'],source_skill=sid)

def use_virtual(rt,w,c,sid,f):
 v=w.virtual_card(f['name'],[]);v.update(source_skill=sid,rank_verification='pending')
 target=c['owner'] if f['self_target'] else c['args']['target']
 c['args']['child_use']=w.use_card(c['owner'],v,[target])

def missing_category(rt,w,c,sid,f):
 kinds={category(w,u,c['owner']) for u in w.cards_in(c['owner'],'手牌')}
 pool=[u for u in w.zones[('DRAW_PILE',None,None)] if category(w,u,c['owner']) not in kinds]
 if pool:w.move_cards([w.rng.choice(pool)],'HAND',c['owner'],reason='skill_gain',actor=c['owner'],source_skill=sid)
def register_penalty(rt,w,c,sid,f):st(w,c['owner'],sid)['penalty_turn']=w.turn_state['number']
def resolve_penalty(rt,w,c,sid,f):
 state=st(w,c['owner'],sid);spec=program(w,{**c,'skill_id':sid})['penalty']
 options=[m for m in spec['options'] if m!='TURN_OVER' or w.players[c['owner']].face_up]
 mode=choose(w,c,sid,'growth_penalty',options=options)
 if mode not in options:raise RuleError('Invalid turn-end penalty')
 state.pop('penalty_turn',None)
 if mode=='TURN_OVER':w.turn_over(c['owner'],skill=sid)
 else:st(w,c['owner'],spec['target_skill'])['blocked_round']=round_info(w)[0]
def choose_hp(rt,w,c,sid,f):
 n=c['args'].get('amount')
 if n is None:n=choose(w,c,sid,'growth_hp',minimum=1,maximum=None,candidates=list(range(1,max(1,w.players[c['owner']].hp)+1)))
 if type(n) is not int or n<1:raise RuleError('HP loss must be a positive integer; policy candidates are not a legality ceiling')
 c['args']['amount']=n
def distribute(rt,w,c,sid,f):
 others=[p for p,v in w.players.items() if p!=c['owner'] and v.alive]
 targets=c['args'].get('targets')
 if targets is None:targets=choose(w,c,sid,'growth_mark_targets',candidates=others,maximum=min(c['args']['amount'],len(others)))
 if not isinstance(targets,list) or len(set(targets))!=len(targets) or not set(targets)<=set(others) or len(targets)>c['args']['amount']:raise RuleError('Invalid marked player selection')
 for p in targets:w.players[p].character.marks[f['mark']]=w.players[p].character.marks.get(f['mark'],0)+1
def spend_mark(rt,w,c,sid,f):
 spec=program(w,{**c,'skill_id':sid})['marked_duel'];target=c['args']['target'];n=w.players[target].character.marks.get(spec['mark'],0)
 if n<1:raise RuleError('Target lacks required mark')
 w.players[target].character.marks[spec['mark']]=n-1
def duel_outcome(rt,w,c,sid,f):
 event=next(e for e in w.events if e.event_id==c['args']['child_use']);winner=event.payload.get('duel_winner')
 if winner is None:return # Nullified/prevented/cancelled card is neither a win nor a loss.
 state=st(w,c['owner'],sid);spec=program(w,{**c,'skill_id':sid})['marked_duel']
 if winner==c['owner']:
  state.update(bonus_turn=w.turn_state['number'],damage_bonus=spec['damage_bonus'])
  w.add_modifier(property='duel_response_count',operation='ADD',value=spec['response_bonus'],player=c['owner'],expires='TURN_END',source_skill=sid)
 else:state['blocked_turn']=w.turn_state['number']
EFFECTS={'GROWTH_REVEAL_TOP':reveal_top,'GROWTH_GAIN_REVEALED_COLOR':gain_color,
 'GROWTH_CLEANUP_REVEALED':cleanup_revealed,'GROWTH_USE_VIRTUAL':use_virtual,
 'GROWTH_GAIN_MISSING_CATEGORY':missing_category,'GROWTH_REGISTER_PENALTY':register_penalty,
 'GROWTH_RESOLVE_PENALTY':resolve_penalty,'GROWTH_CHOOSE_HP':choose_hp,
 'GROWTH_DISTRIBUTE_MARK':distribute,'GROWTH_SPEND_MARK':spend_mark,'GROWTH_DUEL_OUTCOME':duel_outcome}

def active_options(w,owner,sid,p):
 if p.get('marked_duel'):
  return [{'target':t} for t,v in w.players.items() if t!=owner and v.alive and v.character.marks.get(p['marked_duel']['mark'],0)>0]
 return None
def choice_values(error,ref):
 r=error.request;k=r['type']
 if k in ('growth_color','growth_penalty'):return r['options']
 if k=='growth_hp':return r['candidates']
 if k=='growth_mark_targets':return [list(ps) for n in range(r['maximum']+1) for ps in itertools.combinations(r['candidates'],n)]
 return None
def rescue_options(w,owner,sid,p,target):
 spec=p.get('granted_use')
 if not spec or not spec.get('self_rescue') or owner!=target or w.usage_counter.get((owner,sid,'turn',w.turn_state['number']),0)>=p['limit']:return []
 return [{}]
def activate_rescue(rt,w,owner,sid,p,args):
 if not rescue_options(w,owner,sid,p,owner):raise RuleError('Self-rescue skill quota exhausted')
 if not any(v['dying']==owner for v in w.resolution_stack):raise RuleError('Self-rescue needs own dying window')
 w.usage_counter[(owner,sid,'turn',w.turn_state['number'])]=1
 v=w.virtual_card(p['granted_use']['name'],[]);v.update(source_skill=sid,rank_verification='pending')
 w.rescue(owner,owner,v)
 event=next(e for e in reversed(w.events) if e.event_type=='CARD_USE' and e.skill==sid)
 c={'owner':owner,'skill_id':sid,'event':event,'args':{}}
 missing_category(rt,w,c,sid,p['effects'][1]);register_penalty(rt,w,c,sid,p['effects'][2])
def requirements(p):
 result=[]
 if p.get('growth_reveal'):result.append({'role':'TRIGGER_CARD','selector':{'zones':['HAND'],'category':'LAST_OF_CATEGORY_USED'},'ir_path':['growth_reveal'],'mandatory':False,'conditions':['ACTUAL_USE_NOT_PLAY_OR_DISCARD','ONCE_TURN','REVEAL_BEFORE_COLOR_CHOICE','MATCH_GROWTH_UP_TO_THREE']})
 if p.get('granted_use'):result.append({'role':'SKILL_PAYOFF_RESOURCE','selector':{'names':['杀','火杀','雷杀']},'ir_path':['granted_use'],'mandatory':False,'conditions':['WINE_NORMAL_QUOTA_OR_SELF_RESCUE','TURN_END_PENALTY_REQUIRED','RANDOM_GAIN_MISSING_CATEGORY']})
 if p.get('marked_duel'):result.append({'role':'SKILL_PAYOFF_RESOURCE','selector':{'names':['杀','火杀','雷杀']},'ir_path':['marked_duel'],'mandatory':False,'conditions':['TARGET_HAS_SPENDABLE_MARK','REAL_DUEL_WINNER_NOT_DAMAGE_INFERENCE','TURN_BONUS_OR_TURN_DISABLE']})
 return result
