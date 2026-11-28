"""Executable history-only damage, revealed-card choices and inherited support."""
from .core import RuleError
from .advanced_mechanisms import choose,resource_add
from .active_mechanisms import round_info
from .ji_talent_control import options,use


def r(p):return {'ref':p}
def x(op,*a):return {'op':op,'args':list(a)}
O=r('owner');S=r('event.source');T=r('event.target');SLASH=['杀','火杀','雷杀']
PROGRAMS={
 'ji.zhenji.siyuan':{'stage':'AFTER_DAMAGE','optional':True,'choice_target':{'other':True},'continue_after_owner_death':True,
  'when':x('MEMORY_SELF_DAMAGE_WITH_SOURCE'),'effects':[{'op':'MEMORY_RECORD_HISTORY_DAMAGE','amount':1},
   {'op':'DRAW','player':O,'count':1},{'op':'DRAW','player':r('args.target'),'count':1}]},
 'ji.zhenji.shenfu':{'stage':'AFTER_DAMAGE','optional':False,'when':x('EQ',r('event.payload.final_amount'),1),
  'memory_reveal':{'resource':'洛神','maximum':6,'modes':['USE_BLACK','GAIN_RED']},
  'effects':[{'op':'MEMORY_ADD_CAPPED_RESOURCE'}],
  'listeners':[{'stage':'PHASE_START_FINISH','optional':False,'continue_after_owner_death':True,
   'when':x('EQ',S,O),'effects':[{'op':'MEMORY_REVEAL_MARKS'},{'op':'MEMORY_CHOOSE_REVEAL_MODE'},
   *[{'op':'MEMORY_NEXT_BLACK_USE'} for _ in range(6)],{'op':'MEMORY_REVEAL_CLEANUP'}]}]},
 'ji.taishici.jiaofeng':{'stage':'PHASE_START_PLAY','optional':True,'when':x('EQ',S,O),'choice_target':{'other':True},
  'public_states':['extra_target','extra_turn'],
  'memory_modes':{'modes':['GAIN_WINE','EXTRA_TARGET'],'maximum':2},
  'effects':[{'op':'MEMORY_CHOOSE_MODES'},{'op':'MEMORY_GAIN_SLASH'},{'op':'MEMORY_OWNER_WINE'},
   {'op':'MEMORY_TARGET_WINE'},{'op':'MEMORY_SET_EXTRA'},{'op':'MEMORY_BOTH_TARGET_SLASH'}],
  'queries':[{'property':'slash_extra_target_count','operation':'ADD','value':x('MEMORY_EXTRA_ACTIVE')}],
  'listeners':[{'stage':'TARGET_SELECT_BEGIN','optional':False,'when':x('MEMORY_APPLIES_EXTRA'),
   'effects':[{'op':'MEMORY_ADD_REQUIRED_TARGET'}]}]},
 'ji.taishici.jizhi':{'stage':'AFTER_DAMAGE','optional':True,'when':x('MEMORY_OWN_USE_DAMAGE'),
  'choice_target':{'other':False},'memory_next_phase':{'draw':2,'slash':2,'scope':'PER_TARGET_ROUND'},
  'effects':[{'op':'MEMORY_GRANT_NEXT_PHASE'}],
  'listeners':[
   {'stage':'DRAW_MODIFY','optional':False,'persistent_rule':True,'when':x('MEMORY_NEXT_DRAW'),
    'effects':[{'op':'MEMORY_CONSUME_NEXT_DRAW'}]},
   {'stage':'PHASE_START_PLAY','optional':False,'persistent_rule':True,'when':x('MEMORY_NEXT_PLAY'),
    'effects':[{'op':'MEMORY_CONSUME_NEXT_PLAY'}]},
   {'stage':'DEATH_EFFECT','optional':True,'persistent_rule':True,'continue_after_owner_death':True,
    'when':x('EQ',T,O),'choice_target':{'other':True},'effects':[{'op':'MEMORY_PASS_SKILL'}]}]},
}


def st(w,o,s):return w.players[o].character.skill_state.setdefault(s,{})
def state(w,c):return st(w,c['owner'],c['skill_id'])
def root(rt,c,s):return rt.installed[(c['owner'],s)]['program']
def self_damage(w,c,a):return c['event'].target==c['owner'] and c['event'].source in w.players

def extra_active(w,c,a):
 s=state(w,c);return int(s.get('extra_turn')==w.turn_state['number'] and s.get('extra_target') in w.players and w.players[s['extra_target']].alive)

def extra_applies(w,c,a):return c['event'].source==c['owner'] and c['event'].payload.get('name') in SLASH+['决斗'] and extra_active(w,c,a)>0

def own_damage(w,c,a):
 e=c['event'];use_id=e.payload.get('card_use');use=next((u for u in w.events if u.event_id==use_id),None)
 return bool(use and use.source==c['owner'] and use.payload.get('name') in SLASH+['决斗'] and e.payload.get('final_amount',0)>0)

def phase_grant(w,c,kind):
 p=c['event'].target if kind=='draw' else c['event'].source
 if kind=='draw' and c['event'].payload.get('reason')!='phase_draw':return False
 return bool(state(w,c).get(kind,{}).get(p,0))
EXPRESSIONS={'MEMORY_SELF_DAMAGE_WITH_SOURCE':self_damage,'MEMORY_EXTRA_ACTIVE':extra_active,
 'MEMORY_APPLIES_EXTRA':extra_applies,'MEMORY_OWN_USE_DAMAGE':own_damage,
 'MEMORY_NEXT_DRAW':lambda w,c,a:phase_grant(w,c,'draw'),'MEMORY_NEXT_PLAY':lambda w,c,a:phase_grant(w,c,'play')}


def history(rt,w,c,s,f):
 e=w._new('DAMAGE',source=c['event'].source,target=c['args']['target'],payload={'amount':0,'final_amount':f['amount'],'history_only':True,'counts_as_damage_history':True},skill=s)
 # A history fact has no damage timing, no HP mutation and no damage triggers.
 w._end(e)

def capped(rt,w,c,s,f):
 p=root(rt,c,s)['memory_reveal'];old=w.players[c['owner']].character.marks.get(p['resource'],0)
 if old<p['maximum']:resource_add(w,c['owner'],p['resource'],1,s)

def reveal(rt,w,c,s,f):
 p=root(rt,c,s)['memory_reveal'];n=w.players[c['owner']].character.marks.get(p['resource'],0)
 if n:resource_add(w,c['owner'],p['resource'],-n,s)
 cards=w.take_top_cards(n,reason='skill_reveal');c['args']['revealed']=cards
 if cards:
  e=w._new('CARD_REVEAL',source=c['owner'],payload={'cards':cards,'visible_to':list(w.players)},skill=s);w._stage(e,'CARD_REVEALED');w._end(e)

def reveal_mode(rt,w,c,s,f):
 if not c['args'].get('revealed'):c['args']['reveal_mode']=None;return
 mode=choose(w,c,s,'memory_reveal_mode',options=root(rt,c,s)['memory_reveal']['modes'])
 if mode not in root(rt,c,s)['memory_reveal']['modes']:raise RuleError('Invalid revealed card mode')
 c['args']['reveal_mode']=mode
 if mode=='GAIN_RED':
  cards=[u for u in c['args']['revealed'] if w.locate(u)[0]=='PROCESSING' and w.effective(u,'color',c['owner'])=='red']
  if cards:w.move_cards(cards,'HAND',c['owner'],reason='skill_gain',actor=c['owner'],source_skill=s)

def black_options(w,c,s):
 from .agent_api import target_sets,fork
 from .standard_runtime import SkillChoiceRequired
 result=[];owner=c['owner']
 for u in c['args'].get('revealed',[]):
  if w.locate(u)[0]!='PROCESSING' or w.effective(u,'color',owner)!='black':continue
  n=w.effective(u,'name',owner)
  for targets in target_sets(w,owner,n,[u]):
   probe=fork(w);probe._active_skill_use_permission={'owner':owner,'skill_id':s,'uid':u,'authorized_stage':'SKILL_REQUEST','allowed_material_zones':['PROCESSING']}
   try:probe.use_card(owner,u,targets)
   except SkillChoiceRequired:pass
   except RuleError:continue
   result.append({'card':u,'name':n,'targets':targets})
 return result

def black_use(rt,w,c,s,f):
 if c['args'].get('reveal_mode')!='USE_BLACK' or c['args'].get('black_stopped') or not w.players[c['owner']].alive:return
 choices=black_options(w,c,s)
 if not choices:return
 a=choose(w,c,s,'memory_black_use',options=choices)
 if a is False:c['args']['black_stopped']=True;return
 if a not in choices:raise RuleError('Choose a still-processing black revealed card and legal targets')
 use(rt,w,c,s,c['owner'],a,allowed_material_zones=['PROCESSING'])

def cleanup(rt,w,c,s,f):
 cards=[u for u in c['args'].get('revealed',[]) if w.locate(u)[0]=='PROCESSING']
 if cards:w.move_cards(cards,'DISCARD_PILE',reason='reveal_cleanup',actor=c['owner'],source_skill=s)

def choose_modes(rt,w,c,s,f):
 modes=c['args'].get('modes')
 if modes is None:modes=choose(w,c,s,'memory_modes',options=root(rt,c,s)['memory_modes']['modes'])
 if not isinstance(modes,list) or len(modes)!=len(set(modes)) or not set(modes)<=set(root(rt,c,s)['memory_modes']['modes']):raise RuleError('Select up to the two distinct modes')
 c['args']['modes']=modes

def gain_slash(rt,w,c,s,f):
 if 'GAIN_WINE' not in c['args']['modes']:return
 u=next((u for u in w.zones[('DRAW_PILE',None,None)] if w.effective(u,'name',c['owner']) in SLASH),None)
 if u:w.move_cards([u],'HAND',c['owner'],reason='skill_gain',actor=c['owner'],source_skill=s)

def wine(rt,w,c,s,player):
 if 'GAIN_WINE' not in c['args']['modes'] or not w.players[player].alive:return
 choices=options(w,player,s,name='酒')
 if choices:use(rt,w,c,s,player,choices[0])

def set_extra(rt,w,c,s,f):
 if 'EXTRA_TARGET' in c['args']['modes']:state(w,{**c,'skill_id':s}).update(extra_target=c['args']['target'],extra_turn=w.turn_state['number'])

def add_extra(rt,w,c,s,f):
 e=c['event'];target=state(w,c)['extra_target']
 if target not in e.payload['targets'] and target!=c['owner']:
  e.payload['targets'].append(target)
  if e.payload['name']=='决斗':e.payload['card_view']['extra_target_count']=1

def target_slash(rt,w,c,s,f):
 if set(c['args']['modes'])!=set(root(rt,c,s)['memory_modes']['modes']):return
 t=c['args']['target'];choices=options(w,t,s,physical=[u for u in w.cards_in(t,'手牌') if w.effective(u,'name',t) in SLASH],ignore_distance=True)
 if not choices:return
 a=choose(w,c,s,'memory_optional_slash',choice_owner=t,options=choices)
 if a is False:return
 if a not in choices:raise RuleError('Target optional Slash requires actual legal card')
 use(rt,w,c,s,t,a,ignore_distance=True)

def grant(rt,w,c,s,f):
 target=c['args']['target'];key=(c['owner'],s,'target_round',round_info(w)[0],target)
 if w.usage_counter.get(key):raise RuleError('Support is once per target per round')
 w.usage_counter[key]=1;state=st(w,c['owner'],s);p=root(rt,c,s)['memory_next_phase']
 for kind,count in [('draw',p['draw']),('play',p['slash'])]:state.setdefault(kind,{})[target]=state.get(kind,{}).get(target,0)+count

def consume_draw(rt,w,c,s,f):c['event'].payload['count']+=state(w,c)['draw'].pop(c['event'].target)
def consume_play(rt,w,c,s,f):
 target=c['event'].source;n=state(w,c)['play'].pop(target)
 w.add_modifier(property='slash_limit',operation='ADD',value=n,player=target,expires='PHASE_END',source_skill=s)

def inherit(rt,w,c,s,f):
 template=next(tid for tid,t in w.templates.items() if any(v['skill_id']==s for v in t['skills']))
 w.acquire_skill(c['args']['target'],template,s)
EFFECTS={'MEMORY_RECORD_HISTORY_DAMAGE':history,'MEMORY_ADD_CAPPED_RESOURCE':capped,'MEMORY_REVEAL_MARKS':reveal,'MEMORY_CHOOSE_REVEAL_MODE':reveal_mode,'MEMORY_NEXT_BLACK_USE':black_use,'MEMORY_REVEAL_CLEANUP':cleanup,
 'MEMORY_CHOOSE_MODES':choose_modes,'MEMORY_GAIN_SLASH':gain_slash,'MEMORY_OWNER_WINE':lambda rt,w,c,s,f:wine(rt,w,c,s,c['owner']),
 'MEMORY_TARGET_WINE':lambda rt,w,c,s,f:wine(rt,w,c,s,c['args']['target']),'MEMORY_SET_EXTRA':set_extra,'MEMORY_ADD_REQUIRED_TARGET':add_extra,'MEMORY_BOTH_TARGET_SLASH':target_slash,
 'MEMORY_GRANT_NEXT_PHASE':grant,'MEMORY_CONSUME_NEXT_DRAW':consume_draw,'MEMORY_CONSUME_NEXT_PLAY':consume_play,'MEMORY_PASS_SKILL':inherit}


def choice_values(error,ref):
 q=error.request;k=q['type']
 if k=='memory_reveal_mode':return q['options']
 if k in ('memory_black_use','memory_optional_slash'):return [False]+[{**v,'card':ref(v['card'])} for v in q['options']]
 if k=='memory_modes':return [[],q['options'][:1],q['options'][1:],q['options']]
 return None

def requirements(p):
 if p.get('memory_reveal'):return [{'role':'SKILL_PAYOFF_RESOURCE','selector':{'colors':['red','black'],'zones':['DRAW_PILE']},'ir_path':['memory_reveal'],'mandatory':False,'conditions':['EXACT_ONE_ACTUAL_DAMAGE_FOR_MARK','SIX_MARK_CAP','REVEAL_BEFORE_COLOR_MODE','BLACK_CARDS_KEEP_PHYSICAL_IDENTITY_AND_NORMAL_CARD_VALIDATION']}]
 if p.get('memory_modes') or p.get('memory_next_phase'):return [{'role':'SKILL_PAYOFF_RESOURCE','selector':{'names':SLASH+['酒','决斗']},'ir_path':[],'mandatory':False,'conditions':['BOTH_MODES_GIVE_TARGET_OPTIONAL_SLASH','FIXED_EXTRA_TARGET_NORMAL_VALIDATION','PER_TARGET_ROUND_SUPPORT','NEXT_DRAW_AND_NEXT_PLAY_CONSUMED_SEPARATELY','INHERITED_SKILL_REMAINS_EXECUTABLE']}]
 return []
