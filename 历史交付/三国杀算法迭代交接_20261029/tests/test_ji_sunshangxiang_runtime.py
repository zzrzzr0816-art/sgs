import json
import pytest
from test_agent_api import game,give
from world_model import RuleError
from world_model.active_mechanisms import round_budget,category
from decision_engine.play_policy import choose_action

LINEUP=['极/武/极孙尚香','标/主/孙权','标/虎/张飞','标/主/刘备']
SID='ji.孙尚香.skill_1'

def pick(w,uid,name='杀',target='P2'):
    return next(a for a in w.legal_actions('P1') if a['type']=='ACTIVATE_SKILL' and
        a['parameters']['skill']==SID and a['parameters']['cards']==[uid] and
        a['parameters']['reward']=={'name':name,'targets':[target]})

def settle(w,limit=60):
    for _ in range(limit):
        if not (w._agent_pending or w.pending_uses or w.pending_skills or w.pending_chains or w.resolution_stack):return
        for pid in w.seat_order:
            acts=w.legal_actions(pid)
            if acts:
                chosen=acts[0] if len(acts)==1 else choose_action(w.observe(pid),acts)[0]
                w.step(chosen);break
        else:raise AssertionError('pending without action')
    raise AssertionError('did not settle')

def test_fenwu_dodged_first_use_exhausts_initial_charge_until_own_actual_damage():
    w=game(['极/武/极孙尚香','极/武/极吕布','极/武/极张飞','极/智/极周瑜'])
    program=w.standard_runtime.installed[('P1',SID)]['program']
    first=give(w,'青釭剑');give(w,'八卦阵');dodge=give(w,'闪','P2')
    w.step(pick(w,first))
    w.step(next(a for a in w.legal_actions('P2') if a['type']=='RESPOND' and a['parameters'].get('uid')==dodge))
    settle(w)
    assert round_budget(w,'P1',SID,program)[1:]==(1,1)
    assert not any(a['parameters'].get('skill')==SID for a in w.legal_actions('P1'))
    w.command('lose_hp',target='P1',amount=1)
    w.command('damage',source='P3',target='P2',amount=1)
    assert round_budget(w,'P1',SID,program)[1:]==(1,1)
    w.command('damage',source='P2',target='P1',amount=1)
    assert round_budget(w,'P1',SID,program)[1:]==(1,2)
    assert any(a['parameters'].get('skill')==SID for a in w.legal_actions('P1'))

def test_compiled_role_has_both_skills_and_derived_external_resource_needs():
    w=game(LINEUP);ss=w.templates[LINEUP[0]]['skills']
    assert len(ss)==2 and all(s['status']=='EXECUTABLE' and s['card_needs'] for s in ss)
    assert any(r.get('external_resource_risk') for r in ss[0]['card_needs']['requirements'])

def test_own_equipment_cost_exempts_quota_and_bonus_is_after_first_resolution():
    w=game(LINEUP);a=give(w,'八卦阵');b=give(w,'古锭刀')
    w.step(pick(w,a));assert w.players['P2'].hp==4
    settle(w);assert w.players['P2'].hp==3
    assert w._numeric_rule('damage_received_bonus',0,'P2')==1
    w.step(pick(w,b));settle(w)
    assert w.players['P2'].hp==1
    assert w.usage_counter.get(('P1','slash','phase',w.phase_state['number']),0)==0
    assert w._numeric_rule('damage_received_bonus',0,'P2')==2

def test_external_material_consumes_normal_slash_quota_and_cannot_use_enemy_hand():
    w=game(LINEUP);gear=give(w,'八卦阵','P2');w.command('equip',player='P2',uid=gear)
    hidden=give(w,'古锭刀','P2');another=give(w,'青龙偃月刀','P3');w.command('equip',player='P3',uid=another)
    w.step(pick(w,gear));settle(w)
    actions=w.legal_actions('P1')
    assert not any(a['parameters'].get('cards')==[hidden] for a in actions)
    assert not any(a['parameters'].get('cards')==[another] and a['parameters'].get('reward',{}).get('name')=='杀' for a in actions)
    assert w.usage_counter[('P1','slash','phase',w.phase_state['number'])]==1

def test_non_equipment_cost_disables_only_until_turn_end():
    w=game(LINEUP);uid=give(w,'闪');give(w,'八卦阵')
    w.step(pick(w,uid));settle(w)
    assert w.read_mark('P1',SID,'inactive')==1
    assert not any(a['parameters'].get('skill')==SID for a in w.legal_actions('P1'))
    w.command('end_phase');w._last_phase=5;w.command('end_turn')
    assert not w.read_mark('P1',SID,'inactive') and not w.modifiers

def test_wine_using_own_cost_does_not_take_normal_wine_slot_but_marks_self():
    w=game(LINEUP);a=give(w,'八卦阵');w.step(pick(w,a,'酒','P1'));settle(w)
    assert w._numeric_rule('damage_received_bonus',0,'P1')==1
    wine=give(w,'酒')
    assert any(a['type']=='USE_CARD' and a['parameters'].get('uid')==wine for a in w.legal_actions('P1'))

def test_fenwu_is_round_damage_plus_one_capped_at_five_and_extra_turn_not_reset():
    w=game(LINEUP);program=w.standard_runtime.installed[('P1',SID)]['program']
    assert round_budget(w,'P1',SID,program)[2]==1
    w.command('damage',source='P1',target='P2',amount=1)
    assert round_budget(w,'P1',SID,program)[2]==2
    w.command('damage',source='P2',target='P1',amount=1)
    assert round_budget(w,'P1',SID,program)[2]==3
    w.command('damage',source='P1',target='P3',amount=2)
    assert round_budget(w,'P1',SID,program)[2]==5
    number=round_budget(w,'P1',SID,program)[0]
    w.usage_counter[('P1',SID,'round',number)]=2
    w.command('end_phase');w._last_phase=5;w.command('end_turn');w.command('start_turn',player='P1',extra=True)
    assert round_budget(w,'P1',SID,program)==(number,2,5)

def test_jiaohao_both_commit_privately_then_discard_and_gain_nonbasic():
    w=game(LINEUP);own=give(w,'杀');enemy=give(w,'闪','P2');trick=give(w,'过河拆桥','P2');equip=give(w,'古锭刀','P2')
    a=next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')=='ji.孙尚香.skill_2' and a['parameters'].get('target')=='P2')
    w.step(a);assert w._agent_pending['owner']=='P1'
    choice=next(a for a in w.legal_actions('P1') if a['parameters']['answer']==own);w.step(choice)
    assert w._agent_pending['owner']=='P2'
    assert own not in json.dumps(w.observe('P2'),ensure_ascii=False)
    w.step(next(a for a in w.legal_actions('P2') if a['parameters']['answer']==enemy));settle(w)
    assert w.locate(trick)[1]=='P1' and w.locate(equip)[1]=='P1' and w.locate(enemy)[1]=='P2'
    assert not any(a['parameters'].get('skill')=='ji.孙尚香.skill_2' for a in w.legal_actions('P1'))

def test_jiaohao_repeats_with_distinct_cards_and_category_uses_equipment_family():
    w=game(LINEUP);mine=[give(w,'古锭刀'),give(w,'杀')];theirs=[give(w,'过河拆桥','P2'),give(w,'闪','P2'),give(w,'酒','P2')]
    a=next(a for a in w.legal_actions('P1') if a['parameters'].get('skill')=='ji.孙尚香.skill_2' and a['parameters'].get('target')=='P2');w.step(a)
    for pid,uid in [('P1',mine[0]),('P2',theirs[0]),('P1',mine[1]),('P2',theirs[1])]:
        w.step(next(a for a in w.legal_actions(pid) if a['parameters']['answer']==uid))
    assert w.locate(theirs[2])[0]=='DISCARD_PILE'
    assert category(w,mine[0],'P1')=='装备牌'


def test_quota_cap_five_and_next_normal_round_starts_fresh():
    w=game(LINEUP);w.players['P2'].hp=w.players['P2'].max_hp=50
    names=['古锭刀','青龙偃月刀','八卦阵','仁王盾','赤兔','绝影']
    cards=[give(w,n) for n in names]
    for uid in cards[:5]:w.step(pick(w,uid));settle(w)
    assert w.players['P2'].hp==35
    assert not any(a['parameters'].get('skill')==SID for a in w.legal_actions('P1'))
    w.command('end_phase');w._last_phase=5;w.command('end_turn');w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY')
    program=w.standard_runtime.installed[('P1',SID)]['program']
    assert round_budget(w,'P1',SID,program)[1:]==(0,1)


def test_external_resource_pressure_is_conditional_on_skill_and_remaining_quota():
    from decision_engine.field_conversion_pressure import pressure_value
    from world_model.active_mechanisms import round_info
    w=game(['标/虎/张飞','极/武/极孙尚香','标/主/孙权','标/主/刘备'])
    give(w,'闪','P2');w.command('damage',source='P1',target='P2',amount=1)
    before=pressure_value(w,0);uid=give(w,'赤兔');w.command('equip',player='P1',uid=uid)
    exposed=pressure_value(w,0);assert exposed<before
    w.players['P2'].character.disabled_skills.append(SID)
    assert pressure_value(w,0)==0
    w.players['P2'].character.disabled_skills.clear()
    number,_=round_info(w);w.usage_counter[('P2',SID,'round',number)]=5
    assert pressure_value(w,0)==0


def test_same_equipment_is_withheld_when_it_funds_enemy_but_used_if_skill_disabled():
    from decision_engine.joint_search_policy import JointSearchPolicy
    for disabled in (False,True):
        w=game(['标/虎/张飞','极/武/极孙尚香','标/主/孙权','标/主/刘备'])
        give(w,'闪','P2');uid=give(w,'赤兔')
        w.players['P1'].hp=1;give(w,'酒');give(w,'闪')
        if disabled:w.players['P2'].character.disabled_skills.append(SID)
        actions=[a for a in w.legal_actions('P1') if a['type']=='END_PLAY_PHASE' or
                 a['type']=='USE_CARD' and a['parameters'].get('uid')==uid]
        selected,report=JointSearchPolicy(decision_ms=3000,samples=1).choose(w,'P1',actions)
        assert report['completed_depth']==2
        assert selected['type']==('USE_CARD' if disabled else 'END_PLAY_PHASE')
