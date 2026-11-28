import pytest
from world_model import GameWorld,RuleError
from world_model.active_mechanisms import round_budget,round_info

ZY='极/武/极赵云';CC='极/权/极曹操';DW='极/武/极典韦';ZR='极/武/极祝融'
L='ji.赵云.skill_1';T='ji.赵云.skill_2';J='ji.赵云.skill_3'
def no(w):return {p+':'+s:[False]*50 for p,s in w.standard_runtime.installed}
def game(phase='PLAY'):
 w=GameWorld([ZY,CC,DW,ZR],seed=57);w.command('start_match',skill_choices=no(w));w.command('start_turn',player='P1')
 if phase:w.command('start_phase',phase=phase,skill_choices=no(w))
 for p in w.players:w.command('move_cards',uids=w.cards_in(p,'手牌'),zone='DRAW_PILE',skill_choices=no(w))
 return w
def give(w,name,p='P1',suit=None):
 u=next(u for u,c in w.cards.items() if w.locate(u)[0]=='DRAW_PILE' and c.printed_name==name and (suit is None or c.printed_suit==suit))
 w.command('move_cards',uids=[u],zone='HAND',owner=p,skill_choices=no(w));return u
def tops(w,suits):
 chosen=[]
 for s in suits:chosen.append(next(u for u,c in w.cards.items() if u not in chosen and w.locate(u)[0]=='DRAW_PILE' and c.printed_suit==s))
 w.command('move_cards',uids=chosen,zone='DRAW_PILE',top=True);return chosen
def choose(w,p,answer):w.step(next(a for a in w.legal_actions(p) if a['parameters'].get('answer')==answer))
def settle(w,limit=150):
 for _ in range(limit):
  if not(w._agent_pending or w.pending_uses or w.pending_skills or w.pending_draws or w.resolution_stack):return
  for p in w.players:
   aa=w.legal_actions(p)
   if aa:w.step(next((a for a in aa if a['type']=='PASS'),aa[0]));break
  else:raise AssertionError('pending without actions')
 raise AssertionError('unsettled')

@pytest.mark.parametrize('same',[False,True])
def test_longyi_revealed_suits_compare_to_event_suit_not_each_other(same):
 w=game();wine=give(w,'酒');suit=w.cards[wine].printed_suit;different=next(s for s in ('heart','spade','club','diamond') if s!=suit)
 cards=tops(w,[different,suit if same else different]);choices=no(w);choices['P1:'+L]=[{'activate':True,'count':2}]+([] if same else ['P2'])
 w.command('use_card',player='P1',uid=wine,targets=['P1'],skill_choices=choices)
 assert all(w.locate(u)[:2]==(('DISCARD_PILE',None) if same else ('HAND','P2')) for u in cards)
 assert w.usage_counter[('P1',L,'round',round_info(w)[0])]==1
 assert w.digest()==w.replay().digest()

def test_longyi_zero_reveal_still_spends_initial_budget_and_hp_loss_does_not_refill():
 w=game();wine=give(w,'酒');choices=no(w);choices['P1:'+L]=[{'activate':True,'count':0}]
 w.command('use_card',player='P1',uid=wine,targets=['P1'],skill_choices=choices)
 p=w.standard_runtime.installed[('P1',L)]['program'];assert round_budget(w,'P1',L,p)[1:]==(1,1)
 w.command('lose_hp',target='P1',amount=1,skill_choices=no(w));assert round_budget(w,'P1',L,p)[1:]==(1,1)
 w.command('damage',source='P2',target='P1',amount=1,skill_choices=no(w));assert round_budget(w,'P1',L,p)[1:]==(1,2)

def test_longyi_real_played_slash_in_duel_uses_same_quota_and_can_grant_cards():
 w=game();slash=give(w,'杀');suit=w.cards[slash].printed_suit;different=next(s for s in ('heart','spade','club','diamond') if s!=suit)
 w.command('end_phase');w.command('end_turn',skill_choices=no(w));w.command('start_turn',player='P2');w.command('start_phase',phase='PLAY')
 duel=give(w,'决斗','P2');card=tops(w,[different])[0];w.command('use_card',player='P2',uid=duel,targets=['P1'],skill_choices=no(w))
 for _ in range(20):
  rr=next((r for r in w.response_windows if r.result is None and r.requested_response=='杀'),None)
  if rr:break
  for p in w.players:
   aa=w.legal_actions(p)
   if aa:w.step(next(a for a in aa if a['type']=='PASS'));break
 choices=no(w);choices['P1:'+L]=[{'activate':True,'count':1},'P1']
 w.command('respond',window_id=rr.window_id,uid=slash,skill_choices=choices);settle(w)
 assert w.locate(card)[:2]==('HAND','P1')
 assert w.usage_counter[('P1',L,'round',round_info(w)[0])]==1

def test_talan_deck_gain_during_own_play_is_exact_uid_permanent_no_count_and_requires_skill():
 w=game();tagged=give(w,'杀');untagged=give(w,'杀','P2')
 w.command('move_cards',uids=[untagged],zone='HAND',owner='P1',reason='give',actor='P2',skill_choices=no(w))
 w.usage_counter[('P1','slash','phase',w.phase_state['number'])]=5
 aa=w.legal_actions('P1');assert any(a['parameters'].get('uid')==tagged for a in aa) and not any(a['parameters'].get('uid')==untagged for a in aa)
 w.players['P1'].character.disabled_skills.append(T)
 assert not any(a['parameters'].get('uid')==tagged for a in w.legal_actions('P1'))
 w.players['P1'].character.disabled_skills.remove(T)
 w.command('use_card',player='P1',uid=tagged,targets=['P2'],skill_choices=no(w));settle(w)
 assert w.usage_counter[('P1','slash','phase',w.phase_state['number'])]==5
 remaining=give(w,'杀');w.command('end_phase');w.command('end_turn',skill_choices=no(w));w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY')
 w.usage_counter[('P1','slash','phase',w.phase_state['number'])]=8
 assert any(a['parameters'].get('uid')==remaining for a in w.legal_actions('P1'))

def test_talan_first_weapon_arms_only_next_slash_and_second_weapon_not_again():
 w=game();first=give(w,'青釭剑');second=give(w,'古锭刀');slash1=give(w,'杀');slash2=give(w,'杀');dodge=give(w,'闪','P2')
 w.command('use_card',player='P1',uid=first,targets=[],skill_choices=no(w));assert w.read_mark('P1',T,'next_slash_no_response')==1
 hp=w.players['P2'].hp;w.command('use_card',player='P1',uid=slash1,targets=['P2'],skill_choices=no(w));settle(w)
 assert w.players['P2'].hp==hp-1 and w.locate(dodge)[:2]==('HAND','P2') and w.read_mark('P1',T,'next_slash_no_response')==0
 w.command('use_card',player='P1',uid=second,targets=[],skill_choices=no(w));assert w.read_mark('P1',T,'next_slash_no_response')==0
 w.command('use_card',player='P1',uid=slash2,targets=['P2'],skill_choices=no(w))
 assert any(a['type']=='RESPOND' and a['parameters'].get('uid')==dodge for a in w.legal_actions('P2'))

def test_jueya_actual_damage_source_opaque_gain_order_extra_turn_and_normal_seat_resume():
 w=game();a=give(w,'闪');b=give(w,'桃');order=[b,a];loot=give(w,'酒','P2');slash=give(w,'杀','P2')
 w.command('end_phase');w.command('end_turn',skill_choices=no(w));w.command('start_turn',player='P2');w.command('start_phase',phase='PLAY');w.players['P1'].hp=1
 w.command('use_card',player='P2',uid=slash,targets=['P1'],skill_choices=no(w))
 # Choose to take the real Slash hit; revival is an explicit limited choice.
 w.step(next(ac for ac in w.legal_actions('P1') if ac['type']=='PASS'))
 assert w._agent_pending['skill']==J;choose(w,'P1',{'activate':True});choose(w,'P1',order)
 assert w._agent_pending['kind']=='zhao_source_card'
 aa=w.legal_actions('P1');hidden=next(ac for ac in aa if isinstance(ac['parameters']['answer'],dict) and 'hidden_hand' in ac['parameters']['answer'])
 assert loot not in str(w.observe('P1')['players']['P2'])
 w.step(hidden);settle(w)
 assert w.players['P1'].hp==1 and not w.resolution_stack and w.locate(loot)[:2]==('HAND','P1')
 assert w.zones[('DRAW_PILE',None,None)][:2]==order and w.extra_turn_queue[0]['player']=='P1'
 normal=w.players['P1'].normal_turns;round_before=round_info(w)[0]
 w.command('end_phase');w.command('end_turn',skill_choices=no(w))
 turn=next(ac for ac in w.legal_actions('P1') if ac['operation']=='start_turn');assert turn['parameters']['extra'] is True
 w.step(turn);assert w.players['P1'].normal_turns==normal and round_info(w)[0]==round_before
 w.command('end_turn',skill_choices=no(w))
 assert any(ac['operation']=='start_turn' and ac['parameters']['player']=='P3' and not ac['parameters'].get('extra') for ac in w.legal_actions('P3'))

def test_jueya_empty_hand_no_source_keeps_recovery_and_extra_turn_once_match():
 w=game();choices=no(w);choices['P1:'+J]=[{'activate':True,'order':[]}]
 w.command('lose_hp',target='P1',amount=5,skill_choices=choices)
 assert w.players['P1'].hp==1 and not w.resolution_stack and w.extra_turn_queue[0]['player']=='P1'
 w.command('lose_hp',target='P1',amount=1,skill_choices=choices)
 assert w.players['P1'].hp==0 and w.resolution_stack and len(w.extra_turn_queue)==1

def test_jueya_explicit_large_hand_arbitrary_permutation_not_only_policy_order_candidates():
 w=game();cards=[give(w,n) for n in ['杀','闪','桃','酒','过河拆桥','青釭剑']];order=[cards[i] for i in (2,5,0,4,1,3)]
 choices=no(w);choices['P1:'+J]=[{'activate':True,'order':order}]
 w.command('lose_hp',target='P1',amount=4,skill_choices=choices)
 assert w.players['P1'].hp==1 and w.zones[('DRAW_PILE',None,None)][:6]==order

def test_jueya_no_ancestor_source_does_not_steal_from_unrelated_previous_damage_source():
 w=game();loot=give(w,'酒','P2');w.command('damage',source='P2',target='P3',amount=1,skill_choices=no(w))
 choices=no(w);choices['P1:'+J]=[{'activate':True,'order':[]}]
 w.command('lose_hp',target='P1',amount=4,skill_choices=choices)
 assert w.players['P1'].hp==1 and w.locate(loot)[:2]==('HAND','P2') and w.extra_turn_queue

def test_talan_deck_reveal_processing_gain_from_longyi_preserves_real_deck_provenance():
 w=game();wine=give(w,'酒');suit=w.cards[wine].printed_suit
 material=next(u for u,c in w.cards.items() if c.printed_name=='杀' and c.printed_suit!=suit and w.locate(u)[0]=='DRAW_PILE')
 w.command('move_cards',uids=[material],zone='DRAW_PILE',top=True)
 choices=no(w);choices['P1:'+L]=[{'activate':True,'count':1},'P1']
 w.command('use_card',player='P1',uid=wine,targets=['P1'],skill_choices=choices)
 assert w.locate(material)[:2]==('HAND','P1')
 assert any(m.property=='card_count_exempt' and m.card==material for m in w.modifiers)
 w.usage_counter[('P1','slash','phase',w.phase_state['number'])]=8
 w.command('use_card',player='P1',uid=material,targets=['P2'],skill_choices=no(w));settle(w)
 assert w.usage_counter[('P1','slash','phase',w.phase_state['number'])]==8
