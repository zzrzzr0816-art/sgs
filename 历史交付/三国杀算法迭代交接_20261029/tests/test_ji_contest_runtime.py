import pytest
from world_model import GameWorld,RuleError
from world_model.active_mechanisms import round_info

CC='极/权/极曹操';DZ='极/权/极董卓';YS='极/权/极袁绍';ZF='极/武/极张飞'
Z='ji.曹操.skill_1';L='ji.曹操.skill_2';W='ji.董卓.skill_1';B='ji.董卓.skill_2';M='ji.袁绍.skill_1';N='ji.袁绍.skill_2'
def no(w):return {p+':'+s:[False]*40 for p,s in w.standard_runtime.installed}
def game(ids=None):
 w=GameWorld(ids or [CC,DZ,YS,ZF],seed=48);w.command('start_match',skill_choices=no(w));w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY',skill_choices=no(w))
 for p in w.players:w.command('move_cards',uids=w.cards_in(p,'手牌'),zone='DRAW_PILE',skill_choices=no(w))
 return w
def give(w,p,rank=None,name=None,color=None):
 u=next(u for u,c in w.cards.items() if w.locate(u)[0]=='DRAW_PILE' and (rank is None or c.printed_rank==rank) and (name is None or c.printed_name==name) and (color is None or w.effective(u,'color',p)==color))
 w.command('move_cards',uids=[u],zone='HAND',owner=p,skill_choices=no(w));return u
def act(w,sid,target=None):return next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')==sid and (target is None or a['parameters'].get('target')==target))
def settle(w,choose_cards=None,dodge=None,limit=150):
 for _ in range(limit):
  if not(w._agent_pending or w.pending_uses or w.pending_skills or w.pending_draws or w.resolution_stack):return
  for p in w.players:
   aa=w.legal_actions(p)
   if not aa:continue
   selected=None
   if w._agent_pending and w._agent_pending['kind']=='contest_commit' and choose_cards:
    selected=next((a for a in aa if a['parameters']['answer']==choose_cards[p]),None)
   if dodge and p==dodge[0]:selected=next((a for a in aa if a['type']=='RESPOND' and a['parameters'].get('uid')==dodge[1]),selected)
   w.step(selected or next((a for a in aa if a['type']=='PASS'),aa[0]));break
  else:raise AssertionError('pending with no action')
 raise AssertionError('unsettled')

def test_delu_simultaneous_private_commit_unique_max_with_participant_bonus_and_public_reveal():
 w=game();a=give(w,'P1',rank=11);b=give(w,'P3',rank=12)
 w.step(act(w,L,['P3']));assert w._agent_pending['owner']=='P1'
 w.step(next(a0 for a0 in w.legal_actions('P1') if a0['parameters']['answer']==a))
 assert w._agent_pending['owner']=='P3' and w.locate(a)[:2]==('HAND','P1')
 assert not any(e['event_type']=='PINDIAN' for e in w.observe('P3')['public_history'])
 w.step(next(a0 for a0 in w.legal_actions('P3') if a0['parameters']['answer']==b));settle(w)
 event=next(e for e in w.events if e.event_type=='PINDIAN' and e.payload.get('subtype')=='ZHULU')
 assert event.payload['winner']=='P1' and event.payload['ranks_by_player']['P1']==13
 seen=next(e for e in w.observe('P2')['public_history'] if e['event_id']==event.event_id)
 assert {c['uid'] for c in seen['data']['cards']}=={a,b}
 assert not w.zones[('PROCESSING',None,None)] and w.digest()==w.replay().digest()

def test_delu_tied_highest_has_no_winner_or_loot_and_empty_targets_are_not_silently_removed():
 w=game();a=give(w,'P1',rank=10);b=give(w,'P3',rank=12);extra=give(w,'P3',name='闪')
 w.step(act(w,L,['P3']));settle(w,{'P1':a,'P3':b})
 e=next(e for e in w.events if e.event_type=='PINDIAN')
 assert e.payload['winner'] is None and e.payload['result']=='TIED_MAX_NO_WINNER'
 assert w.locate(extra)[:2]==('HAND','P3')
 w=game();give(w,'P1',rank=10);give(w,'P2',rank=1)
 assert not any(a['parameters'].get('skill')==L and 'P3' in a['parameters'].get('target',[]) for a in w.legal_actions('P1'))
 with pytest.raises(RuleError):w.command('activate_skill',player='P1',skill=L,target=['P2','P3'])

@pytest.mark.parametrize('same',[True,False])
def test_zhujiu_each_chooses_own_hand_atomic_exchange_and_color_reward(same):
 w=game();a=give(w,'P1',color='red');b=give(w,'P2',color='red' if same else 'black');w.players['P1'].hp-=1;hp=w.players['P1'].hp;other=w.players['P2'].hp
 w.step(act(w,Z,'P2'));w.step(next(c for c in w.legal_actions('P1') if c['parameters']['answer']==a))
 assert w._agent_pending['owner']=='P2' and w.locate(a)[:2]==('HAND','P1')
 w.step(next(c for c in w.legal_actions('P2') if c['parameters']['answer']==b));settle(w)
 assert w.locate(a)[:2]==('HAND','P2') and w.locate(b)[:2]==('HAND','P1')
 assert w.players['P1'].hp==hp+int(same) and w.players['P2'].hp==other-int(not same)

def test_weicheng_declared_multi_slash_then_only_undodged_loser_loses_extra_hp():
 w=game([DZ,CC,YS,ZF]);weapon=give(w,'P1',name='青釭剑');w.command('equip',player='P1',uid=weapon)
 a=give(w,'P1',rank=13);b=give(w,'P2',rank=2);c=give(w,'P3',rank=3);dodge=give(w,'P3',name='闪')
 before={p:w.players[p].hp for p in ('P2','P3')};w.usage_counter[('P1','slash','phase',w.phase_state['number'])]=5
 w.step(act(w,W,['P2','P3']));settle(w,{'P1':a,'P2':b,'P3':c},('P3',dodge))
 assert w.players['P2'].hp==before['P2']-2 and w.players['P3'].hp==before['P3']
 use=next(e for e in w.events if e.event_type=='CARD_USE' and e.skill==W)
 assert use.payload['targets']==['P2','P3'] and use.payload['usage_rule']['count_increment']==0
 assert w.usage_counter[('P1','slash','phase',w.phase_state['number'])]==5

def test_weicheng_illegal_distance_skips_whole_declared_group_without_undoing_contest():
 w=game([DZ,CC,YS,ZF]);a=give(w,'P1',rank=13);b=give(w,'P2',rank=2);c=give(w,'P3',rank=3)
 before=[p.hp for p in w.players.values()];w.step(act(w,W,['P2','P3']));settle(w,{'P1':a,'P2':b,'P3':c})
 assert [p.hp for p in w.players.values()]==before
 assert any(e.event_type=='PINDIAN' for e in w.events)
 activation=next(e for e in w.events if e.event_type=='SKILL_ACTIVATE' and e.skill==W)
 assert activation.payload.get('not_used_reason') and not any(e.event_type=='CARD_USE' and e.skill==W for e in w.events)

def test_bianguan_first_contest_collects_basic_and_damage_cards_exempts_only_those_uids_this_round():
 w=game([DZ,CC,YS,ZF]);a=give(w,'P1',name='杀');b=give(w,'P2',name='闪')
 w.step(act(w,W,['P2']));settle(w,{'P1':a,'P2':b})
 assert w.locate(a)[:2]==w.locate(b)[:2]==('HAND','P1')
 mods=[m for m in w.modifiers if m.property=='card_quota_exempt' and m.player=='P1']
 assert {m.card for m in mods}=={a,b} and all(m.expires=='ROUND_END' for m in mods)
 w.command('end_phase');w.command('end_turn',skill_choices=no(w));w.command('start_turn',player='P1')
 assert not any(m.property=='card_quota_exempt' and m.card in (a,b) for m in w.modifiers)

def test_bianguan_unlimited_actual_slashes_still_count_unlike_weicheng_explicit_count_exemption():
 w=game([DZ,CC,YS,ZF]);a=give(w,'P1',name='杀');b=give(w,'P2',name='杀')
 w.step(act(w,W,['P2']));settle(w,{'P1':a,'P2':b})
 w.usage_counter[('P1','slash','phase',w.phase_state['number'])]=9
 for i,u in enumerate((a,b),start=10):
  assert any(ac['parameters'].get('uid')==u and ac['parameters'].get('targets')==['P2'] for ac in w.legal_actions('P1'))
  w.command('use_card',player='P1',uid=u,targets=['P2'],skill_choices=no(w));settle(w)
  assert w.usage_counter[('P1','slash','phase',w.phase_state['number'])]==i

def test_bianguan_second_participation_same_round_does_not_collect_again():
 w=game([DZ,CC,YS,ZF]);a=give(w,'P1',name='杀');b=give(w,'P2',name='闪')
 w.step(act(w,W,['P2']));settle(w,{'P1':a,'P2':b})
 w.command('end_phase');w.command('end_turn',skill_choices=no(w));w.command('start_turn',player='P3');w.command('start_phase',phase='PLAY')
 cards={'P1':give(w,'P1',name='杀'),'P2':give(w,'P2',rank=2),'P3':give(w,'P3',rank=13),'P4':give(w,'P4',rank=3)}
 action=next(a for a in w.legal_actions('P3') if a['parameters'].get('skill')==N)
 w.step(action);settle(w,cards)
 assert w.locate(cards['P1'])[0]=='DISCARD_PILE'
 assert w.usage_counter[('P1',B,'trigger','round',round_info(w)[0])]==1

def test_bianguan_collects_delayed_damage_card_lightning_not_only_immediate_damage_ops():
 w=game([DZ,CC,YS,ZF]);a=give(w,'P1',name='闪');lightning=give(w,'P2',name='闪电')
 w.step(act(w,W,['P2']));settle(w,{'P1':a,'P2':lightning})
 assert w.locate(lightning)[:2]==('HAND','P1')
 assert any(m.property=='card_quota_exempt' and m.card==lightning and m.player=='P1' for m in w.modifiers)

def test_mengshou_compares_prior_actual_round_damage_and_decline_does_not_consume():
 w=game([YS,CC,DZ,ZF]);hp=w.players['P1'].hp
 w.command('damage',source='P2',target='P4',amount=1,skill_choices=no(w))
 choices=no(w);choices['P1:'+M]=[True]
 w.command('damage',source='P2',target='P1',amount=1,skill_choices=choices);assert w.players['P1'].hp==hp-1
 w.command('damage',source='P1',target='P3',amount=2,skill_choices=no(w))
 w.command('damage',source='P2',target='P1',amount=1,skill_choices=choices);assert w.players['P1'].hp==hp-1
 w.command('damage',source='P2',target='P1',amount=1,skill_choices=choices);assert w.players['P1'].hp==hp-2
 assert w.usage_counter[('P1',M,'trigger','round',round_info(w)[0])]==1

def test_zunbei_winner_uses_volley_then_owner_draws_distinct_actual_damage_recipients():
 w=game([YS,CC,DZ,ZF]);cards={p:give(w,p,rank=n) for p,n in zip(w.players,[13,2,3,4])};old=len(w.cards_in('P1','手牌'))
 w.step(act(w,N));settle(w,cards)
 use=next(e for e in w.events if e.event_type=='CARD_USE' and e.skill==N)
 damaged={e.target for e in w.events if e.event_type=='DAMAGE' and e.payload.get('card_use')==use.event_id and e.payload.get('final_amount',0)>0}
 assert damaged=={'P2','P3','P4'} and len(w.cards_in('P1','手牌'))==old-1+len(damaged)

def test_bianguan_death_contest_and_tie_has_no_invented_winner():
 w=game([DZ,CC,YS,ZF]);cards={p:give(w,p,rank=7) for p in ('P2','P3','P4')};hp={p:w.players[p].hp for p in cards}
 w.command('lose_hp',target='P1',amount=w.players['P1'].hp)
 # Pass all rescue windows, then the persistent death skill must still ask
 # each surviving participant for a card, before checking match completion.
 settle(w,cards)
 e=next(e for e in w.events if e.event_type=='PINDIAN' and e.skill==B)
 assert e.payload['winner'] is None and not w.players['P1'].alive
 assert all(w.players[p].hp==hp[p]-1 for p in cards)
