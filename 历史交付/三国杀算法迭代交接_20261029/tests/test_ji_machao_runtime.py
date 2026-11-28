"""Ma Chao normal skill suppression, target distance, finish-stage use."""
from test_ji_resource_rhythm_runtime import game
from test_agent_api import give
from test_ji_guanyu_runtime import answer
from test_ji_sunshangxiang_runtime import settle
from decision_engine.play_policy import choose_action

M='极/武/极马超';Q='ji.马超.skill_1';Z='ji.马超.skill_2'
LINEUP=[M,'极/武/极吕布','极/武/极张飞','极/智/极周瑜']
def attack(w):
    uid=give(w,'杀');w.step(next(a for a in w.legal_actions('P1') if a['parameters'].get('uid')==uid and a['parameters'].get('targets')==['P2']))
    answer(w,'P1',{'activate':True})

def test_no_mount_target_distance_is_one_but_either_mount_removes_override():
    w=game(LINEUP);assert w.distance('P1','P3')==1
    mount=give(w,'赤兔','P3');w.command('equip',player='P3',uid=mount)
    assert w.distance('P1','P3')==2
    w.players['P1'].character.disabled_skills.append(Z)
    assert w.distance('P1','P3')==2

def test_target_can_discard_all_equipment_then_still_dodge():
    w=game(LINEUP);gear=give(w,'青釭剑','P2');w.command('equip',player='P2',uid=gear);dodge=give(w,'闪','P2')
    attack(w);answer(w,'P2','DISCARD_EQUIPMENT')
    assert w.locate(gear)[0]=='DISCARD_PILE'
    w.step(next(a for a in w.legal_actions('P2') if a['type']=='RESPOND' and a['parameters'].get('uid')==dodge));settle(w)
    assert w.players['P2'].hp==4
    assert w.standard_runtime.enabled(w,'P2','ji.吕布.skill_2')

def test_suppression_blocks_this_response_and_normal_skill_but_preserves_locked_and_expires():
    w=game(LINEUP);dodge=give(w,'闪','P2');attack(w)
    assert [a['parameters']['answer'] for a in w.legal_actions('P2')]==['DISABLE']
    answer(w,'P2','DISABLE');settle(w)
    assert w.players['P2'].hp==3 and w.locate(dodge)[1]=='P2'
    assert w.standard_runtime.enabled(w,'P2','ji.吕布.skill_1')  # 无双 is locked.
    assert not w.standard_runtime.enabled(w,'P2','ji.吕布.skill_2')
    assert 'ji.吕布.skill_2' in w.observe('P1')['players']['P2']['disabled_skills']
    w.command('end_phase');w.command('end_turn')
    assert w.standard_runtime.enabled(w,'P2','ji.吕布.skill_2')
    assert w.digest()==w.replay().digest()

def test_finish_stage_slash_is_authorized_and_does_not_share_play_phase_slash_quota():
    w=game(LINEUP);attack(w);answer(w,'P2','DISABLE');settle(w)
    w.command('end_phase')
    for _ in range(3):
        if w._agent_pending:break
        w.step(next(a for a in w.legal_actions('P1') if a['type']=='ADVANCE_PHASE'))
    assert w._agent_pending and w._agent_pending['skill']==Z
    answer(w,'P1',{'activate':True,'target':'P2'})
    answer(w,'P1',{'activate':True});answer(w,'P2','DISABLE');settle(w)
    assert w.players['P2'].hp==2 and w.phase_state['phase']=='FINISH'
    assert w.digest()==w.replay().digest()

def test_out_of_range_mounted_role_prevents_finish_trigger():
    w=game(LINEUP);horse=give(w,'赤兔','P3');w.command('equip',player='P3',uid=horse)
    w.command('end_phase');w.command('start_phase',phase='FINISH')
    assert not w._agent_pending

def test_policy_accepts_enemy_qipao_trigger_instead_of_leaving_effect_unassessed():
    w=game(LINEUP);uid=give(w,'杀');give(w,'闪','P2')
    w.step(next(a for a in w.legal_actions('P1') if a['parameters'].get('uid')==uid and a['parameters'].get('targets')==['P2']))
    chosen,_=choose_action(w.observe('P1'),w.legal_actions('P1'))
    assert chosen['parameters']['answer']=={'activate':True}
