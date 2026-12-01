"""Source-bound hand/deck support programs and generic executable primitives.

Private identities remain in per-skill state; public observations never expose
that state. Every choice is replayed by the agent transaction, not cached across
an incomplete command.
"""
import itertools
from collections import Counter
from .core import RuleError
from .advanced_mechanisms import choose, resource_add, mode_key

def ref(path):return {'ref':path}
def expr(op,*args):return {'op':op,'args':list(args)}

O=ref('owner');S=ref('event.source');T=ref('event.target')
PROGRAMS={
 'ji.he.fuyin':{'listeners':[
  {'stage':'MATCH_START','optional':True,'when':True,'choice_target':{'other':True},'effects':[{'op':'SUPPORT_SET_RECIPIENT','mark':'覆胤'}]},
  {'stage':'PHASE_START_DRAW','optional':False,'persistent_rule':True,'when':expr('SUPPORT_FIRST_MARKED_DRAW','覆胤'),'effects':[{'op':'SUPPORT_SKIP_CURRENT_DRAW'}]},
  {'stage':'DRAW_MODIFY','optional':False,'when':expr('SUPPORT_OWNER_PHASE_DRAW'),'effects':[{'op':'EVENT_ADD','field':'count','value':3}]},
  {'stage':'DRAW_END','optional':False,'when':expr('SUPPORT_OWNER_PHASE_DRAW'),'effects':[{'op':'SUPPORT_GIVE_NEW_DRAWN','mark':'覆胤','count_from':'RECIPIENT_BASE_DRAW'}]}]},
 'ji.he.qiangji':{'stage':'AFTER_CARD_MOVE','optional':True,'limit':2,'limit_scope':'TURN',
  'when':expr('SUPPORT_OUTSIDE_TURN_GAIN_OTHER'),'effects':[{'op':'SUPPORT_GUESS_MAX_SUIT','damage':1}]},
 'ji.zhugeliang.sangu':{'stage':'AFTER_BECOME_TARGET','optional':False,'when':expr('SUPPORT_TARGET_MULTIPLE',3),
  'effects':[{'op':'RESOURCE_ADD','player':O,'resource':'谋略值','value':3},{'op':'SUPPORT_REORDER_TOP','count':3}]},
 'ji.zhugeliang.yanshi':{'active':True,'limit':1,'limit_scope':'PHASE',
  'effects':[{'op':'SUPPORT_DRAW_EDGE','initial':True,'count':1}],
  'listeners':[{'stage':'CARD_USING','optional':True,'when':expr('SUPPORT_USED_EDGE_DRAWN'),
   'choice_cards':{'zones':['HAND','EQUIPMENT'],'min':1,'max':1},
   'effects':[{'op':'DISCARD_SELECTED'},{'op':'SUPPORT_DRAW_EDGE','initial':False,'count':1}]}]},
 'ji.lusu.lvyuan':{'stage':'AFTER_CARD_MOVE','optional':True,'limit':1,'limit_scope':'TURN',
  'when':expr('SUPPORT_FIRST_OUTSIDE_DRAW_GAIN'),'effects':[{'op':'SUPPORT_FIND_DEFENCE','names':['杀','闪']}]},
 'ji.lusu.hezong':{'active':True,'target':{'other':False},
  'support_modes':{'modes':['SLASH','RECAST_DODGES'],'scope':'PHASE','limit':1,
   'slash_names':['杀','火杀','雷杀'],'recast_names':['闪'],'physical_only':True,
   'ignore_distance':True,'ignore_limit':True,'count_exempt':True},
  'effects':[{'op':'SUPPORT_COMMAND_CARD'},{'op':'SUPPORT_OPTIONAL_LOSS_DRAW','count':1}]},
}

def skill_state(w,owner,sid):return w.players[owner].character.skill_state.setdefault(sid,{})

def own_phase_draw(w,c,a):
 e=c['event'];return e.target==c['owner'] and e.payload.get('reason')=='phase_draw'

def first_marked(w,c,a):
 e=c['event'];p=e.source
 if not p or not w.players[p].character.marks.get(a[0]):return False
 return not any(x.event_type=='PHASE_START' and x.source==p and x.payload.get('phase')=='DRAW'
     and x.event_id!=e.event_id for x in turn_events(w))

def turn_events(w):
 start=max((i for i,e in enumerate(w.events) if e.event_type=='TURN_START'),default=-1)
 return w.events[start+1:]

def gained(e):return e.payload.get('to',('',None,None))[0]=='HAND' and bool(e.payload.get('cards')) and any(
 tuple(origin)!=tuple(e.payload['to']) for origin in e.payload.get('from',{}).values())

def outside_other(w,c,a):
 e=c['event'];return gained(e) and e.target!=c['owner'] and e.target!=w.turn_state.get('actor')

def third_target(w,c,a):
 e=c['event'];return e.target==c['owner'] and sum(x.event_type=='TARGET' and
 x.target==c['owner'] and 'AFTER_BECOME_TARGET' in x.payload.get('timings',[])
 for x in w.events)%a[0]==0

def used_edge(w,c,a):
 e=c['event'];state=skill_state(w,c['owner'],c['skill_id'])
 return e.source==c['owner'] and w.phase_state['phase']=='PLAY' and state.get('phase')==w.phase_state['number'] and \
 state.get('card') in e.payload.get('subcards',[]) and bool(w.cards_in_zones(c['owner'],['HAND','EQUIPMENT']))

def first_gain(w,c,a):
 e=c['event'];p=e.target
 if not gained(e) or not p or (w.turn_state.get('actor')==p and w.phase_state['phase']=='DRAW'):return False
 if any(x.event_id!=e.event_id and x.event_type=='CARD_MOVE' and x.target==p and 'AFTER_CARD_MOVE' in x.payload.get('timings',[]) and gained(x)
  and not gain_in_own_draw(w,x,p) for x in turn_events(w)):return False
 tagged=skill_state(w,c['owner'],c['skill_id']).get('cards',[])
 return not set(tagged)&set(w.cards_in(p,'手牌'))

def gain_in_own_draw(w,e,p):
 # A phase can contain several independently committed commands, so ancestry
 # alone is insufficient. Read the chronological lifecycle boundary instead.
 index=next((i for i,x in enumerate(w.events) if x.event_id==e.event_id),len(w.events))
 for node in reversed(w.events[:index+1]):
  if node.event_type in ('PHASE_END','TURN_START','TURN_END'):return False
  if node.event_type=='PHASE_START':return node.source==p and node.payload.get('phase')=='DRAW' and not node.cancelled
 return False

EXPRESSIONS={'SUPPORT_OWNER_PHASE_DRAW':own_phase_draw,'SUPPORT_FIRST_MARKED_DRAW':first_marked,
 'SUPPORT_OUTSIDE_TURN_GAIN_OTHER':outside_other,'SUPPORT_TARGET_MULTIPLE':third_target,
 'SUPPORT_USED_EDGE_DRAWN':used_edge,'SUPPORT_FIRST_OUTSIDE_DRAW_GAIN':first_gain}

def set_recipient(rt,w,c,sid,f):
 p=c['args']['target'];w.players[p].character.marks[f['mark']]=1
 c['event'].payload['marked_recipient']=p

def skip_draw(rt,w,c,sid,f):
 c['event'].cancelled=True
 w._stage(c['event'],'PHASE_SKIPPED')

def give_new(rt,w,c,sid,f):
 owner=c['owner'];recipients=[p for p,v in w.players.items() if v.alive and v.character.marks.get(f['mark'])]
 if not recipients:return
 cards=[u for u in c['event'].payload.get('drawn',[]) if w.locate(u)[:2]==('HAND',owner)]
 if f.get('count_from')=='RECIPIENT_BASE_DRAW':
  recipient=recipients[0]
  base=1 if (recipient==1 and int(w.turn_state.get('number') or 0)<=1) else 2
  count=base
 else:
  count=f.get('count',2)
 n=min(count,len(cards))
 if not n:return
 target=recipients[0]
 selected=choose(w,c,sid,'support_new_cards',candidates=cards,count=n,target=target)
 if not isinstance(selected,list) or len(selected)!=n or len(set(selected))!=n or not set(selected)<=set(cards):raise RuleError('Transfer must select the actual newly drawn cards')
 w.move_cards(selected,'HAND',target,reason='give',actor=owner,source_skill=sid)

def guess_suit(rt,w,c,sid,f):
 target=c['event'].target
 suit=choose(w,c,sid,'choose_suit',target=target)
 if suit not in ('spade','heart','club','diamond'):raise RuleError('Unknown suit guess')
 counts=Counter(w.effective(u,'suit',target) for u in w.cards_in(target,'手牌'))
 if counts and counts[suit]==max(counts.values()):w.damage(c['owner'],target,amount=f['damage'],skill=sid)

def reorder(rt,w,c,sid,f):
 cards=list(w.zones[('DRAW_PILE',None,None)][:f['count']])
 if not cards:return
 e=w._new('PRIVATE_VIEW',source=c['owner'],payload={'cards':cards,'visible_to':[c['owner']]},skill=sid)
 w._stage(e,'PRIVATE_VIEW');w._end(e)
 answer=choose(w,c,sid,'support_reorder',cards=cards)
 if not isinstance(answer,dict):raise RuleError('Top/bottom arrangement required')
 top=answer.get('top',[]);bottom=answer.get('bottom',[])
 if len(top+bottom)!=len(cards) or set(top+bottom)!=set(cards):raise RuleError('Arrangement must partition exactly viewed cards')
 pile=w.zones[('DRAW_PILE',None,None)];pile[:]=top+[u for u in pile if u not in cards]+bottom
 c['event'].payload['deck_reordered_count']=len(cards)

def draw_edge(rt,w,c,sid,f):
 state=skill_state(w,c['owner'],sid)
 edge=choose(w,c,sid,'support_deck_edge',options=['TOP','BOTTOM']) if f['initial'] else ('BOTTOM' if state['edge']=='TOP' else 'TOP')
 if edge not in ('TOP','BOTTOM'):raise RuleError('Unknown deck edge')
 drawn=w.draw(c['owner'],f['count'],edge=edge)
 state.update(card=drawn[0] if drawn else None,edge=edge,phase=w.phase_state['number'])

def find_defence(rt,w,c,sid,f):
 target=c['event'].target
 choices=f['names']
 name=choose(w,c,sid,'support_find_name',options=choices,target=target)
 if name not in choices:raise RuleError('Unavailable requested name')
 uid=next((u for u in w.zones[('DRAW_PILE',None,None)] if w.effective(u,'name',target)==name),None)
 if uid is None:return
 skill_state(w,c['owner'],sid).setdefault('cards',[]).append(uid)
 w.move_cards([uid],'HAND',target,reason='skill_gain',actor=c['owner'],source_skill=sid)

def active_options(w,owner,sid,program):
 spec=program.get('support_modes')
 if not spec:return None
 return [{'target':p,'reward':{'mode':m}} for p,v in w.players.items() if v.alive for m in spec['modes']
  if w.usage_counter.get(mode_key(w,owner,sid,m),0)<spec['limit']]

def command_card(rt,w,c,sid,f):
 owner=c['owner'];target=c['args']['target'];mode=(c['args'].get('reward') or {}).get('mode')
 program=rt.installed[(owner,sid)]['program'];spec=program['support_modes']
 if {'target':target,'reward':{'mode':mode}} not in active_options(w,owner,sid,program):raise RuleError('Invalid or exhausted command mode')
 w.usage_counter[mode_key(w,owner,sid,mode)]=1
 before=set(w.cards_in(target,'手牌'));c['args']['command_target']=target;c['args']['command_lost']=False
 if mode=='RECAST_DODGES':
  cards=[u for u in w.cards_in(target,'手牌') if w.effective(u,'name',target) in spec['recast_names']]
  if cards:
   w.move_cards(cards,'DISCARD_PILE',reason='recast',actor=target,source_skill=sid)
   w.draw(target,len(cards),reason='recast')
   c['args']['command_lost']=True
 else:
  options=[]
  from .agent_api import fork
  for u in w.cards_in(target,'手牌'):
   if w.effective(u,'name',target) not in spec['slash_names']:continue
   for p,v in w.players.items():
    if not v.alive or p==target:continue
    probe=fork(w);probe._active_skill_use_permission={'owner':target,'skill_id':sid,'uid':u,'authorized_stage':'SKILL_REQUEST','ignore_distance':True,'ignore_limit':True,'count_exempt':True}
    try:probe.use_card(target,u,[p]);options.append({'card':u,'targets':[p]})
    except RuleError as error:
     from .standard_runtime import SkillChoiceRequired
     if isinstance(error,SkillChoiceRequired):options.append({'card':u,'targets':[p]})
  answer=choose(w,c,sid,'support_command_slash',choice_owner=target,options=options,target=target)
  if answer is False:return
  if answer not in options:raise RuleError('Requires a physical untransformed Slash and a legal target')
  old=getattr(w,'_active_skill_use_permission',None)
  w._active_skill_use_permission={'owner':target,'skill_id':sid,'uid':answer['card'],'authorized_stage':'SKILL_REQUEST','ignore_distance':True,'ignore_limit':True,'count_exempt':True}
  try:w.use_card(target,answer['card'],answer['targets'])
  finally:w._active_skill_use_permission=old
  c['args']['command_lost']=bool(before-set(w.cards_in(target,'手牌')))

def optional_loss_draw(rt,w,c,sid,f):
 target=c['args'].get('command_target')
 if not c['args'].get('command_lost') or not w.players[target].alive:return
 answer=choose(w,c,sid,'support_optional_draw',target=target)
 if type(answer) is not bool:raise RuleError('Optional draw requires a boolean')
 if answer:w.draw(target,f['count'])

EFFECTS={'SUPPORT_SET_RECIPIENT':set_recipient,'SUPPORT_SKIP_CURRENT_DRAW':skip_draw,
 'SUPPORT_GIVE_NEW_DRAWN':give_new,'SUPPORT_GUESS_MAX_SUIT':guess_suit,'SUPPORT_REORDER_TOP':reorder,
 'SUPPORT_DRAW_EDGE':draw_edge,'SUPPORT_FIND_DEFENCE':find_defence,'SUPPORT_COMMAND_CARD':command_card,
 'SUPPORT_OPTIONAL_LOSS_DRAW':optional_loss_draw}

def choice_values(error,ref):
 r=error.request;k=r['type']
 if k=='support_new_cards':return [[ref(u) for u in cs] for cs in itertools.combinations(r['candidates'],r['count'])]
 if k in ('support_deck_edge','support_find_name'):return r['options']
 if k=='support_optional_draw':return [False,True]
 if k=='support_command_slash':return [False]+[{'card':ref(x['card']),'targets':x['targets']} for x in r['options']]
 if k=='support_reorder':return [{'top':list(p[:n]),'bottom':list(p[n:])} for p in itertools.permutations(r['cards']) for n in range(len(p)+1)]
 return None

def requirements(program):
 needs=[]
 def walk(node,path):
  if isinstance(node,dict):
   op=node.get('op')
   roles={
    'SUPPORT_COMMAND_CARD':('SKILL_PAYOFF_RESOURCE',{'names':['杀','火杀','雷杀','闪'],'zones':['HAND']},['PHYSICAL_UNTRANSFORMED_SLASH_OR_RECAST_ALL_DODGES','TARGET_OWNS_CHOICE','PER_MODE_PHASE_QUOTA']),
    'SUPPORT_GIVE_NEW_DRAWN':('TRANSFER_RESOURCE',{'zones':['HAND'],'count':node.get('count',2)},['ACTUAL_NEW_DRAW_UID_ONLY','MARKED_RECIPIENT_ALIVE','NEVER_GIVE_OLD_HAND']),
    'SUPPORT_DRAW_EDGE':('TRIGGER_CARD',{'zones':['DRAW_PILE']},['USE_EXACT_EDGE_DRAWN_UID_SAME_PHASE','DISCARD_ONE_TO_CONTINUE','ALTERNATE_DECK_EDGE']),
    'SUPPORT_REORDER_TOP':('DECK_ORDER_SUPPORT',{'zones':['DRAW_PILE'],'count':node.get('count',3)},['PRIVATE_VIEW_ONLY','PARTITION_AND_PERMUTE_ACTUAL_VIEWED_UIDS']),
    'SUPPORT_FIND_DEFENCE':('GAIN_CARD',{'zones':['DRAW_PILE'],'names':node.get('names',[])},['FIRST_OUTSIDE_OWN_DRAW_GAIN_THIS_TURN','NO_PREVIOUSLY_GRANTED_CARD_IN_RECIPIENT_HAND','PERSISTENT_UID_TAG']),
    'SUPPORT_GUESS_MAX_SUIT':('HAND_SUIT_INFORMATION',{'suits':['spade','heart','club','diamond']},['GUESS_WITHOUT_ENEMY_HAND_VISIBILITY','TIED_MAX_SUITS_ALL_CORRECT','TWICE_PER_TURN'])}
   if op in roles:
    role,selector,conditions=roles[op];needs.append({'role':role,'selector':selector,'ir_path':path,'conditions':conditions,'mandatory':False})
   for k,v in node.items():walk(v,path+[k])
  elif isinstance(node,list):
   for i,v in enumerate(node):walk(v,path+[i])
 walk(program,[]);return needs
