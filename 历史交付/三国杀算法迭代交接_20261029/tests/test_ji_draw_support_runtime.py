import pytest
from world_model import GameWorld,RuleError
from world_model.ji_draw_support import PROGRAMS,first_gain,skill_state

HE='极/权/极何太后';ZG='极/智/极诸葛亮';LS='极/智/极鲁肃';LB='极/武/极吕布'
F='ji.何太后.skill_1';Q='ji.何太后.skill_2';S='ji.诸葛亮.skill_1';Y='ji.诸葛亮.skill_2'
L='ji.鲁肃.skill_1';H='ji.鲁肃.skill_2'

def no(w):return {p+':'+s:[False]*30 for p,s in w.standard_runtime.installed}
def game(ids=None,phase='PLAY'):
 w=GameWorld(ids or [HE,ZG,LB,'极/武/极马超'],seed=38)
 w.command('start_match',skill_choices=no(w));w.command('start_turn',player='P1')
 if phase:w.command('start_phase',phase=phase,skill_choices=no(w))
 return w
def give(w,name,p='P1'):
 u=next(u for u,c in w.cards.items() if c.printed_name==name and w.locate(u)[0] in ('DRAW_PILE','DISCARD_PILE'))
 w.command('move_cards',uids=[u],zone='HAND',owner=p,skill_choices=no(w));return u
def active(w,p,sid,target=None,mode=None):
 return next(a for a in w.legal_actions(p) if a['parameters'].get('skill')==sid and
  (target is None or a['parameters'].get('target')==target) and (mode is None or a['parameters'].get('reward')=={'mode':mode}))
def settle(w,limit=100):
 for _ in range(limit):
  if not(w._agent_pending or w.pending_uses or w.pending_skills or w.resolution_stack or getattr(w,'pending_draws',{})):return
  for p in w.players:
   acts=w.legal_actions(p)
   if acts:
    a=next((a for a in acts if a['type']=='PASS'),acts[0]);w.step(a);break
  else:raise AssertionError('pending without legal action')
 raise AssertionError('unsettled')
def pass_until(w,kind,limit=50):
 for _ in range(limit):
  if w._agent_pending and w._agent_pending['kind']==kind:return
  for p in w.players:
   acts=w.legal_actions(p)
   if acts:
    a=next((a for a in acts if a['type']=='PASS'),acts[0]);w.step(a);break
  else:raise AssertionError('no requested choice')
 raise AssertionError('requested choice not reached')

def test_fuyin_persistent_mark_skips_only_first_draw_and_adds_two_actual_new_cards():
 w=GameWorld([HE,ZG,LB,'极/武/极马超'],seed=38);choices=no(w);choices['P1:'+F]=[{'activate':True,'target':'P2'}]
 w.command('start_match',skill_choices=choices)
 assert w.observe('P3')['players']['P2']['marks']['覆胤']==1
 w.command('start_turn',player='P2');before=len(w.cards_in('P2','手牌'));w.command('start_phase',phase='DRAW')
 assert len(w.cards_in('P2','手牌'))==before
 assert any(e.event_type=='PHASE_START' and e.cancelled and e.source=='P2' for e in w.events)
 w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P1')
 old=set(w.cards_in('P1','手牌'));w.step(next(a for a in w.legal_actions('P1') if a['operation']=='start_phase' and a['parameters'].get('phase')=='PREPARE'))
 # Advance to DRAW through the normal operation surface.
 while not w._agent_pending:
  acts=w.legal_actions('P1');w.step(acts[0])
 assert w._agent_pending['kind']=='support_new_cards'
 opts=w.legal_actions('P1');selected=opts[0]['parameters']['answer']
 assert len(selected)==2 and not set(selected)&old
 w.step(opts[0]);settle(w)
 assert all(w.locate(u)[:2]==('HAND','P2') for u in selected)
 assert len(w.cards_in('P1','手牌'))==len(old)+1 # first normal draw 1 +2 bonus -2 gift
 assert w.digest()==w.replay().digest()

def test_qiangji_suit_ties_are_correct_and_only_two_acceptances_per_turn():
 w=game();pid='P2';hand=w.cards_in(pid,'手牌')
 w.command('move_cards',uids=hand,zone='DRAW_PILE',skill_choices=no(w))
 spade=next(u for u,c in w.cards.items() if c.printed_suit=='spade' and w.locate(u)[0]=='DRAW_PILE')
 w.command('move_cards',uids=[spade],zone='HAND',owner=pid,skill_choices=no(w))
 for i in range(3):
  u=next(u for u,c in w.cards.items() if c.printed_suit=='heart' and w.locate(u)[0]=='DRAW_PILE')
  choices=no(w);choices['P1:'+Q]=[True,'heart']
  w.command('move_cards',uids=[u],zone='HAND',owner=pid,skill_choices=choices)
 assert w.players[pid].hp==w.players[pid].max_hp-2
 assert w.usage_counter[('P1',Q,'trigger','turn',w.turn_state['number'])]==2

def test_fuyin_marked_skip_persists_after_source_death():
 w=GameWorld([HE,ZG,LB,'极/武/极马超'],seed=38);choices=no(w);choices['P1:'+F]=[{'activate':True,'target':'P2'}]
 w.command('start_match',skill_choices=choices)
 w.command('lose_hp',target='P1',amount=w.players['P1'].hp,skill_choices=no(w));settle(w)
 assert not w.players['P1'].alive
 w.command('start_turn',player='P2');old=len(w.cards_in('P2','手牌'));w.command('start_phase',phase='DRAW',skill_choices=no(w))
 assert len(w.cards_in('P2','手牌'))==old and w.players['P2'].character.marks['覆胤']==1

def test_sangu_triggers_every_third_target_and_reorder_is_private():
 w=game([ZG,HE,LB,'极/武/极马超']);w.players['P1'].hp=20
 # Other players' real Duel target events increment the same persistent count.
 w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P2');w.command('start_phase',phase='PLAY')
 for i in range(3):
  u=give(w,'决斗','P2');action=next(a for a in w.legal_actions('P2') if a['operation']=='use_card' and a['parameters'].get('uid')==u and a['parameters'].get('targets')==['P1'])
  w.step(action)
  if i<2:settle(w)
 assert w._agent_pending['kind']=='support_reorder'
 own=w.observe('P1');enemy=w.observe('P2')
 assert len(own['private_view'])==3 and 'private_view' not in enemy
 answer=w.legal_actions('P1')[1]['parameters']['answer'];w.step(w.legal_actions('P1')[1]);settle(w)
 assert w.players['P1'].character.marks['谋略值']==3
 assert w.zones[('DRAW_PILE',None,None)][-len(answer['bottom']):]==answer['bottom']

def test_yanshi_exact_drawn_use_pays_one_and_alternates_edge():
 w=game([ZG,HE,LB,'极/武/极马超']);wine=give(w,'酒')
 # Set a real known card on the deck's top with a normal card movement.
 w.command('move_cards',uids=[wine],zone='DRAW_PILE',top=True)
 bottom=w.zones[('DRAW_PILE',None,None)][-1]
 w.step(active(w,'P1',Y));assert w._agent_pending['kind']=='support_deck_edge'
 w.step(next(a for a in w.legal_actions('P1') if a['parameters']['answer']=='TOP'))
 assert w.locate(wine)[:2]==('HAND','P1')
 w.step(next(a for a in w.legal_actions('P1') if a['operation']=='use_card' and a['parameters'].get('uid')==wine))
 assert w._agent_pending['skill']==Y
 choice=next(a for a in w.legal_actions('P1') if isinstance(a['parameters']['answer'],dict))
 discarded=choice['parameters']['answer']['cards'][0];w.step(choice);settle(w)
 assert w.locate(discarded)[0]=='DISCARD_PILE' and w.locate(bottom)[:2]==('HAND','P1')
 assert skill_state(w,'P1',Y)['edge']=='BOTTOM'
 assert not any(a['parameters'].get('skill')==Y for a in w.legal_actions('P1'))

def test_lvyuan_first_gain_only_and_persistent_given_card_prevents_another_turn_gain():
 w=game([LS,HE,LB,ZG])
 w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P2');w.command('start_phase',phase='PLAY')
 before=set(w.cards_in('P3','手牌'));choices=no(w);choices['P1:'+L]=[True,'闪']
 w.command('draw',player='P3',count=1,skill_choices=choices)
 tagged=skill_state(w,'P1',L)['cards'];assert len(tagged)==1 and w.locate(tagged[0])[:2]==('HAND','P3')
 assert len(set(w.cards_in('P3','手牌'))-before)==2
 w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P4');w.command('start_phase',phase='PLAY')
 before=len(w.cards_in('P3','手牌'));w.command('draw',player='P3',count=1,skill_choices=no(w))
 assert len(w.cards_in('P3','手牌'))==before+1 and len(skill_state(w,'P1',L)['cards'])==1

def test_hezong_recasts_all_dodges_and_optional_draw_after_actual_loss():
 w=game([LS,HE,LB,ZG]);a=give(w,'闪','P3');b=give(w,'闪','P3')
 dodges=[u for u in w.cards_in('P3','手牌') if w.effective(u,'name','P3')=='闪'];old=len(w.cards_in('P3','手牌'))
 w.step(active(w,'P1',H,'P3','RECAST_DODGES'));pass_until(w,'support_optional_draw')
 w.step(next(x for x in w.legal_actions('P1') if x['parameters']['answer'] is True));settle(w)
 assert all(w.locate(u)[0]=='DISCARD_PILE' for u in dodges)
 assert len(w.cards_in('P3','手牌'))==old+1
 assert not any(x['parameters'].get('skill')==H and x['parameters'].get('reward')=={'mode':'RECAST_DODGES'} for x in w.legal_actions('P1'))

def test_hezong_uses_physical_slash_outside_actor_turn_bypasses_range_quota_not_transformation():
 w=game([LS,HE,LB,ZG]);u=give(w,'杀','P3');v=give(w,'火杀','P3')
 w.usage_counter[('P3','slash','phase',w.phase_state['number'])]=5
 w.step(active(w,'P1',H,'P3','SLASH'));assert w._agent_pending['owner']=='P3'
 options=w.legal_actions('P3');assert any(x['parameters']['answer']=={'card':u,'targets':['P1']} for x in options)
 assert any(isinstance(x['parameters']['answer'],dict) and x['parameters']['answer']['card']==v for x in options)
 w.step(next(x for x in options if x['parameters']['answer']=={'card':u,'targets':['P1']}));settle(w)
 use=next(e for e in reversed(w.events) if e.event_type=='CARD_USE' and e.card==u)
 assert use.card==u and use.payload['usage_rule']['count_increment']==0
 assert w.usage_counter[('P3','slash','phase',w.phase_state['number'])]==5

@pytest.mark.parametrize('rescued',[True,False])
def test_qiangji_dying_suspends_each_draw_card_and_draw_end_then_resumes_or_stops_on_death(rescued):
 w=game();w.command('move_cards',uids=w.cards_in('P2','手牌'),zone='DRAW_PILE',skill_choices=no(w))
 peach=give(w,'桃','P3');w.players['P2'].hp=1
 heart=next(u for u,c in w.cards.items() if c.printed_suit=='heart' and w.locate(u)[0]=='DRAW_PILE')
 w.command('move_cards',uids=[heart],zone='DRAW_PILE',top=True)
 choices=no(w);choices['P1:'+Q]=[True,'heart']
 drawn=w.command('draw',player='P2',count=3,skill_choices=choices)
 draw=next(e for e in reversed(w.events) if e.event_type=='DRAW' and e.target=='P2')
 assert w.resolution_stack and w.players['P2'].hp==0
 assert w.cards_in('P2','手牌')==[heart] and drawn==[heart]
 assert 'DRAW_END' not in draw.payload['timings'] and w.pending_draws
 if rescued:w.command('rescue',actor='P3',target='P2',uid=peach,skill_choices=no(w))
 settle(w)
 draw=next(e for e in w.events if e.event_id==draw.event_id)
 assert not w.pending_draws and draw.payload['timings'].count('DRAW_END')==1
 if rescued:
  assert w.players['P2'].alive and len(draw.payload['drawn'])==3 and len(w.cards_in('P2','手牌'))==3
 else:
  assert not w.players['P2'].alive and draw.payload['drawn']==[heart] and not w.cards_in('P2','手牌')

def test_initial_multi_owner_gain_hooks_inherit_match_trigger_order():
 w=GameWorld([HE,LS,ZG,LB],seed=38)
 w.command('start_match',skill_choices=no(w))
 assert w.match_state['started'] and not w.resolution_stack
 assert [len(w.cards_in(p,'手牌')) for p in w.players]==[4,4,4,5]
 assert w.digest()==w.replay().digest()
