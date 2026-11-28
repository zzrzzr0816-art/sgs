"""Source-backed simultaneous multi-player contests and their skill effects."""
import itertools
from .core import RuleError
from .advanced_mechanisms import choose
from .active_mechanisms import category,round_info

def r(p):return {'ref':p}
def x(op,*a):return {'op':op,'args':list(a)}
O=r('owner');T=r('event.target')
PROGRAMS={
 'ji.caocao.zhujiu':{'active':True,'limit':1,'limit_scope':'PHASE','requires_hand':True,
  'target':{'other':True,'requires_hand':True},'hand_exchange':{'zones':['HAND'],'count':1,'simultaneous':True},
  'effects':[{'op':'CONTEST_CHOOSE_EXCHANGE'},{'op':'CONTEST_COMMIT_EXCHANGE'},
   {'op':'CONTEST_FINISH_EXCHANGE_MOVE','index':0},{'op':'CONTEST_FINISH_EXCHANGE_MOVE','index':1},
   {'op':'CONTEST_EXCHANGE_REWARD','recover':1,'damage':1}]},
 'ji.caocao.delu':{'active':True,'limit':1,'limit_scope':'PHASE','requires_hand':True,
  'target':{'other':True,'min':1,'max':4,'requires_hand':True},
  'contest':{'participants':'OWNER_AND_TARGETS','target_max':4,'target_hp_not_greater':True,'owner_rank_bonus':'PARTICIPANT_COUNT'},
  'effects':[{'op':'CONTEST_RESOLVE'},{'op':'CONTEST_RANDOM_LOOT','zones':['HAND','EQUIPMENT','JUDGE']}]},
 'ji.dongzhuo.weicheng':{'active':True,'limit':1,'limit_scope':'PHASE','requires_hand':True,
  'target':{'other':True,'min':1,'max':4,'requires_hand':True},
  'contest':{'participants':'OWNER_AND_TARGETS','target_max':'CEIL_ALIVE_HALF'},
  'effects':[{'op':'CONTEST_RESOLVE'},{'op':'CONTEST_WINNER_USE','name':'杀','targets':'ALL_NONWINNERS','ignore_limit':True,'count_exempt':True},
   {'op':'CONTEST_PUNISH_UNDODGED','amount':1}]},
 'ji.dongzhuo.bianguan':{'round_card_quota':{'property':'card_quota_exempt','expires':'ROUND_END'},
  'listeners':[
   {'stage':'PINDIAN_END','optional':False,'limit':1,'limit_scope':'ROUND',
    'when':x('CONTEST_OWNER_PARTICIPANT'),
    'effects':[{'op':'CONTEST_GAIN_RELEVANT','basic':True,'damage':True},{'op':'CONTEST_EXEMPT_GAINED','expires':'ROUND_END'}]},
   {'stage':'DEATH_EFFECT','optional':False,'persistent_rule':True,'continue_after_owner_death':True,
    'when':x('EQ',T,O),
    'effects':[{'op':'CONTEST_RESOLVE','participants':'ALL_LIVING','on_unavailable':'SKIP'},
     {'op':'CONTEST_DEATH_LOSERS_LOSE_HP','amount':1}]}]},
 'ji.yuanshao.mengshou':{'stage':'DAMAGE_RECEIVING','optional':True,'limit':1,'limit_scope':'ROUND',
  'when':x('CONTEST_DAMAGE_COMPARISON'),'effects':[{'op':'CONTEST_PREVENT_DAMAGE'}]},
 'ji.yuanshao.zunbei':{'active':True,'limit':1,'limit_scope':'PHASE',
  'contest':{'participants':'ALL_LIVING'},
  'effects':[{'op':'CONTEST_RESOLVE'},{'op':'CONTEST_WINNER_USE','name':'万箭齐发','targets':'ALL_ELIGIBLE'},
   {'op':'CONTEST_DRAW_DAMAGED_DISTINCT'}]},
}

def prog(w,c,sid=None):return w.standard_runtime.installed[(c['owner'],sid or c['skill_id'])]['program']
def contest_prohibited(w,p):
 return bool(p in w.players and w.standard_runtime.query(w,'contest_target_prohibited',p,False))
def applicable_participants(w,owner,spec,targets=None):
 return [p for p,v in w.players.items() if v.alive and not contest_prohibited(w,p)] if spec.get('participants')=='ALL_LIVING' else [owner]+list(targets or [])
def valid_participants(w,ps):return len(ps)>=2 and len(ps)==len(set(ps)) and all(p in w.players and w.players[p].alive and w.cards_in(p,'手牌') for p in ps)
def active_options(w,owner,sid,p):
 spec=p.get('contest')
 if not spec:return None
 if spec['participants']=='ALL_LIVING':return [{}] if valid_participants(w,applicable_participants(w,owner,spec)) else []
 others=[q for q,v in w.players.items() if q!=owner and v.alive and w.cards_in(q,'手牌') and not contest_prohibited(w,q) and
  (not spec.get('target_hp_not_greater') or v.hp<=w.players[owner].hp) and
  (not spec.get('target_hp_greater') or v.hp>w.players[owner].hp)]
 maximum=(sum(v.alive for v in w.players.values())+1)//2 if spec.get('target_max')=='CEIL_ALIVE_HALF' else spec['target_max']
 return [{'target':list(ts)} for n in range(1,min(maximum,len(others))+1) for ts in itertools.combinations(others,n)] if w.cards_in(owner,'手牌') else []
def owner_participant(w,c,a):return c['event'].payload.get('subtype')=='ZHULU' and c['owner'] in c['event'].payload.get('participants',[])
def comparison(w,c,a):
 e=c['event'];owner=c['owner'];source=e.source
 if e.target!=owner or source not in w.players or source==owner:return False
 _,start=round_info(w)
 def dealt(p):return sum(q.payload.get('final_amount',0) for q in w.events[start:] if q.event_type=='DAMAGE' and q.source==p and q.event_id!=e.event_id and not q.cancelled)
 return dealt(source)<=dealt(owner)
EXPRESSIONS={'CONTEST_OWNER_PARTICIPANT':owner_participant,'CONTEST_DAMAGE_COMPARISON':comparison}

def resolve(rt,w,c,sid,f):
 spec={**prog(w,c,sid).get('contest',{}),**f};ps=applicable_participants(w,c['owner'],spec,c['args'].get('target'))
 if not valid_participants(w,ps):
  if f.get('on_unavailable')=='SKIP':c['args']['contest']={'participants':ps,'winner':None,'non_winners':[],'not_started_reason':'PARTICIPANT_WITHOUT_HAND_OR_FEWER_THAN_TWO'};return
  raise RuleError('Contest requires 2..X living participants each holding a hand card')
 if spec.get('target_hp_not_greater') and any(w.players[p].hp>w.players[c['owner']].hp for p in ps if p!=c['owner']):raise RuleError('Contest target HP exceeds owner')
 if spec.get('target_hp_greater') and any(w.players[p].hp<=w.players[c['owner']].hp for p in ps if p!=c['owner']):raise RuleError('Contest target HP is not greater than owner')
 if spec.get('target_max'):
  maximum=(sum(v.alive for v in w.players.values())+1)//2 if spec['target_max']=='CEIL_ALIVE_HALF' else spec['target_max']
  if len(ps)-1>maximum:raise RuleError('Contest participant limit exceeded')
 selected={}
 for p in ps:
  pool=list(w.cards_in(p,'手牌'));u=choose(w,c,sid,'contest_commit',choice_owner=p,candidates=pool,participants=ps)
  if u not in pool:raise RuleError('Each participant must commit one own hand card')
  selected[p]=u
 # No card move or public reveal occurs until all choices are committed.
 ranks={p:w.effective(u,'rank',p,'pindian') for p,u in selected.items()}
 if not all(type(v) is int and 1<=v<=13 for v in ranks.values()):raise RuleError('Contest material needs rank 1..13')
 if spec.get('owner_rank_bonus')=='PARTICIPANT_COUNT':ranks[c['owner']]+=len(ps)
 event=w._new('PINDIAN',source=c['owner'],payload={'subtype':'ZHULU','participants':ps,'cards':list(selected.values()),
  'submitted_cards':list(selected.values()),'committed':selected,'ranks_by_player':ranks,'round_number':round_info(w)[0],
  'simultaneous':True,'choices_visibility':'PRIVATE_UNTIL_ALL_SUBMITTED'},skill=sid)
 w._stage(event,'PINDIAN_SELECTED')
 w.move_cards(list(selected.values()),'PROCESSING',reason='pindian_submit',actor=c['owner'],source_skill=sid)
 w._stage(event,'PINDIAN_REVEAL');w._stage(event,'PINDIAN_MODIFY')
 ranks=event.payload['ranks_by_player'];maximum=max(ranks.values());wins=[p for p,v in ranks.items() if v==maximum]
 winner=wins[0] if len(wins)==1 else None
 event.payload.update(winner=winner,non_winners=[p for p in ps if p!=winner],result='UNIQUE_MAX' if winner else 'TIED_MAX_NO_WINNER')
 c['args']['contest']={'event_id':event.event_id,'participants':ps,'winner':winner,'non_winners':event.payload['non_winners']}
 w._stage(event,'PINDIAN_RESULT')
 remaining=[u for u in selected.values() if w.locate(u)[0]=='PROCESSING']
 if remaining:w.move_cards(remaining,'DISCARD_PILE',reason='pindian_cleanup',actor=c['owner'],source_skill=sid)
 w._stage(event,'PINDIAN_END');w._end(event)

def loop(rt,w,c,sid,f,players,operation):
 """Persist a loop cursor before allowing a child dying/gain window to pause."""
 for i in range(f.get('offset',0),len(players)):
  before=w.pending_ids();operation(players[i])
  deps=w.pending_ids()-before
  if (w.resolution_stack or deps) and i+1<len(players):
   e=w._new('SKILL_CONTINUATION',c['owner'],skill=sid)
   w.pending_skills[e.event_id]={'owner':c['owner'],'sid':sid,'remaining':[{**f,'offset':i+1}],
    'args':c['args'],'context_event_id':c['event'].event_id,'dependencies':list(deps),
    'continue_after_owner_death':f.get('continue_after_owner_death',False)}
   e.status='SUSPENDED';w.event_stack.pop();return
def random_loot(rt,w,c,sid,f):
 result=c['args']['contest'];winner=result['winner']
 if not winner:return
 ps=[p for p in w.seat_order if p in result['non_winners']]
 def take(p):
  if not w.players[winner].alive:return
  pool=w.cards_in_zones(p,f['zones'])
  if pool:w.move_cards([w.rng.choice(pool)],'HAND',winner,reason='skill_gain',actor=c['owner'],source_skill=sid)
 loop(rt,w,c,sid,f,ps,take)
def winner_use(rt,w,c,sid,f):
 result=c['args']['contest'];winner=result['winner']
 if not winner or not w.players[winner].alive:return
 targets=[p for p in result['non_winners'] if w.players[p].alive] if f['targets']=='ALL_NONWINNERS' else []
 card=w.virtual_card(f['name'],[]);card.update(source_skill=sid,rank_verification='pending')
 permission={'owner':winner,'skill_id':sid,'name':f['name'],'authorized_stage':'SKILL_REQUEST',
  'ignore_limit':f.get('ignore_limit',False),'count_exempt':f.get('count_exempt',False),'declared_targets':targets}
 from .agent_api import fork
 from .standard_runtime import SkillChoiceRequired
 trial=fork(w);trial._active_skill_use_permission=permission
 try:trial.use_card(winner,card,targets)
 except SkillChoiceRequired:pass
 except RuleError as error:
  c['event'].payload['not_used_reason']=str(error);c['args']['not_used_reason']=str(error);return
 old=getattr(w,'_active_skill_use_permission',None);w._active_skill_use_permission=permission
 try:c['args']['child_use']=w.use_card(winner,card,targets)
 finally:w._active_skill_use_permission=old
def dodge_users(w,use):
 # The use event owns the initial response windows; chained windows retain it
 # through chain_parent, whereas unrelated response windows cannot count.
 owned={q.window_id for q in w.response_windows if q.source_event==use.event_id}
 changed=True
 while changed:
  before=len(owned);owned|={q.window_id for q in w.response_windows if q.chain_parent in owned};changed=len(owned)!=before
 return {e.source for e in w.events if e.event_type=='CARD_RESPONSE' and e.payload.get('window_id') in owned and e.payload.get('operation')=='use_card' and e.payload.get('card_view',{}).get('name')=='闪'}
def punish(rt,w,c,sid,f):
 uid=c['args'].get('child_use')
 if not uid:return
 use=next(e for e in w.events if e.event_id==uid);dodged=dodge_users(w,use)
 if not dodged:return
 ps=[p for p in w.seat_order if p in c['args']['contest']['non_winners'] and p not in dodged]
 loop(rt,w,c,sid,f,ps,lambda p:w.lose_hp(p,f['amount'],source=c['owner']) if w.players[p].alive else None)
def draw_distinct(rt,w,c,sid,f):
 uid=c['args'].get('child_use')
 if not uid or not w.players[c['owner']].alive:return
 ps={e.target for e in w.events if e.event_type=='DAMAGE' and e.payload.get('card_use')==uid and not e.cancelled and e.payload.get('final_amount',0)>0}
 if ps:w.draw(c['owner'],len(ps))
def relevant(rt,w,c,sid,f):
 from .card_models import rule_for
 def damaging(node):
  if isinstance(node,dict):return node.get('op')=='DAMAGE' or any(damaging(v) for v in node.values())
  return isinstance(node,list) and any(damaging(v) for v in node)
 cards=[u for u in c['event'].payload['submitted_cards'] if w.locate(u)[0] in ('PROCESSING','DISCARD_PILE') and
  ((f.get('basic') and category(w,u,c['owner'])=='基本牌') or (f.get('damage') and damaging(rule_for(w.cards[u].printed_name))))]
 c['args']['quota_cards']=cards
 if cards:w.move_cards(cards,'HAND',c['owner'],reason='skill_gain',actor=c['owner'],source_skill=sid)
def exempt(rt,w,c,sid,f):
 for u in c['args'].get('quota_cards',[]):w.add_modifier(property='card_quota_exempt',operation='SET',value=True,player=c['owner'],card=u,expires=f['expires'],source_skill=sid)
def death_loss(rt,w,c,sid,f):
 ps=c['args']['contest']['non_winners']
 loop(rt,w,c,sid,{**f,'continue_after_owner_death':True},ps,lambda p:w.lose_hp(p,f['amount'],source=c['owner']) if w.players[p].alive else None)
def choose_exchange(rt,w,c,sid,f):
 owner=c['owner'];target=c['args']['target'];selected=[]
 for p in (owner,target):
  pool=w.cards_in(p,'手牌');u=choose(w,c,sid,'contest_commit',choice_owner=p,candidates=pool,participants=[owner,target])
  if u not in pool:raise RuleError('Exchange selects each participant own hand card')
  selected.append(u)
 c['args'].update(exchange_cards=selected,same_color=w.effective(selected[0],'color',owner)==w.effective(selected[1],'color',target))
def commit_exchange(rt,w,c,sid,f):
 owner=c['owner'];target=c['args']['target'];cards=c['args']['exchange_cards'];events=[]
 for donor,receiver,u in ((owner,target,cards[0]),(target,owner,cards[1])):
  old=w.locate(u);e=w._new('CARD_MOVE',donor,receiver,{'cards':[u],'from':{u:old},'to':('HAND',receiver,None),'reason':'exchange','source_skill':sid,'simultaneous_group':c['event'].event_id},skill=sid)
  w._stage(e,'BEFORE_CARD_MOVE');events.append(e);e.status='SUSPENDED';w.event_stack.pop()
 c['args']['exchange_events']=[e.event_id for e in events]
 if any(e.cancelled for e in events):
  for e in events:e.cancelled=True
  c['args']['exchange_applied']=False;return
 # Both ownership changes commit before either AFTER_CARD_MOVE handler runs.
 for u in cards:w.zones[w.locate(u)].remove(u)
 w.zones[('HAND',target,None)].append(cards[0]);w.zones[('HAND',owner,None)].append(cards[1]);c['args']['exchange_applied']=True
def finish_exchange(rt,w,c,sid,f):
 e=next(e for e in w.events if e.event_id==c['args']['exchange_events'][f['index']]);w.event_stack.append(e)
 if not e.cancelled:w._stage(e,'CARD_MOVE_APPLY');w._stage(e,'AFTER_CARD_MOVE')
 w._end(e)
def exchange_reward(rt,w,c,sid,f):
 if not c['args']['exchange_applied']:return
 if c['args']['same_color']:w.recover(c['owner'],f['recover'],source=c['owner'])
 elif w.players[c['args']['target']].alive:w.damage(c['owner'],c['args']['target'],amount=f['damage'],skill=sid)
EFFECTS={'CONTEST_RESOLVE':resolve,'CONTEST_RANDOM_LOOT':random_loot,'CONTEST_WINNER_USE':winner_use,
 'CONTEST_PUNISH_UNDODGED':punish,'CONTEST_DRAW_DAMAGED_DISTINCT':draw_distinct,
 'CONTEST_GAIN_RELEVANT':relevant,'CONTEST_EXEMPT_GAINED':exempt,'CONTEST_DEATH_LOSERS_LOSE_HP':death_loss,
 'CONTEST_PREVENT_DAMAGE':lambda rt,w,c,sid,f:setattr(c['event'],'cancelled',True),
 'CONTEST_CHOOSE_EXCHANGE':choose_exchange,'CONTEST_COMMIT_EXCHANGE':commit_exchange,
 'CONTEST_FINISH_EXCHANGE_MOVE':finish_exchange,'CONTEST_EXCHANGE_REWARD':exchange_reward}
def choice_values(error,ref):
 return [ref(u) for u in error.request['candidates']] if error.request['type']=='contest_commit' else None
def requirements(p):
 out=[]
 if p.get('contest'):out.append({'role':'ACTIVE_SELECTION','selector':{'zones':['HAND'],'count':1,'owner':'EACH_PARTICIPANT'},'ir_path':['contest'],'mandatory':False,'conditions':['PRIVATE_COMMIT_BEFORE_SIMULTANEOUS_REVEAL','UNIQUE_HIGHEST_OR_NO_WINNER','TWO_OR_MORE_ALL_HAVE_HAND_CARDS']})
 if p.get('hand_exchange'):out.append({'role':'TRANSFER_RESOURCE','selector':{'zones':['HAND'],'count':1},'ir_path':['hand_exchange'],'mandatory':False,'conditions':['EACH_DONOR_SELECTS_OWN_CARD','SIMULTANEOUS_SWAP_BEFORE_GAIN_TRIGGERS','SAME_COLOR_RECOVER_OTHER_COLOR_DAMAGE']})
 if p.get('round_card_quota'):out.append({'role':'SKILL_PAYOFF_RESOURCE','selector':{'category':['基本牌'],'names':['杀','火杀','雷杀','决斗','火攻','南蛮入侵','万箭齐发','闪电']},'ir_path':['round_card_quota'],'mandatory':False,'conditions':['FIRST_CONTEST_PARTICIPATION_IN_ROUND','ACTUAL_OBTAINED_UID_ONLY','ROUND_END_EXPIRES']})
 return out
