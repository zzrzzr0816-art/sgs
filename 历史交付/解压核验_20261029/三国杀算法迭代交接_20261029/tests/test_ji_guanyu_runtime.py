"""Source-complete Guanyu, escalating materials and round damage budget."""
import pytest
from world_model import RuleError
from test_ji_resource_rhythm_runtime import game
from test_agent_api import give
from test_ji_sunshangxiang_runtime import settle
from world_model.active_mechanisms import round_budget

G='极/武/极关羽';LINEUP=[G,'极/武/极吕布','极/武/极张飞','极/智/极周瑜'];Y='ji.关羽.skill_1';W='ji.关羽.skill_2'
def select(w,sid,target='P2',cards=None):
    return next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')==sid and
        a['parameters'].get('target')==target and (cards is None or a['parameters'].get('cards')==cards))
def answer(w,pid,value=None):
    a=next(a for a in w.legal_actions(pid) if a['type']=='CHOOSE' and (value is None or a['parameters'].get('answer')==value));w.step(a);return a
def take(w,rank,pid='P1'):
    u=next(u for u,c in w.cards.items() if w.locate(u)[0]=='DRAW_PILE' and c.printed_rank==rank)
    w.command('move_cards',uids=[u],zone='HAND',owner=pid);return u

def test_yihan_hidden_selection_then_public_reveal_and_target_chooses_gift():
    w=game(LINEUP);uid=give(w,'桃','P2');w.step(select(w,Y))
    option=w.legal_actions('P1')[0];assert isinstance(option['parameters']['answer'],dict)
    assert 'hidden_hand' in option['parameters']['answer']
    w.step(option);assert w._agent_pending['owner']=='P2'
    assert any(e['event_type']=='CARD_REVEAL' and e['data'].get('hand_owner')=='P2' for e in w.observe('P1')['public_history'])
    answer(w,'P2','GIVE');assert w.locate(uid)[1]=='P1'
    assert not any(a['parameters'].get('skill')==Y for a in w.legal_actions('P1'))
    assert w.digest()==w.replay().digest()

def test_refusal_slash_bypasses_exhausted_normal_slash_quota_and_resumes():
    w=game(LINEUP);slash=give(w,'杀');give(w,'桃','P2')
    w.step(next(a for a in w.legal_actions('P1') if a['parameters'].get('uid')==slash and a['parameters'].get('targets')==['P2']));settle(w)
    assert w.usage_counter[('P1','slash','phase',w.phase_state['number'])]==1
    w.step(select(w,Y));answer(w,'P1');answer(w,'P2','SLASH');settle(w)
    assert w.players['P2'].hp==2
    assert w.usage_counter[('P1','slash','phase',w.phase_state['number'])]==1
    assert w.digest()==w.replay().digest()

def test_out_of_range_does_not_turn_no_quota_text_into_unlimited_distance():
    w=game(LINEUP);give(w,'桃','P3');w.step(select(w,Y,'P3'));answer(w,'P1')
    assert [a['parameters']['answer'] for a in w.legal_actions('P3')]==['GIVE']
    answer(w,'P3','GIVE')

def test_wuwei_exact_ranks_damage_and_growing_cost_with_round_limit():
    w=game(LINEUP);a=take(w,1);b=take(w,2);c=take(w,3);enemy=take(w,12,'P2')
    w.step(select(w,W,cards=[a]));answer(w,'P1');settle(w)
    assert w.locate(enemy)[0]=='DISCARD_PILE' and w.players['P2'].hp==3
    program=w.standard_runtime.installed[('P1',W)]['program']
    assert round_budget(w,'P1',W,program)[1:]==(1,2)
    take(w,1,'P2');take(w,2,'P2')
    assert not any(x['parameters'].get('skill')==W and len(x['parameters']['cards'])==1 for x in w.legal_actions('P1'))
    w.step(select(w,W,cards=[b,c]));answer(w,'P1');answer(w,'P1');settle(w)
    assert w.players['P2'].hp==3 and round_budget(w,'P1',W,program)[1:]==(2,2)
    assert not any(x['parameters'].get('skill')==W for x in w.legal_actions('P1'))
    assert w.digest()==w.replay().digest()

def test_equal_rank_damages_but_no_target_card_yields_no_damage_or_refund():
    w=game(LINEUP);a=take(w,3);take(w,3,'P2')
    w.step(select(w,W,cards=[a]));answer(w,'P1');settle(w)
    assert w.players['P2'].hp==3
    b=take(w,1);c=take(w,2);w.step(select(w,W,'P3',[b,c]));settle(w)
    assert w.players['P3'].hp==4
    assert round_budget(w,'P1',W,w.standard_runtime.installed[('P1',W)]['program'])[1:]==(2,2)

def test_wrong_cost_rolls_back_and_extra_turn_resets_phase_cost_not_round_budget():
    w=game(LINEUP);a=take(w,13);take(w,1,'P2');w.step(select(w,W,cards=[a]));answer(w,'P1');settle(w)
    b=take(w,1);c=take(w,2);before=w.digest()
    with pytest.raises(RuleError):w.command('activate_skill',player='P1',skill=W,cards=[b],target='P2')
    assert w.digest()==before
    w.command('damage',source='P2',target='P1',amount=1)
    w.command('end_phase');w.command('end_turn');w.command('start_turn',player='P1',extra=True);w.command('start_phase',phase='PLAY')
    assert select(w,W,'P2',[b])
    assert round_budget(w,'P1',W,w.standard_runtime.installed[('P1',W)]['program'])[1:]==(1,2)

def test_compiler_derives_cost_growth_and_conditional_materials_without_gift_command():
    w=game(LINEUP);skills=w.templates[G]['skills'];assert len(skills)==2
    assert all(s['card_needs']['semantics']=='DECISION_SUPPORT_NOT_LEGALITY_OR_GIFT_COMMAND' for s in skills)
    assert any(n['selector'].get('count',{}).get('increment')==1 for n in skills[1]['card_needs']['requirements'])

def test_visible_rank_selection_values_damage_threshold_instead_of_tying_all_equipment():
    from decision_engine.play_policy import choose_action
    w=game(LINEUP);material=take(w,12);low=give(w,'青釭剑','P2');high=give(w,'骅骝','P2')
    w.command('equip',player='P2',uid=low);w.command('equip',player='P2',uid=high)
    w.step(select(w,W,cards=[material]));chosen,packet=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert chosen['parameters']['answer']==high
    scores={a['parameters']['answer']:r['score'] for a,r in zip(w.legal_actions('P1'),packet['candidates'])}
    assert scores[high]>scores[low]

def test_hidden_rank_is_not_in_pending_observation_even_after_previous_hidden_selection():
    w=game(LINEUP);a=take(w,1);take(w,13,'P2');w.step(select(w,W,cards=[a]));answer(w,'P1');settle(w)
    b=take(w,2);c=take(w,3);take(w,12,'P2');take(w,13,'P2');w.step(select(w,W,cards=[b,c]));answer(w,'P1')
    data=w.observe('P1')['current_event']['data']
    assert data['selected_count']==1 and data['selected_hidden_count']==1 and data['selected_visible_rank_sum']==0
