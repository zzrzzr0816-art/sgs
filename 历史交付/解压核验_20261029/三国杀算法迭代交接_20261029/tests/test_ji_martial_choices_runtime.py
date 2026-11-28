import pytest
from world_model import GameWorld,RuleError
from world_model.active_mechanisms import round_budget

DW='极/武/极典韦';ZR='极/武/极祝融';CC='极/权/极曹操';SC='极/武/极孙策'
K='ji.典韦.skill_1';Q='ji.典韦.skill_2';X='ji.祝融.skill_1';Y='ji.祝融.skill_2'
def no(w):return {p+':'+s:[False]*40 for p,s in w.standard_runtime.installed}
def game(ids=None,phase='PLAY'):
 w=GameWorld(ids or [DW,CC,ZR,SC],seed=53);w.command('start_match',skill_choices=no(w));w.command('start_turn',player='P1')
 if phase:w.command('start_phase',phase=phase,skill_choices=no(w))
 for p in w.players:w.command('move_cards',uids=w.cards_in(p,'手牌'),zone='DRAW_PILE',skill_choices=no(w))
 return w
def give(w,name,p='P1',color=None,suit=None):
 u=next(u for u,c in w.cards.items() if w.locate(u)[0]=='DRAW_PILE' and c.printed_name==name and (color is None or w.effective(u,'color',p)==color) and (suit is None or c.printed_suit==suit))
 w.command('move_cards',uids=[u],zone='HAND',owner=p,skill_choices=no(w));return u
def top(w,suit=None,color=None,name=None):
 u=next(u for u,c in w.cards.items() if w.locate(u)[0]=='DRAW_PILE' and (name is None or c.printed_name==name) and (suit is None or c.printed_suit==suit) and (color is None or w.effective(u,'color','P1')==color))
 w.command('move_cards',uids=[u],zone='DRAW_PILE',top=True);return u
def settle(w,responses=None,stop=None,limit=160):
 for _ in range(limit):
  if stop and w._agent_pending and w._agent_pending['kind']==stop:return
  if not(w._agent_pending or w.pending_uses or w.pending_skills or w.pending_draws or w.resolution_stack):return
  for p in w.players:
   aa=w.legal_actions(p)
   if aa:
    selected=next((a for a in aa if responses and p in responses and a['type']=='RESPOND' and a['parameters'].get('uid')==responses[p]),None)
    w.step(selected or next((a for a in aa if a['type']=='PASS'),aa[0]));break
  else:raise AssertionError('pending with no legal action')
 raise AssertionError('unsettled')
def act(w,sid):return next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')==sid)
def choose(w,p,answer):w.step(next(a for a in w.legal_actions(p) if a['parameters'].get('answer')==answer))
def kangyong(w,card,target='P2',mode='SELECTED'):
 w.step(act(w,K));assert w._agent_pending['kind']=='martial_revealed_choice'
 choose(w,'P1',{'card':card,'target':target});assert w._agent_pending['owner']==target
 choose(w,target,mode);settle(w)

def test_kangyong_first_quota_only_then_actual_damage_not_hp_loss_earns_next():
 w=game();u=top(w,color='red');kangyong(w,u)
 p=w.standard_runtime.installed[('P1',K)]['program']
 assert round_budget(w,'P1',K,p)[1:]==(1,1) and not any(a['parameters'].get('skill')==K for a in w.legal_actions('P1'))
 w.command('lose_hp',target='P1',amount=1,skill_choices=no(w));assert round_budget(w,'P1',K,p)[1:]==(1,1)
 w.command('damage',source='P2',target='P1',amount=1,skill_choices=no(w))
 assert round_budget(w,'P1',K,p)[1:]==(1,2) and any(a['parameters'].get('skill')==K for a in w.legal_actions('P1'))

def test_kangyong_after_damage_branch_does_not_pay_additional_hp_loss():
 w=game();u=top(w,color='red');choices=no(w);choices['P1:'+K]=[True,{'card':u,'target':'P2'}];choices['P2:'+K]=['SELECTED']
 w.command('damage',source='P2',target='P1',amount=1,skill_choices=choices)
 p=w.standard_runtime.installed[('P1',K)]['program']
 assert w.players['P1'].hp==3 and w.locate(u)[:2]==('HAND','P1') and round_budget(w,'P1',K,p)[1:]==(1,2)

def test_kangyong_selected_color_blocks_real_use_response_and_play_response():
 w=game();u=top(w,color='red');kangyong(w,u)
 red_dodge=give(w,'闪','P2',color='red');slash=give(w,'杀');w.command('use_card',player='P1',uid=slash,targets=['P2'],skill_choices=no(w))
 assert not any(a['type']=='RESPOND' and a['parameters'].get('uid')==red_dodge for a in w.legal_actions('P2'))
 settle(w)
 red=give(w,'杀','P2',color='red');black=give(w,'杀','P2',color='black');duel=give(w,'决斗')
 w.command('use_card',player='P1',uid=duel,targets=['P2'],skill_choices=no(w))
 for _ in range(20):
  rr=next((r for r in w.response_windows if r.result is None and r.requested_response=='杀'),None)
  if rr:break
  for p in w.players:
   aa=w.legal_actions(p)
   if aa:w.step(next(a for a in aa if a['type']=='PASS'));break
 assert not any(a['parameters'].get('uid')==red for a in w.legal_actions('P2'))
 assert any(a['parameters'].get('uid')==black for a in w.legal_actions('P2'))
 with pytest.raises(RuleError):w.command('respond',window_id=rr.window_id,uid=red)
 w.command('respond',window_id=rr.window_id,uid=black,skill_choices=no(w));settle(w)

def test_kangyong_rest_exact_uid_and_target_grant_distance_and_quota_not_other_cards():
 w=game();w.command('lose_hp',target='P1',amount=1,skill_choices=no(w))
 rest=give(w,'杀');w.command('move_cards',uids=[rest],zone='DRAW_PILE',top=True);selected=top(w,name='闪')
 kangyong(w,selected,target='P3',mode='REST')
 assert w.locate(rest)[:2]==('HAND','P1') and w.locate(selected)[0]=='DISCARD_PILE'
 other=give(w,'杀');w.usage_counter[('P1','slash','phase',w.phase_state['number'])]=8
 actions=w.legal_actions('P1')
 assert any(a['parameters'].get('uid')==rest and a['parameters'].get('targets')==['P3'] for a in actions)
 assert not any(a['parameters'].get('uid')==rest and a['parameters'].get('targets')==['P2'] for a in actions)
 assert not any(a['parameters'].get('uid')==other for a in actions)
 w.command('use_card',player='P1',uid=rest,targets=['P3'],skill_choices=no(w));settle(w)
 assert w.usage_counter[('P1','slash','phase',w.phase_state['number'])]==9

@pytest.mark.parametrize('success',[True,False])
def test_qingqu_real_judgment_against_current_actor_used_suits_once_per_turn(success):
 w=game();wine=give(w,'酒');used_suit=w.cards[wine].printed_suit;w.command('use_card',player='P1',uid=wine,targets=['P1'])
 different=next(s for s in ('spade','heart','club','diamond') if s!=used_suit)
 top(w,suit=different if success else used_suit);choices=no(w);choices['P1:'+Q]=[True]
 w.command('lose_hp',target='P1',amount=w.players['P1'].hp,skill_choices=choices)
 assert w.players['P1'].hp==int(success)
 assert bool(w.resolution_stack)==(not success)
 assert w.usage_counter[('P1',Q,'trigger','turn',w.turn_state['number'])]==1
 if success:
  w.command('lose_hp',target='P1',amount=1,skill_choices=choices)
  assert w.players['P1'].hp==0 and w.resolution_stack

def prepare_assault(w,responses=None):
 w.step(next(a for a in w.legal_actions('P1') if a['operation']=='start_phase' and a['parameters'].get('phase')=='PREPARE'))
 choose(w,'P1',{'activate':True});settle(w,responses,stop='martial_mode')

def test_xiangwei_no_actual_damage_disallows_bonus_and_target_quota_still_counts():
 w=game([ZR,CC,DW,SC],phase=None);responses={p:give(w,'杀',p) for p in ('P2','P3','P4')}
 prepare_assault(w,responses)
 assert [a['parameters']['answer'] for a in w.legal_actions('P1')]==['QUOTA']
 choose(w,'P1','QUOTA');settle(w);w.command('end_phase');w.command('start_phase',phase='PLAY')
 a=give(w,'杀');b=give(w,'杀')
 for n,u in enumerate((a,b),start=1):
  w.command('use_card',player='P1',uid=u,targets=['P2'],skill_choices=no(w));settle(w)
  assert w.usage_counter[('P1','slash','phase',w.phase_state['number'])]==n

def test_xiangwei_actual_damage_allows_exact_next_damage_bonus_once():
 w=game([ZR,CC,DW,SC],phase=None);prepare_assault(w)
 assert 'DAMAGE' in [a['parameters']['answer'] for a in w.legal_actions('P1')]
 choose(w,'P1','DAMAGE');settle(w);hp=w.players['P2'].hp
 w.command('damage',source='P1',target='P2',amount=1,skill_choices=no(w));assert w.players['P2'].hp==hp-2
 w.command('damage',source='P1',target='P3',amount=1,skill_choices=no(w));damage=next(e for e in reversed(w.events) if e.event_type=='DAMAGE')
 assert damage.payload['final_amount']==1 and w.read_mark('P1',X,'next_damage_bonus')==0

@pytest.mark.parametrize('mode',['DAMAGE','DRAW_NULLIFY'])
def test_yanfeng_true_conversion_miss_target_choices_and_damage_earned_quota(mode):
 w=game([ZR,CC,DW,SC]);bow=give(w,'诸葛连弩');w.command('equip',player='P1',uid=bow)
 material=give(w,'闪');dodge=give(w,'闪','P2');other=give(w,'杀')
 action=next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')==Y and a['parameters'].get('cards')==[material] and a['parameters'].get('targets')==['P2'])
 w.step(action);settle(w,{'P2':dodge},stop='martial_mode')
 assert w._agent_pending['owner']=='P2';choose(w,'P2',mode);settle(w)
 assert w.locate(material)[0]=='DISCARD_PILE'
 assert any(e.event_type=='CARD_MOVE' and material in e.payload['cards'] and e.payload['reason']=='use_card' for e in w.events)
 assert not any(e.event_type=='CARD_MOVE' and material in e.payload['cards'] and e.payload['reason']=='discard' for e in w.events)
 p=w.standard_runtime.installed[('P1',Y)]['program'];assert round_budget(w,'P1',Y,p)[1:]==(1,2 if mode=='DAMAGE' else 1)
 if mode=='DAMAGE':assert w.players['P1'].hp==3
 else:
  hp=w.players['P2'].hp;w.command('use_card',player='P1',uid=other,targets=['P2'],skill_choices=no(w));settle(w)
  assert w.players['P2'].hp==hp
  nextslash=give(w,'杀');w.command('use_card',player='P1',uid=nextslash,targets=['P2'],skill_choices=no(w));settle(w)
  assert w.players['P2'].hp==hp-1
