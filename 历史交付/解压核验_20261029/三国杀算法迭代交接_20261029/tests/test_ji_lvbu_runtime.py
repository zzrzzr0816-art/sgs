"""Executable skill regression using only Ji-series players."""
import pytest
from test_agent_api import game,give
from world_model import RuleError

ROLE='极/武/极吕布'
LINEUP=[ROLE,'极/武/极孙尚香',ROLE,'极/武/极孙尚香']
SID='ji.吕布.skill_2'

def test_xiaohu_pays_hand_card_gains_real_slash_once_per_play_phase():
    w=game(LINEUP);cost=give(w,'闪');before=set(w.cards_in('P1','手牌'))
    act=next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')==SID)
    w.step(act)
    assert w.locate(cost)[0]=='DISCARD_PILE'
    gained=set(w.cards_in('P1','手牌'))-(before-{cost})
    assert len(gained)==1 and w.cards[next(iter(gained))].printed_name=='杀'
    give(w,'闪')
    assert not any(a['parameters'].get('skill')==SID for a in w.legal_actions('P1'))
    assert w.digest()==w.replay().digest()

def test_xiaohu_never_uses_equipped_cost_and_deck_empty_does_not_invent_card():
    w=game(LINEUP);gear=give(w,'八卦阵');w.command('equip',player='P1',uid=gear)
    with pytest.raises(RuleError):w.command('activate_skill',player='P1',skill=SID,cards=[gear])
    cost=give(w,'闪')
    slashes=[u for u in w.zones[('DRAW_PILE',None,None)] if w.cards[u].printed_name=='杀']
    w.command('move_cards',uids=slashes,zone='DISCARD_PILE')
    w.command('activate_skill',player='P1',skill=SID,cards=[cost])
    assert w.cards_in('P1','手牌')==[]

def test_xiaohu_multi_target_slash_settles_both_and_checks_each_range():
    w=game(LINEUP);slash=give(w,'杀')
    acts=w.legal_actions('P1')
    assert any(a['parameters'].get('uid')==slash and a['parameters'].get('targets')==['P2','P4'] for a in acts)
    w.command('use_card',player='P1',uid=slash,targets=['P2','P4'])
    assert w.response_windows[-1].remaining_required==2
    w.command('respond',window_id=w.response_windows[-1].window_id)
    assert w.players['P2'].hp==3 and w.response_windows[-1].responder=='P4'
    w.command('respond',window_id=w.response_windows[-1].window_id)
    assert w.players['P4'].hp==3 and not w.pending_uses
    w=game(LINEUP);slash=give(w,'杀')
    for targets in (['P2','P3'],['P2','P2'],[],['P1'],['P2','P3','P4']):
        with pytest.raises(RuleError):w.command('use_card',player='P1',uid=slash,targets=targets)

def test_disabled_xiaohu_removes_extra_target_permission():
    w=game(LINEUP);slash=give(w,'杀')
    w.players['P1'].character.disabled_skills.append(SID)
    with pytest.raises(RuleError):w.command('use_card',player='P1',uid=slash,targets=['P2','P4'])

def test_wushuang_two_dodges_and_one_slash_quota_despite_two_targets():
    w=game(LINEUP);slash=give(w,'杀');dodges=[give(w,'闪','P2') for _ in range(2)]
    w.command('use_card',player='P1',uid=slash,targets=['P2','P4'])
    for uid in dodges:w.command('respond',window_id=w.response_windows[-1].window_id,uid=uid)
    assert w.players['P2'].hp==4
    w.command('respond',window_id=w.response_windows[-1].window_id)
    assert w.players['P4'].hp==3
    assert w.usage_counter[('P1','slash','phase',w.phase_state['number'])]==1

def test_derived_card_needs_covers_cost_payoff_and_double_response():
    w=game(LINEUP);skills=w.templates[ROLE]['skills']
    assert len(skills)==2 and all(s['status']=='EXECUTABLE' for s in skills)
    needs=skills[1]['card_needs']['requirements']
    assert any(r['role']=='ACTIVE_SELECTION' and r['selector']['zones']==['HAND'] for r in needs)
    assert any(r.get('resource_direction')=='DECK_GAIN_NOT_HAND_COST' for r in needs)

def test_wushuang_duel_requires_opponent_two_and_owner_one():
    from test_agent_api import null_passes
    w=game(LINEUP);duel=give(w,'决斗');theirs=[give(w,'杀','P2') for _ in range(2)];mine=give(w,'杀')
    w.command('use_card',player='P1',uid=duel,targets=['P2']);null_passes(w)
    assert w.response_windows[-1].remaining_required==2
    for uid in theirs:w.command('respond',window_id=w.response_windows[-1].window_id,uid=uid)
    assert w.response_windows[-1].responder=='P1' and w.response_windows[-1].remaining_required==1
    w.command('respond',window_id=w.response_windows[-1].window_id,uid=mine)
    assert w.response_windows[-1].responder=='P2' and w.response_windows[-1].remaining_required==2
    w.command('respond',window_id=w.response_windows[-1].window_id)
    assert w.players['P2'].hp==3
