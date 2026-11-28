"""Live source-backed history, rhythm, resource and window semantics."""
import pytest
from test_ji_resource_rhythm_runtime import game,ZF,ZY
from test_agent_api import give,null_passes
from world_model import RuleError
from world_model.history_conversion_mechanisms import last,categories

G='极/智/极郭嘉';C='极/才/极蔡文姬';GS='ji.郭嘉.skill_1';CB='ji.蔡文姬.skill_1';CS='ji.蔡文姬.skill_2'

def take(w,name=None,rank=None,pid='P1'):
    uid=next(u for u,c in w.cards.items() if w.locate(u)[0]=='DRAW_PILE' and
        (name is None or c.printed_name==name) and (rank is None or c.printed_rank==rank))
    w.command('move_cards',uids=[uid],zone='HAND',owner=pid);return uid

def use(w,uid,targets=None):
    w.step(next(a for a in w.legal_actions('P1') if a['type']=='USE_CARD' and a['parameters'].get('uid')==uid and
        (targets is None or a['parameters'].get('targets')==targets)))
    null_passes(w)

def test_resource_starts_three_and_last_used_basic_can_be_reused_once_turn():
    w=game([G,C,ZF,ZY]);assert w.players['P1'].character.marks['谋略值']==3
    wine=give(w,'酒');material=give(w,'杀');use(w,wine)
    w.command('lose_hp',target='P1',amount=2);peach=give(w,'桃');use(w,peach)
    choices=[a for a in w.legal_actions('P1') if a['type']=='USE_SKILL_CARD']
    assert choices and {a['parameters']['name'] for a in choices}=={'桃'}
    w.step(next(a for a in choices if a['parameters']['cards']==[material]))
    assert w.players['P1'].character.marks['谋略值']==2 and w.players['P1'].hp==3
    assert not any(a['type']=='USE_SKILL_CARD' for a in w.legal_actions('P1'))
    assert w.digest()==w.replay().digest()

def test_no_prior_card_or_resource_cannot_transform_and_cost_not_lost_on_invalid_command():
    w=game([G,C,ZF,ZY]);m=give(w,'杀');before=w.digest()
    with pytest.raises(RuleError):w.command('use_skill_card',player='P1',skill=GS,cards=[m],name='无中生有',targets=['P1'])
    assert w.digest()==before

def test_dingce_counts_normalized_categories_in_this_turn_at_every_turn_end():
    w=game([G,C,ZF,ZY]);wine=give(w,'酒');gear=give(w,'青釭剑');armor=give(w,'八卦阵')
    use(w,wine);use(w,gear);use(w,armor)
    assert categories(w,'P1')=={'基本牌','装备牌'}
    w.command('end_phase');w.command('end_turn');assert w.players['P1'].character.marks['谋略值']==5
    w.command('start_turn',player='P2');w.command('end_turn')
    assert w.players['P1'].character.marks['谋略值']==5

def test_ping_higher_rank_material_can_be_normal_trick_not_basic_or_delayed():
    w=game([C,G,ZF,ZY]);wine=take(w,'酒',3);high=take(w,rank=12);low=take(w,rank=2);use(w,wine)
    choices=[a for a in w.legal_actions('P1') if a['type']=='USE_SKILL_CARD']
    assert choices and any(a['parameters']['name']=='无中生有' for a in choices)
    assert all(a['parameters']['cards']!=[low] for a in choices)
    assert not any(a['parameters']['name'] in ('杀','桃','酒','乐不思蜀','兵粮寸断','闪电') for a in choices)
    chosen=next(a for a in choices if a['parameters']['name']=='无中生有' and a['parameters']['cards']==[high])
    w.step(chosen);null_passes(w)
    assert last(w,'P1','MATCH')['rank'] is None  # Rank is not invented from a conversion carrier.
    assert not any(a['type']=='USE_SKILL_CARD' for a in w.legal_actions('P1'))

def test_equal_rank_use_flips_and_resets_turn_quota_but_different_rank_does_not():
    w=game([C,G,ZF,ZY]);wine=take(w,'酒',3);trick=take(w,'过河拆桥',3);low=take(w,rank=2);give(w,'杀','P2')
    use(w,wine);w.usage_counter[('P1',CB,'turn',w.turn_state['number'])]=1
    use(w,trick,['P2'])
    if w._agent_pending or w.pending_uses:
        for pid in w.players:
            acts=[a for a in w.legal_actions(pid) if a['type']=='SELECT_CARD']
            if acts:w.step(acts[0]);break
    assert w.players['P1'].character.skill_state[CB]['rhythm']=='ZE'
    assert ('P1',CB,'turn',w.turn_state['number']) not in w.usage_counter
    assert any(a['type']=='USE_SKILL_CARD' and a['parameters']['cards']==[low] and a['parameters']['name']=='杀' for a in w.legal_actions('P1'))

def test_sifu_each_mode_once_and_only_select_corresponding_used_ranks():
    w=game([C,G,ZF,ZY]);wine=take(w,'酒',3);use(w,wine)
    actions=[a for a in w.legal_actions('P1') if a['parameters'].get('skill')==CS]
    assert {a['parameters']['reward']['rank'] for a in actions if a['parameters']['reward']['mode']=='USED'}=={3}
    assert all(a['parameters']['reward']['rank']!=3 for a in actions if a['parameters']['reward']['mode']=='UNUSED')
    w.step(next(a for a in actions if a['parameters']['reward']=={'mode':'USED','rank':3}))
    assert not any(a['parameters'].get('skill')==CS and a['parameters']['reward']['mode']=='USED' for a in w.legal_actions('P1'))
    w.step(next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')==CS))
    assert not any(a['parameters'].get('skill')==CS for a in w.legal_actions('P1'))
    assert w.digest()==w.replay().digest()

def test_guojia_can_repeat_a_real_dodge_use_outside_own_turn_but_not_slash_play():
    w=game([G,C,ZF,ZY]);dodge=give(w,'闪');material=give(w,'桃')
    w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P2');w.command('start_phase',phase='PLAY')
    crossbow=give(w,'诸葛连弩','P2');w.command('equip',player='P2',uid=crossbow)
    slash=give(w,'杀','P2')
    w.step(next(a for a in w.legal_actions('P2') if a['parameters'].get('uid')==slash and a['parameters'].get('targets')==['P1']))
    w.step(next(a for a in w.legal_actions('P1') if a['type']=='RESPOND' and a['parameters'].get('uid')==dodge))
    slash=give(w,'杀','P2')
    w.step(next(a for a in w.legal_actions('P2') if a['parameters'].get('uid')==slash and a['parameters'].get('targets')==['P1']))
    converted=next(a for a in w.legal_actions('P1') if a['type']=='USE_SKILL_CARD' and a['parameters']['cards']==[material])
    assert converted['parameters']['name']=='闪';w.step(converted)
    assert w.players['P1'].hp==3 and w.players['P1'].character.marks['谋略值']==2
    duel=give(w,'决斗','P2');w.step(next(a for a in w.legal_actions('P2') if a['parameters'].get('uid')==duel and a['parameters'].get('targets')==['P1']))
    null_passes(w)
    assert not any(a['type']=='USE_SKILL_CARD' for a in w.legal_actions('P1'))
    assert w.digest()==w.replay().digest()

def test_two_startup_skill_owners_are_processed_in_explicit_logged_initial_order():
    from world_model import GameWorld
    w=GameWorld([G,'极/智/极陆逊',C,ZY],seed=30)
    w.step(w.legal_actions('P1')[0])
    assert w._agent_pending['owner']=='P2'
    w.step(next(a for a in w.legal_actions('P2') if a['type']=='PASS'))
    assert w.match_state['started'] and w.players['P1'].character.marks['谋略值']==3
    start=next(e for e in w.events if e.event_type=='MATCH_START')
    assert start.payload['trigger_order']==['P1','P2','P3','P4']
    assert w.digest()==w.replay().digest()
