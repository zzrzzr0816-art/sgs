"""Conditional priors for source-bound gain, command and deck-order primitives.
Inputs are player observations only; hidden hands and future deck are unavailable.
"""
from collections import Counter
from world_model.action_context import skill_model


def card_value(ctx,u):
 c=ctx.cards.get(u,{}).get('card',{});name=c.get('name')
 return 1+(1.5 if name=='桃' and ctx.own['hp']<ctx.own['max_hp'] else .8 if name in ('闪','桃') else .2 if name in ('杀','火杀','雷杀') else 0)


def interaction(ctx,row,action,window,event):
 k=window.get('kind');answer=action['parameters'].get('answer');target=event.get('target')
 owner=window.get('skill_owner',ctx.actor);points=None;unknown=[]
 if k=='activate_or_pass' and answer is False:return False
 if k=='martial_revealed_choice':
  points=card_value(ctx,answer['card'])-.3*ctx.relation(answer['target'])
 elif k=='martial_mode':
  info=ctx.obs.get('choice_context',{})
  if answer in ('SELECTED','REST'):
   cards=info.get('revealed_cards',[]);selected=info.get('selected_card');color=info.get('selected_color')
   received=[u for u in cards if (u==selected)==(answer=='SELECTED')]
   points=ctx.relation(owner)*sum(card_value(ctx,u) for u in received)
   if answer=='SELECTED':points-=sum(c.get('effective',c).get('color')==color for c in ctx.own.get('hand',[]))*.7
   else:points-=sum(ctx.cards.get(u,{}).get('card',{}).get('name') in ('杀','火杀','雷杀','决斗','火攻') for u in received)*(.5 if ctx.relation(owner)>0 else 2)
   unknown=['ACTUAL_GRANTED_UID_TARGET_OVERRIDES_AND_COLOR_RESTRICTION']
  elif answer in ('DAMAGE','DRAW_NULLIFY') and ctx.actor!=owner:
   if answer=='DAMAGE':
    points=ctx.damage(ctx.actor,owner)[0]
    opponent=ctx.obs['players'][owner];quota=opponent['rules']['slash_limit'];used=next((v['value'] for v in ctx.obs['usage_counters'] if v['key']==[owner,'slash','phase',ctx.obs['phase']['number']]),0)
    can_more=quota is None or used<quota or any(m['rule']=='card_use_overrides' and m['affected_player']==owner and m['value'].get('target')==ctx.actor and m['value'].get('quota_unlimited') for m in ctx.obs.get('conditional_card_rules',[]))
    risk=2.5 if opponent['hand_count'] and can_more and ctx.relation(owner)<0 else 0
    points-=risk;unknown=['COUNTER_DAMAGE_ALSO_REFILLS_HOSTILE_FENWU_QUOTA']
   else:points=ctx.relation(owner)*.9+1.5
  else:points=1.5 if answer=='DAMAGE' else .8
 elif k=='memory_reveal_mode':
  reveal=next((v for v in reversed(ctx.obs['public_history']) if v['event_type']=='CARD_REVEAL' and v.get('skill')==window.get('skill')),{}).get('data',{}).get('cards',[])
  if answer=='GAIN_RED':points=sum(card_value(ctx,c['uid']) for c in reveal if c.get('color')=='red')
  else:points=sum(card_value(ctx,c['uid'])*.8 for c in reveal if c.get('color')=='black' and c.get('name')!='闪')
 elif k=='memory_modes':
  target=event.get('target');points=(1.2+ctx.relation(target)*.5 if 'GAIN_WINE' in answer and target in ctx.obs['players'] else 0)
  if 'EXTRA_TARGET' in answer and target in ctx.obs['players']:points-=ctx.relation(target)*.6
  if len(answer)==2 and target in ctx.obs['players']:
   v=ctx.obs['players'][target];visible=v.get('hand')
   probability=float(any(c.get('effective',c)['name'] in ('杀','火杀','雷杀') for c in visible)) if visible is not None else 1-.7**v['hand_count']
   possible=[ctx.damage(target,p,'NORMAL',1+v.get('wine_bonus',0),True)[0] for p,q in ctx.obs['players'].items() if q['alive'] and p!=target]
   points+=probability*(min(possible,default=0) if ctx.relation(target)<0 else max(possible,default=0))
   unknown=['TARGET_CAN_CHOOSE_RETALIATORY_SLASH_AFTER_BOTH_MODES']
 elif k=='zhao_reveal_count':points=answer*.35;unknown=['UNSEEN_TOP_SUITS_MAY_FAIL_FULL_SET']
 elif k=='zhao_reveal_recipient':points=ctx.relation(answer)
 elif k=='zhao_hand_order':points=sum(card_value(ctx,u)/(i+1) for i,u in enumerate(answer))
 elif k=='zhao_source_card':
  if isinstance(answer,dict):points=1;unknown=['OPPONENT_HIDDEN_CARD_IDENTITY_UNKNOWN']
  else:points=ctx.removal(ctx.cards[answer],True)[0] if answer in ctx.cards else 1
 elif k=='contest_commit':
  material=ctx.cards.get(answer,{}).get('card',{});points=(material.get('rank') or 0)/6-card_value(ctx,answer)*.3
  unknown=['OTHER_SUBMISSIONS_REMAIN_PRIVATE_UNTIL_ALL_COMMIT']
 elif k=='talent_extra_target':points=0 if answer is None else ctx.damage(owner,answer,'NORMAL',1,True)[0]
 elif k in ('talent_use_card','memory_black_use','memory_optional_slash'):
  if answer is False:
   row.update(status='ASSESSED',terms=[{'kind':'DECLINE_OPTIONAL_USE','points':0}],unknowns=[]);return True
  n=answer['name'];ts=answer['targets'];cost=card_value(ctx,answer['card']) if answer.get('card') else 0
  if n in ('杀','火杀','雷杀','决斗','南蛮入侵','万箭齐发','火攻'):
   points=sum(ctx.damage(ctx.actor,t,{'火杀':'FIRE','火攻':'FIRE','雷杀':'THUNDER'}.get(n,'NORMAL'),1+ctx.own.get('wine_bonus',0),n in ('杀','火杀','雷杀'))[0] for t in ts)-cost
  elif n=='桃':points=ctx.hp_value(ctx.actor,1)-cost
  elif n=='无中生有':points=2*ctx.weights['draw']-cost
  elif n=='酒':points=.5-cost
  else:points=.2-cost*.2
  unknown=['ACTUAL_CARD_RESPONSE_AND_SKILL_EFFECTS_REPLAN']
 elif k=='growth_color':
  points=sum(card_value(ctx,u) for u,m in ctx.cards.items() if m['zone']=='public' and m['card'].get('color')==answer and any(u==v['uid'] for v in event.get('data',{}).get('cards',[])))
 elif k=='growth_penalty':
  points=-3 if answer=='TURN_OVER' else -1.5
 elif k=='growth_hp':
  points=answer*ctx.weights['draw']-ctx.hp_value(ctx.actor,answer)+(.8 if ctx.own['hp']>answer+1 else 0)
 elif k=='growth_mark_targets':
  points=sum(-ctx.relation(p)*.2 for p in answer)
 elif k=='support_new_cards':
  recipients=[p for p,v in ctx.obs['players'].items() if v['alive'] and v.get('marks',{}).get('覆胤')]
  relation=ctx.relation(recipients[0]) if recipients else 0
  points=sum((relation-1)*card_value(ctx,u) for u in answer)
 elif k=='support_deck_edge':points=0;unknown=['UNSEEN_DECK_EDGE']
 elif k=='support_find_name':
  name=answer;hand=[c.get('effective',c)['name'] for c in ctx.obs['players'].get(target,{}).get('hand',[])]
  points=ctx.relation(target)*(.8 if name in hand else 1.2) if target in ctx.obs['players'] else 0
  unknown=['MATCHING_CARD_MAY_NOT_EXIST_IN_HIDDEN_PILE']
 elif k=='support_optional_draw':points=ctx.relation(target)*ctx.weights['draw'] if answer and target in ctx.obs['players'] else 0
 elif k=='support_command_slash':
  if answer is False:points=0
  else:
   victim=answer['targets'][0];points=ctx.damage(ctx.actor,victim,'NORMAL',1+ctx.own.get('wine_bonus',0),True)[0]-card_value(ctx,answer['card'])
   unknown=['DODGE_AND_DAMAGE_TRIGGERS']
 elif k=='support_reorder':
  # Favor a known useful top card for the next friendly draw, reverse for enemy.
  alive=[p for p in ctx.obs['seat_order'] if ctx.obs['players'][p]['alive']]
  actor=ctx.obs.get('turn',{}).get('actor')
  next_player=alive[(alive.index(actor)+1)%len(alive)] if actor in alive else alive[0]
  relation=ctx.relation(next_player)
  points=sum(relation*card_value(ctx,u)/(i+1) for i,u in enumerate(answer['top']))
  points-=sum(relation*card_value(ctx,u)*.2/(i+1) for i,u in enumerate(answer['bottom']))
  unknown=['DRAW_ORDER_CAN_CHANGE_BEFORE_VIEWED_CARDS']
 elif k=='activate_or_pass':
  model=skill_model(ctx.obs,window['skill']);ir=model.get('executable_ir',{}) if model else {}
  from world_model.skill_branches import resolve
  hooks=[resolve(ir,b['ir_path']) for b in model.get('event_branches',[]) if b['timing']['event']==window['stage']] if model else []
  ops={f['op'] for h in hooks for f in h.get('effects',[])}
  if 'CONTEST_PREVENT_DAMAGE' in ops:points=ctx.relation(owner)*ctx.hp_value(owner,event.get('data',{}).get('amount',1))
  elif 'MEMORY_RECORD_HISTORY_DAMAGE' in ops:
   p=answer.get('target') if isinstance(answer,dict) else None
   if p:points=(ctx.relation(owner)+ctx.relation(p))*.9;unknown=['HISTORY_ONLY_DAMAGE_CAN_CHANGE_LATER_SKILL_CONDITIONS']
  elif 'MEMORY_CHOOSE_MODES' in ops:
   p=answer.get('target') if isinstance(answer,dict) else None
   if p:points=1+ctx.relation(p)*.1
  elif 'MEMORY_GRANT_NEXT_PHASE' in ops:
   p=answer.get('target') if isinstance(answer,dict) else None
   if p:points=ctx.relation(p)*2.5
  elif 'MEMORY_PASS_SKILL' in ops:
   p=answer.get('target') if isinstance(answer,dict) else None
   if p:points=ctx.relation(p)*3
  elif 'MARTIAL_JUDGE_NEW_SUIT' in ops:points=ctx.relation(owner)*ctx.hp_value(owner,1)*.7
  elif 'MARTIAL_USE_ASSAULT' in ops:
   points=sum(ctx.damage(owner,p)[0]*.5 for p,v in ctx.obs['players'].items() if v['alive'] and p!=owner)
  elif 'MARTIAL_REVEAL_LOST_HP' in ops:points=max(0,ctx.obs['players'][owner]['max_hp']-ctx.obs['players'][owner]['hp'])*.5
  elif 'ZHAO_RECORD_DYING_SOURCE' in ops:points=ctx.relation(owner)*(ctx.hp_value(owner,1)+3)
  elif 'ZHAO_CHOOSE_COUNT' in ops:points=ctx.relation(owner)*.6
  elif 'GROWTH_CHOOSE_HP' in ops:
   points=.2 if ctx.own['hp']>=3 else -.5;unknown=['HP_COST_THEN_DRAW_AND_TURN_RECOVERY_POTENTIAL']
  elif 'GROWTH_REVEAL_TOP' in ops or 'GROWTH_REVEAL_AND_GAIN_COLOR' in ops:
   kinds={c.get('effective',c)['category'] for c in ctx.own.get('hand',[])}
   points=(len(kinds)+1)*.45;unknown=['REVEALED_COLOR_UNKNOWN_BEFORE_ACTIVATION']
  elif 'GUARD_QUEUE_RETALIATION' in ops and source_exists(event,ctx):
   source=event['source'];points=ctx.damage(target,source)[0]*.5+ctx.damage(source,target)[0]*.3
   unknown=['ACTUAL_DUEL_RESPONSE_BUDGET_AND_COUNTER_SKILLS']
  elif 'GUARD_PROTECT' in ops:
   p=answer.get('target') if isinstance(answer,dict) else None
   if p:points=ctx.relation(p)*1.5 if ctx.obs['players'][p]['hp']<=ctx.obs['players'][owner]['hp'] else .1*ctx.relation(p)
   unknown=['GUARD_THEN_SOURCE_DUEL_MAY_HURT_OWNER']
  elif 'SUPPORT_SET_RECIPIENT' in ops:
   p=answer.get('target') if isinstance(answer,dict) else None
   if p:points=-ctx.relation(p)*.6;unknown=['SKIPPED_DRAW_WITH_TWO_NEW_DRAWN_CARDS_TRANSFER']
  elif 'SUPPORT_GUESS_MAX_SUIT' in ops and target in ctx.obs['players']:
   points=ctx.damage(owner,target)[0]*.25;unknown=['UNKNOWN_ENEMY_SUIT_DISTRIBUTION']
  elif 'SUPPORT_FIND_DEFENCE' in ops and target in ctx.obs['players']:points=ctx.relation(target)*.9
  elif 'SUPPORT_DRAW_EDGE' in ops:points=.9-len(row['facts']['selected_cards'])-ctx.reserve_cost(action)
 if points is None:return False
 row.update(status='ASSESSED',terms=[{'kind':'OBSERVED_SUPPORT_CHOICE','points':points}],unknowns=unknown)
 return True


def source_exists(event,ctx):return event.get('source') in ctx.obs['players'] and event.get('target') in ctx.obs['players']


def active(ctx,action,program):
 if program.get('martial_reveal'):
  missing=ctx.own['max_hp']-ctx.own['hp']+1
  return -ctx.hp_value(ctx.actor,1)+missing*.8,'HP_COST_THEN_ADVERSARIAL_REVEALED_CARD_GRANT'
 if program.get('hand_exchange'):
  t=action['parameters']['target'];return .8-ctx.relation(t)*.4,'SIMULTANEOUS_EXCHANGE_UNKNOWN_COLOR'
 if program.get('contest'):
  ts=action['parameters'].get('target') or [p for p,v in ctx.obs['players'].items() if v['alive'] and p!=ctx.actor]
  rank=max((c.get('effective',c).get('rank',0) or 0 for c in ctx.own.get('hand',[])),default=0)
  bonus=len(ts)+1 if program['contest'].get('owner_rank_bonus') else 0
  advantage=(rank+bonus-9)/4
  points=advantage*max(1,-sum(ctx.relation(t) for t in ts))-.5
  if program['contest'].get('owner_rank_bonus'):points+=.4*len(ts)
  return points,'PRIVATE_CONTEST_RANK_RISK_AND_PARTICIPANT_RELATIONS'
 if program.get('talent_command'):
  t=action['parameters']['target'];mode=action['parameters']['reward']['mode']
  return ctx.relation(t)*(.8 if mode=='COPY_NEXT' else .3),'TARGET_OWNS_REQUESTED_HAND_USE_OR_COPY_NEXT_RHYTHM'
 if program.get('talent_rhythm'):
  model=skill_model(ctx.obs,action['parameters']['skill']);state=ctx.own.get('skill_states',{}).get(model['skill_id'],{}).get('rhythm','平')
  target=action['parameters'].get('target')
  if target is None:return (.9 if state=='平' else min(1,ctx.own['max_hp']-ctx.own['hp'])*ctx.weights['hp']),'ACTUAL_RHYTHM_DRAW_OR_RECOVER'
  if state=='仄':return ctx.relation(target)*.9-ctx.relation(target)*1.2,'DRAW_THEN_NEXT_USE_NULLIFICATION'
  v=ctx.obs['players'][target];return -ctx.relation(target)*.8+ctx.relation(target)*1.3,'DISCARD_THEN_TARGET_CHOSEN_VIRTUAL_SLASH'
 if program.get('talent_wine'):
  t=action['parameters']['target'];cost=len(action['parameters'].get('cards',[]))+ctx.reserve_cost(action)
  return .9+.5*ctx.relation(t)-cost,'WINE_GIFT_WITH_ESCALATING_REAL_COST_AND_RHYTHM_FLIP'
 if program.get('guard_grant'):
  p=action['parameters']['target'];cards=action['parameters'].get('cards',[]);mode=action['parameters']['reward']['mode'];v=ctx.obs['players'][p]
  cost=sum(ctx.removal(ctx.cards[u],False)[0] for u in cards) if cards else -ctx.hp_value(ctx.actor,1)
  x=max(1,ctx.own['max_hp']-ctx.own['hp']+(0 if cards else 1))
  slash_count=sum(c.get('effective',c)['name'] in ('杀','火杀','雷杀') for c in v.get('hand',[]))
  expected=min(x,(slash_count+1) if mode=='USE' else slash_count*.4)
  return cost+ctx.relation(p)*(.9+expected*1.8),'GRANT_COST_AND_DISTINCT_USE_PLAY_DRAW_BUDGET'
 if program.get('granted_use'):
  attacks=[ctx.damage(ctx.actor,p,'NORMAL',2,True)[0] for p,v in ctx.obs['players'].items() if v['alive'] and v['team']!=ctx.own['team']]
  has_slash=any(c.get('effective',c)['name'] in ('杀','火杀','雷杀') for c in ctx.own.get('hand',[]))
  return .9-1.5+(max(attacks,default=0)*.3 if has_slash else 0),'WINE_GAIN_WITH_REAL_TURN_END_PENALTY'
 if program.get('marked_duel'):
  p=action['parameters']['target'];own_slashes=sum(c.get('effective',c)['name'] in ('杀','火杀','雷杀') for c in ctx.own.get('hand',[]))
  enemy=ctx.obs['players'][p];visible=enemy.get('hand')
  other_slashes=sum(c.get('effective',c)['name'] in ('杀','火杀','雷杀') for c in visible) if visible is not None else enemy['hand_count']*.3
  advantage=own_slashes-other_slashes
  return (ctx.damage(ctx.actor,p)[0] if advantage>=0 else ctx.damage(p,ctx.actor)[0])*.5,'DUEL_OWN_VISIBLE_BUDGET_WITH_HIDDEN_RESPONSE_UNCERTAINTY'
 if any(e['op']=='SUPPORT_DRAW_EDGE' for e in program.get('effects',[])):return .9,'UNSEEN_EDGE_DRAW'
 if program.get('support_modes'):
  p=action['parameters']['target'];v=ctx.obs['players'][p];mode=action['parameters']['reward']['mode']
  names=[c.get('effective',c)['name'] for c in v.get('hand',[])]
  if mode=='RECAST_DODGES':return (ctx.relation(p)*.3*names.count('闪') if 'hand' in v else -.25),'TARGET_RECAST_DODGES_WITH_DEFENSE_COST'
  if not any(n in ('杀','火杀','雷杀') for n in names):return (0 if 'hand' in v else -.1),'TARGET_OWNS_SLASH_BRANCH'
  victims=[q for q,x in ctx.obs['players'].items() if x['alive'] and q!=p and x['team']!=v['team']]
  best=max((ctx.damage(p,q,'NORMAL',1+v.get('wine_bonus',0),True)[0] for q in victims),default=0)
  return max(0,best-1) if ctx.relation(p)>0 else min(0,best-1),'TARGET_OWNS_SLASH_BRANCH'
 return None
