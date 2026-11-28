"""Concrete two-game counterexamples, with conditional rather than fixed rules."""
from copy import deepcopy
from test_agent_api import game,give,null_passes
from decision_engine.play_policy import choose_action
from decision_engine.joint_search_policy import JointSearchPolicy
from decision_engine.advanced_decisions import known_hand

LINEUP=['极/武/极吕布','极/武/极孙尚香','极/智/极周瑜','极/武/极张飞']


def test_unused_equipment_is_withheld_only_while_hostile_field_conversion_is_enabled():
    w=game([LINEUP[2],LINEUP[1],LINEUP[0],LINEUP[3]]);gear=give(w,'八卦阵')
    chosen,report=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert chosen['type']=='END_PLAY_PHASE'
    equip=next(r for r in report['candidates'] if r['facts']['selected_name']=='八卦阵')
    assert any(t['kind']=='HOSTILE_FIELD_MATERIAL_OPPORTUNITY' for t in equip['terms'])
    w.players['P2'].character.disabled_skills.append('ji.孙尚香.skill_1')
    chosen,_=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert chosen['parameters'].get('uid')==gear


def test_weapon_that_unlocks_immediate_attack_can_outweigh_future_field_risk():
    w=game(LINEUP);mount=give(w,'爪黄飞电','P2');w.command('equip',player='P2',uid=mount)
    w.players['P2'].hp=1;give(w,'闪','P2');give(w,'杀');weapon=give(w,'青釭剑')
    chosen,_=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert chosen['parameters'].get('uid')==weapon
    w.step(chosen)
    assert any(a['type']=='USE_CARD' and a['parameters'].get('targets')==['P2'] for a in w.legal_actions('P1'))


def test_remove_defensive_mount_then_attack_route_is_valued_and_revalidated():
    w=game(LINEUP);mount=give(w,'爪黄飞电','P2');w.command('equip',player='P2',uid=mount)
    w.players['P2'].hp=1;give(w,'闪','P2');slash=give(w,'杀');trick=give(w,'过河拆桥')
    before=w.legal_actions('P1')
    assert not any(a['parameters'].get('uid')==slash and a['parameters'].get('targets')==['P2'] for a in before)
    chosen,report=choose_action(w.observe('P1'),before)
    assert chosen['parameters'].get('uid')==trick and chosen['parameters'].get('targets')==['P2']
    w.step(chosen);null_passes(w)
    chosen,_=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert chosen['parameters'].get('uid')==mount
    w.step(chosen)
    assert any(a['parameters'].get('uid')==slash and a['parameters'].get('targets')==['P2'] for a in w.legal_actions('P1'))


def test_known_revealed_card_survives_hidden_draw_then_public_loss_of_new_card():
    known={'uid':'known','name':'决斗'};new={'uid':'new','name':'杀'}
    obs={'players':{'P2':{'hand_count':1}},'public_history':[
        {'event_type':'CARD_REVEAL','data':{'hand_owner':'P2','full_hand':True,'cards':[known]}},
        {'event_type':'CARD_MOVE','data':{'to':['HAND','P2',None],'from_counts':[{'zone':'DRAW_PILE','owner':None,'count':1}],'card_count':1}},
        {'event_type':'CARD_MOVE','data':{'to':['DISCARD_PILE',None,None],'from_counts':[{'zone':'HAND','owner':'P2','count':1}],'cards':[new],'card_count':1}}]}
    assert known_hand(obs,'P2')==[known]
    hidden_loss=deepcopy(obs);hidden_loss['public_history'][-1]['data'].pop('cards')
    assert known_hand(hidden_loss,'P2') is None


def test_search_ends_on_equal_leaf_value_instead_of_repeated_zero_benefit_skill():
    lineup=['极/武/极孙尚香','极/智/极周瑜','极/武/极吕布','极/武/极张飞']
    w=game(lineup);w.players['P1'].hp=w.players['P4'].hp=1
    w.players['P1'].character.disabled_skills.append('ji.孙尚香.skill_1')
    give(w,'闪');give(w,'闪');give(w,'桃','P4')
    actions=w.legal_actions('P1')
    assert len(actions)==2
    chosen,report=JointSearchPolicy(decision_ms=1000).choose(w,'P1',actions)
    assert chosen['type']=='END_PLAY_PHASE' and report['completed_depth']==2


def test_public_next_damage_mark_is_visible_but_undeclared_marks_stay_private():
    w=game(['极/武/极张飞','极/智/极周瑜','极/武/极吕布','极/武/极孙尚香'])
    gear=give(w,'八卦阵');w.command('use_card',player='P1',uid=gear,targets=[])
    w.write_mark('P1','ji.张飞.skill_1','undeclared_private',5)
    marks=w.observe('P2')['skill_turn_marks']
    assert any(m['mark']=='next_damage_bonus' and m['value']==1 for m in marks)
    assert not any(m['mark']=='undeclared_private' for m in marks)
