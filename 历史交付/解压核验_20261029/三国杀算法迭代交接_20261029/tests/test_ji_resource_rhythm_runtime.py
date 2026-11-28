import pytest
from world_model import GameWorld,RuleError
from test_agent_api import give,null_passes
from test_ji_sunshangxiang_runtime import settle
from world_model.advanced_mechanisms import resource_add

LU='极/智/极陆逊';XQ='极/才/极小乔';ZF='极/武/极张飞';ZY='极/智/极周瑜'
Q='ji.陆逊.skill_1';W='ji.陆逊.skill_2';T='ji.小乔.skill_1';S='ji.小乔.skill_2'

def game(ids=None):
    w=GameWorld(ids or [LU,XQ,ZF,ZY],seed=31)
    choices={pid+':'+sid:[False]*10 for pid,sid in w.standard_runtime.installed}
    w.command('start_match',skill_choices=choices)
    w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY')
    for pid in w.players:w.command('move_cards',uids=w.cards_in(pid,'手牌'),zone='DRAW_PILE',skill_choices=choices)
    return w

def act(w,sid,target,mode=None):
    return next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')==sid and
                a['parameters'].get('target')==target and (mode is None or a['parameters'].get('reward')=={'mode':mode}))

def test_start_match_choice_discards_actual_initial_hand_then_three_resource_matches_draw_two():
    w=GameWorld([LU,XQ,ZF,ZY],seed=31);w.step(w.legal_actions('P1')[0])
    assert w._agent_pending['owner']=='P1'
    choice=next(a for a in w.legal_actions('P1') if isinstance(a['parameters']['answer'],dict) and len(a['parameters']['answer'].get('cards',[]))==1)
    uid=choice['parameters']['answer']['cards'][0];w.step(choice)
    assert w.match_state['started'] and w.locate(uid)[0]=='DISCARD_PILE'
    assert w.players['P1'].character.marks['谋略值']==3
    assert len(w.cards_in('P1','手牌'))==5
    assert w.digest()==w.replay().digest()

def test_resource_change_only_matches_real_change_and_does_not_retrigger_on_hand_change():
    w=game();resource_add(w,'P1','谋略值',0,Q)
    assert not w.cards_in('P1','手牌')
    give(w,'杀');give(w,'杀');resource_add(w,'P1','谋略值',2,Q)
    assert len(w.cards_in('P1','手牌'))==4
    for uid in w.cards_in('P1','手牌')[:2]:w.command('move_cards',uids=[uid],zone='DRAW_PILE')
    assert len(w.cards_in('P1','手牌'))==2

def test_resource_modes_thresholds_use_at_least_one_and_modes_have_separate_quotas():
    w=game();give(w,'闪');give(w,'杀');give(w,'杀','P2');give(w,'闪','P2');give(w,'酒','P3')
    assert not any(a['parameters'].get('reward')=={'mode':'DAMAGE'} and a['parameters'].get('target')=='P3' for a in w.legal_actions('P1'))
    w.step(act(w,W,'P2','DAMAGE'));assert w.players['P2'].hp==w.players['P2'].max_hp-1
    assert w.players['P1'].character.marks['谋略值']==2 and len(w.cards_in('P1','手牌'))==4
    w.step(act(w,W,'P3','DISCARD'));assert w._agent_pending['owner']=='P1'
    w.step(w.legal_actions('P1')[0]);assert w._agent_pending['owner']=='P3'
    assert len(w.legal_actions('P3'))==1
    w.step(w.legal_actions('P3')[0])
    assert w.players['P1'].character.marks['谋略值']==4
    for _ in range(4):give(w,'杀','P2')
    assert not any(a['parameters'].get('skill')==W for a in w.legal_actions('P1'))

def test_mode_self_discard_requires_two_distinct_materials():
    w=game();a=give(w,'杀');b=give(w,'闪');resource_add(w,'P1','谋略值',5,Q)
    w.step(act(w,W,'P1','DISCARD'));w.step(next(a for a in w.legal_actions('P1') if a['parameters']['answer']==b))
    assert all(a['parameters']['answer']!=b for a in w.legal_actions('P1'))
    w.step(w.legal_actions('P1')[0]);assert w.locate(a)[0]==w.locate(b)[0]=='DISCARD_PILE'

def test_damage_mode_finishes_dying_before_granting_resource():
    w=game();give(w,'杀','P2');give(w,'闪','P2');w.players['P2'].hp=1
    w.step(act(w,W,'P2','DAMAGE'));assert w.pending_skills and w.players['P1'].character.marks.get('谋略值',0)==0
    settle(w)
    assert not w.players['P2'].alive and w.players['P1'].character.marks['谋略值']==2

def test_tongxin_ping_donor_selects_own_card_then_compares_post_transfer_counts():
    w=game([XQ,LU,ZF,ZY]);uid=give(w,'杀','P2');give(w,'闪','P2');give(w,'酒')
    w.step(act(w,T,'P2'));assert w._agent_pending['owner']=='P2'
    assert uid not in str(w.observe('P1')['players']['P2'])
    w.step(next(a for a in w.legal_actions('P2') if a['parameters']['answer']==uid))
    assert w.locate(uid)[1]=='P1' and len(w.cards_in('P2','手牌'))==2
    assert not any(a['parameters'].get('skill')==T for a in w.legal_actions('P1'))

def test_first_new_category_flips_rhythm_resets_phase_quota_and_ze_transfers_then_damages():
    w=game([XQ,LU,ZF,ZY]);wine=give(w,'酒');uid=give(w,'杀','P2');give(w,'闪','P2')
    w.step(act(w,T,'P2'));w.step(next(a for a in w.legal_actions('P2') if a['parameters']['answer']==uid))
    w.command('use_card',player='P1',uid=wine,targets=['P1'])
    assert w.players['P1'].character.skill_state[T]['rhythm']=='ZE'
    w.step(act(w,T,'P2'));assert w._agent_pending['owner']=='P1'
    w.step(w.legal_actions('P1')[0]);assert w.players['P2'].hp==w.players['P2'].max_hp-1
    slash=give(w,'杀');w.command('use_card',player='P1',uid=slash,targets=['P4']);w.command('respond',window_id=w.response_windows[-1].window_id)
    assert w.players['P1'].character.skill_state[T]['rhythm']=='ZE'
    assert not any(a['parameters'].get('skill')==T for a in w.legal_actions('P1'))
    gear=give(w,'八卦阵');w.command('use_card',player='P1',uid=gear,targets=[])
    assert w.players['P1'].character.skill_state[T]['rhythm']=='PING'
    assert any(a['parameters'].get('skill')==T for a in w.legal_actions('P1'))

def test_equipment_subtypes_are_one_category_and_public_state_is_explicit():
    w=game([XQ,LU,ZF,ZY]);armor=give(w,'八卦阵');weapon=give(w,'青釭剑')
    w.command('use_card',player='P1',uid=armor,targets=[]);w.command('use_card',player='P1',uid=weapon,targets=[])
    assert w.observe('P2')['players']['P1']['skill_states'][T]['rhythm']=='ZE'

def test_shaoyan_is_optional_and_once_per_turn_after_material_cost():
    w=game();slash=give(w,'杀');give(w,'酒');give(w,'闪');trick=give(w,'过河拆桥')
    w.command('use_card',player='P1',uid=slash,targets=['P2'],skill_choices={'P2:'+S:[True]})
    assert len(w.cards_in('P2','手牌'))==1
    w.command('respond',window_id=w.response_windows[-1].window_id)
    w.command('use_card',player='P1',uid=trick,targets=['P2']);settle(w)
    assert w.usage_counter[('P2',S,'trigger','turn',w.turn_state['number'])]==1

def test_response_use_flips_rhythm_but_duel_play_does_not():
    w=game();slash=give(w,'杀');dodge=give(w,'闪','P2')
    w.command('use_card',player='P1',uid=slash,targets=['P2'])
    w.command('respond',window_id=w.response_windows[-1].window_id,uid=dodge)
    assert w.players['P2'].character.skill_state[T]['rhythm']=='ZE'
    w=game();duel=give(w,'决斗');slash=give(w,'杀','P2')
    w.command('use_card',player='P1',uid=duel,targets=['P2']);null_passes(w)
    w.command('respond',window_id=w.response_windows[-1].window_id,uid=slash)
    assert w.players['P2'].character.skill_state[T]['rhythm']=='PING'
