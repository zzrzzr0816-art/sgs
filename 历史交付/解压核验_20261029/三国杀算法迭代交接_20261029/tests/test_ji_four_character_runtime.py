"""Runtime regressions for four distinct Ji heroes, including suspended paths."""
import json
import pytest
from test_agent_api import game,give
from test_ji_sunshangxiang_runtime import settle
from world_model import RuleError

LINEUP=['极/武/极张飞','极/智/极周瑜','极/武/极吕布','极/武/极孙尚香']
ZY=[LINEUP[1],LINEUP[3],LINEUP[2],LINEUP[0]]
H='ji.张飞.skill_1';T='ji.张飞.skill_2';F='ji.周瑜.skill_2'

def play_resource_game():
    w=game(ZY,phase='DRAW');w.command('end_phase');w.command('start_phase',phase='PLAY')
    return w

def skill(w,sid,target):
    return next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')==sid and a['parameters'].get('target')==target)

def test_four_distinct_ji_roles_have_all_skills_installed():
    w=game(LINEUP)
    assert len(w.standard_runtime.installed)==8
    assert len(set(w.initial_templates))==4
    assert all(s['status']=='EXECUTABLE' and s['card_needs'] for t in w.templates.values() for s in t['skills'])

def test_first_self_equipment_use_arms_bonus_then_next_damage_consumes_it():
    w=game(LINEUP);armor=give(w,'八卦阵')
    w.command('use_card',player='P1',uid=armor,targets=[])
    assert w.read_mark('P1',H,'next_damage_bonus')==1
    slash=give(w,'杀');w.command('use_card',player='P1',uid=slash,targets=['P2'])
    w.command('respond',window_id=w.response_windows[-1].window_id)
    assert w.players['P2'].hp==1 and w.read_mark('P1',H,'next_damage_bonus')==0
    w.command('damage',source='P1',target='P4',amount=1)
    assert w.players['P4'].hp==3
    weapon=give(w,'古锭刀');w.command('use_card',player='P1',uid=weapon,targets=[])
    assert w.read_mark('P1',H,'next_damage_bonus')==0
    assert w.digest()==w.replay().digest()

def test_dodged_slash_keeps_bonus_and_prevented_damage_refunds_claim():
    w=game(LINEUP);wine=give(w,'酒');w.command('use_card',player='P1',uid=wine,targets=['P1'])
    dodge=give(w,'闪','P2');slash=give(w,'杀')
    w.command('use_card',player='P1',uid=slash,targets=['P2']);w.command('respond',window_id=w.response_windows[-1].window_id,uid=dodge)
    assert w.read_mark('P1',H,'next_damage_bonus')==1
    def prevent(world,event):event.cancelled=True
    w.triggers.register('BEFORE_DAMAGE','fixture.prevent',prevent,owner='P2')
    w.command('damage',source='P1',target='P2',amount=1)
    assert w.read_mark('P1',H,'next_damage_bonus')==1 and w.players['P2'].hp==3

def test_turn_end_expires_unspent_damage_bonus():
    w=game(LINEUP);wine=give(w,'酒');w.command('use_card',player='P1',uid=wine,targets=['P1'])
    w.command('end_phase');w._last_phase=5;w.command('end_turn')
    assert w.read_mark('P1',H,'next_damage_bonus')==0

def test_hupo_reveals_then_each_mode_has_its_own_phase_quota():
    w=game(LINEUP);own=[give(w,'杀'),give(w,'杀'),give(w,'闪')]
    enemy=[give(w,'杀','P2'),give(w,'杀','P2'),give(w,'桃','P2')]
    w.step(skill(w,T,'P2'))
    assert w._agent_pending['kind']=='revealed_hand_control'
    obs=w.observe('P1')
    revealed={c['uid'] for e in obs['public_history'] if e['event_type']=='CARD_REVEAL' for c in e['data']['cards']}
    assert set(own+enemy)<=revealed
    w.step(next(a for a in w.legal_actions('P1') if a['parameters']['answer']=={'mode':'COMMON_NAME','name':'杀'}))
    assert all(w.locate(u)[0]=='DISCARD_PILE' for u in own[:2]+enemy[:2])
    w.step(skill(w,T,'P2'))
    assert all(a['parameters']['answer'].get('mode')!='COMMON_NAME' for a in w.legal_actions('P1'))
    w.step(w.legal_actions('P1')[0]);assert w.locate(enemy[-1])[0]=='DISCARD_PILE'
    assert not any(a['parameters'].get('skill')==T for a in w.legal_actions('P1'))
    assert w.digest()==w.replay().digest()

def test_hupo_allows_empty_own_hand_and_does_not_delete_target_equipment():
    w=game(LINEUP);uid=give(w,'桃','P2');gear=give(w,'古锭刀','P2');w.command('equip',player='P2',uid=gear)
    w.step(skill(w,T,'P2'));w.step(w.legal_actions('P1')[0])
    assert w.locate(uid)[0]=='DISCARD_PILE' and w.locate(gear)[0]=='EQUIPMENT'

def test_yingrui_draw_end_is_persistent_public_resource():
    w=play_resource_game()
    assert w.players['P1'].character.marks['谋略值']==4
    assert w.observe('P2')['players']['P1']['marks']['谋略值']==4
    w.command('end_phase');w._last_phase=5;w.command('end_turn')
    assert w.players['P1'].character.marks['谋略值']==4

def test_yingrui_uses_actual_fatal_damage_cause_not_recent_damage_guess():
    w=play_resource_game();w.players['P2'].hp=1
    w.command('damage',source='P1',target='P2',amount=1)
    w.command('resolve_dying',player='P2',rescue_exhausted=True)
    assert w.players['P1'].character.marks['谋略值']==8
    event=next(e for e in w.events if e.event_type=='DEATH')
    assert event.source=='P1' and event.payload['killer']=='P1'
    w=play_resource_game();w.players['P2'].hp=1
    w.command('lose_hp',target='P2',amount=1,source='P1')
    w.command('resolve_dying',player='P2',rescue_exhausted=True)
    assert w.players['P1'].character.marks['谋略值']==4

def test_fenli_two_same_color_discards_then_optional_fire_and_once_quota():
    w=play_resource_game();cards=[give(w,'杀','P2',suit='heart'),give(w,'杀','P3',suit='heart')]
    w.command('activate_skill',player='P1',skill=F,target=['P2','P3'],skill_choices={'P1:'+F:[*cards,True]})
    assert w.players['P2'].hp==3 and w.players['P3'].hp==3
    assert w.players['P1'].character.marks['谋略值']==0
    assert all(w.locate(u)[0]=='DISCARD_PILE' for u in cards)
    assert not any(a['parameters'].get('skill')==F for a in w.legal_actions('P1'))
    assert w.digest()==w.replay().digest()

@pytest.mark.parametrize('accept',[False,True])
def test_fenli_different_colors_do_not_offer_or_charge_second_cost(accept):
    w=play_resource_game();cards=[give(w,'杀','P2',suit='heart'),give(w,'杀','P3',suit='spade')]
    w.command('activate_skill',player='P1',skill=F,target=['P2','P3'],skill_choices={'P1:'+F:[*cards,accept]})
    assert w.players['P2'].hp==4 and w.players['P3'].hp==4
    assert w.players['P1'].character.marks['谋略值']==2

def test_fenli_can_decline_fire_and_accept_one_target_but_reject_nonadjacent():
    w=play_resource_game();cards=[give(w,'杀','P2',suit='heart'),give(w,'杀','P3',suit='heart')]
    w.command('activate_skill',player='P1',skill=F,target=['P2','P3'],skill_choices={'P1:'+F:[*cards,False]})
    assert w.players['P2'].hp==4 and w.players['P1'].character.marks['谋略值']==2
    w=play_resource_game();card=give(w,'杀','P2')
    w.command('activate_skill',player='P1',skill=F,target=['P2'],skill_choices={'P1:'+F:[card]})
    assert w.players['P1'].character.marks['谋略值']==2
    w=play_resource_game();give(w,'杀','P2');give(w,'杀','P4')
    with pytest.raises(RuleError):w.command('activate_skill',player='P1',skill=F,target=['P2','P4'])

def test_fenli_hidden_hand_selection_stays_opaque_until_discard():
    w=play_resource_game();hidden=give(w,'杀','P2');give(w,'杀','P3')
    w.step(skill(w,F,['P2','P3']))
    assert w._agent_pending['kind']=='select_skill_card'
    assert hidden not in json.dumps(w.observe('P1'),ensure_ascii=False)
    assert all(isinstance(a['parameters']['answer'],dict) and 'hidden_hand' in a['parameters']['answer'] for a in w.legal_actions('P1'))

def test_fenli_resumes_second_damage_after_first_target_dying_and_credits_both():
    w=play_resource_game();cards=[give(w,'杀','P2',suit='heart'),give(w,'杀','P3',suit='heart')]
    w.players['P2'].hp=w.players['P3'].hp=1
    top=next(u for u in w.zones[('DRAW_PILE',None,None)] if w.cards[u].printed_name=='闪')
    w.command('move_cards',uids=[top],zone='DRAW_PILE',top=True)
    w.command('activate_skill',player='P1',skill=F,target=['P2','P3'],skill_choices={'P1:'+F:[*cards,True]})
    assert w.resolution_stack and w.players['P3'].hp==1 and w.pending_skills
    settle(w)
    assert not w.players['P2'].alive and not w.players['P3'].alive
    assert w.match_state['ended'] and w.match_state['winner']==w.players['P1'].team
    assert w.players['P1'].character.marks['谋略值']==8

def test_fenli_committed_second_damage_continues_after_source_dies():
    w=play_resource_game();cards=[give(w,'杀','P1',suit='heart'),give(w,'杀','P2',suit='heart')]
    w.players['P1'].hp=1
    w.command('activate_skill',player='P1',skill=F,target=['P1','P2'],skill_choices={'P1:'+F:[*cards,True]})
    assert w.resolution_stack and w.players['P2'].hp==4
    settle(w)
    assert not w.players['P1'].alive and w.players['P2'].hp==3
    assert not w.pending_skills and not w.resolution_stack
