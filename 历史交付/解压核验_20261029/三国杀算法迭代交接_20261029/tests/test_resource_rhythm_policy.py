"""Source-based skill choices and observed two-game discard counterexample."""
from test_ji_resource_rhythm_runtime import game,act,LU,XQ,ZF,ZY,W,T
from test_agent_api import give
from world_model import GameWorld
from world_model.advanced_mechanisms import resource_add
from decision_engine.play_policy import choose_action

def test_startup_cost_prefers_one_discard_that_actually_matches_hand_not_two_resource_hoard():
    w=GameWorld([LU,XQ,ZF,ZY],seed=29);w.step(w.legal_actions('P1')[0])
    chosen,report=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert len(chosen['parameters']['answer']['cards'])==1
    w.step(chosen)
    assert w.players['P1'].character.marks['谋略值']==3
    assert len(w.cards_in('P1','手牌'))==5

def test_mutual_discard_preserves_last_dodge_when_other_non_rescue_material_exists():
    w=game();dodge=give(w,'闪');slash=give(w,'杀');give(w,'桃');give(w,'桃');give(w,'雷杀')
    give(w,'决斗','P2');give(w,'乐不思蜀','P2');resource_add(w,'P1','谋略值',5,'test')
    w.step(act(w,W,'P2','DISCARD'))
    chosen,packet=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert chosen['parameters']['answer']!=dodge
    assert chosen['parameters']['answer'] not in [c['uid'] for c in w.observe('P1')['players']['P1']['hand'] if c['name']=='桃']
    assert w.cards[chosen['parameters']['answer']].printed_name in ('杀','雷杀')

def test_only_dodge_is_still_legal_for_mandatory_discard_not_a_hard_ban():
    w=game();dodge=give(w,'闪');give(w,'杀','P2');resource_add(w,'P1','谋略值',3,'test')
    w.step(act(w,W,'P2','DISCARD'))
    chosen,_=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert chosen['parameters']['answer']==dodge

def test_more_resource_can_remove_damage_targets_instead_of_always_improving_skill():
    w=game();give(w,'杀');give(w,'杀','P2');give(w,'杀','P2')
    assert act(w,W,'P2','DAMAGE')
    resource_add(w,'P1','谋略值',3,'test')
    assert not any(a['parameters'].get('reward')=={'mode':'DAMAGE'} and a['parameters'].get('target')=='P2' for a in w.legal_actions('P1'))

def test_gift_to_enemy_preserves_rescue_when_other_material_can_fulfil_same_skill():
    w=game([XQ,LU,ZF,ZY]);peach=give(w,'桃');weapon=give(w,'青釭剑');give(w,'杀','P2')
    # Initial PING target must choose their card; use a basic card to change to ZE.
    wine=give(w,'酒');w.step(next(a for a in w.legal_actions('P1') if a['parameters'].get('uid')==wine))
    w.step(act(w,T,'P2'))
    chosen,_=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert chosen['parameters']['answer']==weapon and chosen['parameters']['answer']!=peach

def test_rank_gain_is_valued_instead_of_ending_with_a_free_unused_mode():
    w=game(['极/才/极蔡文姬',LU,ZF,ZY])
    chosen,_=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert chosen['type']=='ACTIVATE_SKILL' and chosen['parameters']['skill']=='ji.蔡文姬.skill_2'
    assert chosen['parameters']['reward']['mode']=='UNUSED'
    w.step(chosen)
    assert not any(a['parameters'].get('skill')=='ji.蔡文姬.skill_2' and a['parameters']['reward']['mode']=='UNUSED' for a in w.legal_actions('P1'))
