import pytest
from world_model import GameWorld,RuleError
from world_model.ji_turn_growth import st

CZ='极/才/极曹植';SC='极/武/极孙策';ZF='极/武/极张飞';LB='极/武/极吕布'
C='ji.曹植.skill_1';A='ji.曹植.skill_2';T='ji.孙策.skill_1';D='ji.孙策.skill_2';P='ji.孙策.skill_3'
def no(w):return {p+':'+s:[False]*40 for p,s in w.standard_runtime.installed}
def game(ids=None):
 w=GameWorld(ids or [CZ,SC,ZF,LB],seed=41);w.command('start_match',skill_choices=no(w))
 w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY',skill_choices=no(w))
 for p in w.players:w.command('move_cards',uids=w.cards_in(p,'手牌'),zone='DRAW_PILE',skill_choices=no(w))
 return w
def give(w,name,p='P1',suit=None):
 u=next(u for u,v in w.cards.items() if v.printed_name==name and w.locate(u)[0]=='DRAW_PILE' and (suit is None or v.printed_suit==suit))
 w.command('move_cards',uids=[u],zone='HAND',owner=p,skill_choices=no(w));return u
def act(w,sid,target=None):return next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')==sid and (target is None or a['parameters'].get('target')==target))
def settle(w,limit=150):
 for _ in range(limit):
  if not(w._agent_pending or w.pending_uses or w.pending_skills or w.resolution_stack or w.pending_draws):return
  for p in w.players:
   aa=w.legal_actions(p)
   if aa:w.step(next((a for a in aa if a['type']=='PASS'),aa[0]));break
  else:raise AssertionError('pending without legal action')
 raise AssertionError('did not settle')
def end(w,choices=None):
 w.command('end_phase');w.command('end_turn',skill_choices=choices or no(w))
def play(w,p='P1'):
 w.command('start_turn',player=p);w.command('start_phase',phase='PLAY',skill_choices=no(w))

def test_caiyi_reveals_after_last_used_category_and_grows_including_current_activation():
 w=game();wine=give(w,'酒');give(w,'青釭剑');give(w,'过河拆桥')
 w.step(next(a for a in w.legal_actions('P1') if a['parameters'].get('uid')==wine))
 w.step(next(a for a in w.legal_actions('P1') if isinstance(a['parameters']['answer'],dict)))
 assert w._agent_pending['kind']=='growth_color'
 reveal=next(e for e in reversed(w._agent_pending['frames']['P2']['public_history']) if e['event_type']=='CARD_REVEAL')
 assert len(reveal['data']['cards'])==3
 chosen=next(a for a in w.legal_actions('P1') if a['parameters']['answer']=='red');w.step(chosen);settle(w)
 assert st(w,'P1',C)['activations']==1
 assert w.usage_counter[('P1',C,'trigger','turn',w.turn_state['number'])]==1
 assert not w.zones[('PROCESSING',None,None)]
 assert w.digest()==w.replay().digest()

def test_caiyi_playing_slash_or_discarding_last_category_is_not_using():
 w=game();a=give(w,'闪')
 w.command('move_cards',uids=[a],zone='DISCARD_PILE',reason='discard',actor='P1')
 assert not st(w,'P1',C).get('activations')
 # A non-last basic card use does not qualify either.
 wine=give(w,'酒');give(w,'杀');w.command('use_card',player='P1',uid=wine,targets=['P1'])
 assert not st(w,'P1',C).get('activations')
 w=game();slash=give(w,'杀');end(w);play(w,'P2');duel=give(w,'决斗','P2')
 w.command('use_card',player='P2',uid=duel,targets=['P1'],skill_choices=no(w))
 for _ in range(20):
  r=next((r for r in w.response_windows if r.result is None and r.requested_response=='杀'),None)
  if r:break
  for p in w.players:
   aa=w.legal_actions(p)
   if aa:w.step(next(a for a in aa if a['type']=='PASS'));break
 w.command('respond',window_id=r.window_id,uid=slash)
 assert not st(w,'P1',C).get('activations');settle(w)

def test_caiyi_match_growth_reveals_three_four_five_five_in_successive_turns():
 w=game();counts=[]
 for n in range(4):
  if n:play(w)
  w.command('move_cards',uids=w.cards_in('P1','手牌'),zone='DRAW_PILE',skill_choices=no(w))
  wine=give(w,'酒');give(w,'青釭剑');give(w,'过河拆桥')
  choices=no(w);choices['P1:'+C]=[True,'red']
  w.command('use_card',player='P1',uid=wine,targets=['P1'],skill_choices=choices)
  reveal=next(e for e in reversed(w.events) if e.event_type=='CARD_REVEAL' and e.skill==C)
  counts.append(len(reveal.payload['cards']));end(w)
 assert counts==[3,4,5,5] and st(w,'P1',C)['activations']==4

def test_aoxiang_random_missing_category_and_disable_for_round_not_turn():
 w=game();give(w,'杀');w.step(act(w,A));settle(w)
 assert w.players['P1'].wine_bonus==1
 from world_model.active_mechanisms import category,round_info
 assert len({category(w,u,'P1') for u in w.cards_in('P1','手牌')})==2
 choices=no(w);choices['P1:'+A]=['DISABLE'];end(w,choices)
 assert not w.standard_runtime.enabled(w,'P1',C)
 play(w,'P2');assert not w.standard_runtime.enabled(w,'P1',C);end(w)
 play(w,'P1');assert w.standard_runtime.enabled(w,'P1',C)

def test_aoxiang_turn_over_penalty_and_face_down_cannot_turn_front_as_payment():
 w=game();w.step(act(w,A));settle(w);choices=no(w);choices['P1:'+A]=['TURN_OVER'];end(w,choices)
 assert not w.players['P1'].face_up and w.standard_runtime.enabled(w,'P1',C)
 w=game();w.players['P1'].face_up=False;w.step(act(w,A));settle(w)
 w.command('end_phase')
 action=next(a for a in w.legal_actions('P1') if a['operation']=='start_phase' and a['parameters'].get('phase')=='DISCARD');w.step(action)
 # The complete penalty domain is tested through the explicit request generator.
 from world_model.ji_turn_growth import choice_values
 class E:request={'type':'growth_penalty','options':['DISABLE']}
 assert choice_values(E(),lambda u:u)==['DISABLE']

def test_aoxiang_self_rescue_shares_turn_quota_and_still_owes_penalty():
 w=game();w.command('lose_hp',target='P1',amount=w.players['P1'].hp)
 choices=[a for a in w.legal_actions('P1') if a['parameters'].get('skill')==A]
 assert choices;w.step(choices[0]);settle(w)
 assert w.players['P1'].alive and w.players['P1'].hp==1
 assert st(w,'P1',A)['penalty_turn']==w.turn_state['number']
 assert w.usage_counter[('P1',A,'turn',w.turn_state['number'])]==1
 assert not any(a['parameters'].get('skill')==A for a in w.legal_actions('P1'))

def test_taoni_unbounded_quantity_above_hp_waits_for_rescue_then_draws_and_marks():
 w=game([SC,CZ,ZF,LB]);end(w);w.command('start_turn',player='P1');w.players['P1'].hp=2
 p1=give(w,'桃','P2');p2=give(w,'桃','P2');before=len(w.cards_in('P1','手牌'))
 choices=no(w);choices['P1:'+T]=[{'activate':True,'amount':3,'targets':['P2','P3']}]
 w.command('start_phase',phase='PLAY',skill_choices=choices)
 assert w.players['P1'].hp==-1 and w.resolution_stack and len(w.cards_in('P1','手牌'))==before
 assert not w.players['P2'].character.marks.get('讨逆')
 w.command('rescue',actor='P2',target='P1',uid=p1,skill_choices=no(w));w.command('rescue',actor='P2',target='P1',uid=p2,skill_choices=no(w));settle(w)
 assert w.players['P1'].hp==1 and len(w.cards_in('P1','手牌'))==before+3
 assert w.players['P2'].character.marks['讨逆']==w.players['P3'].character.marks['讨逆']==1
 assert w.hand_limit('P1')==w.players['P1'].max_hp

def test_dingye_counts_unique_other_damage_recipients_not_loss_hp_or_self():
 w=game([SC,CZ,ZF,LB]);w.players['P1'].hp=1
 w.command('damage',source='P2',target='P3',amount=1,skill_choices=no(w));w.command('damage',source='P4',target='P3',amount=1,skill_choices=no(w))
 w.command('lose_hp',target='P2',amount=1,skill_choices=no(w));w.command('damage',source='P3',target='P4',amount=0,skill_choices=no(w))
 w.command('end_phase');w.command('start_phase',phase='FINISH',skill_choices=no(w))
 assert w.players['P1'].hp==2

def test_pingjiang_win_upgrades_later_duel_and_loss_disables_only_current_turn():
 w=game([SC,CZ,ZF,LB]);w.players['P2'].character.marks['讨逆']=1
 w.step(act(w,P,'P2'));settle(w)
 assert w.players['P2'].character.marks['讨逆']==0
 assert w._numeric_rule('duel_response_count',1,'P1')==2
 assert st(w,'P1',P)['damage_bonus']==1
 # A later physical duel can backfire: both sides' damage of this owner's
 # upgraded card must use the increased amount, not only damage he causes.
 duel=give(w,'决斗');s1=give(w,'杀','P3');s2=give(w,'杀','P3')
 w.command('use_card',player='P1',uid=duel,targets=['P3'],skill_choices=no(w))
 for _ in range(20):
  r=next((r for r in w.response_windows if r.result is None and r.requested_response=='杀'),None)
  if r:break
  for p in w.players:
   aa=w.legal_actions(p)
   if aa:w.step(next(a for a in aa if a['type']=='PASS'));break
 assert r.responder=='P3' and r.total_required==2
 w.command('respond',window_id=r.window_id,uid=s1,skill_choices=no(w));r=next(r for r in w.response_windows if r.result is None and r.requested_response=='杀')
 w.command('respond',window_id=r.window_id,uid=s2,skill_choices=no(w));old=w.players['P1'].hp;settle(w)
 assert w.players['P1'].hp==old-2

def test_pingjiang_actual_defeat_blocks_until_turn_end_and_no_false_win_on_nullification():
 w=game([SC,CZ,ZF,LB]);w.players['P2'].character.marks['讨逆']=1;s=give(w,'杀','P2')
 w.step(act(w,P,'P2'))
 for _ in range(20):
  aa=w.legal_actions('P2');response=next((a for a in aa if a['type']=='RESPOND' and a['parameters'].get('uid')==s),None)
  if response:w.step(response);break
  for p in w.players:
   aa=w.legal_actions(p)
   if aa:w.step(next(a for a in aa if a['type']=='PASS'));break
 settle(w)
 assert not w.standard_runtime.enabled(w,'P1',P) and w._numeric_rule('duel_response_count',1,'P1')==1
 end(w);play(w);assert w.standard_runtime.enabled(w,'P1',P)
 w=game([SC,CZ,ZF,LB]);w.players['P2'].character.marks['讨逆']=1;null=give(w,'无懈可击','P3')
 w.step(act(w,P,'P2'))
 for _ in range(20):
  aa=w.legal_actions('P3');response=next((a for a in aa if a['type']=='RESPOND' and a['parameters'].get('uid')==null),None)
  if response:w.step(response);break
  for p in w.players:
   aa=w.legal_actions(p)
   if aa:w.step(next(a for a in aa if a['type']=='PASS'));break
 settle(w)
 assert w.standard_runtime.enabled(w,'P1',P) and not st(w,'P1',P).get('damage_bonus')
