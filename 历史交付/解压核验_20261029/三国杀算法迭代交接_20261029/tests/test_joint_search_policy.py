from test_agent_api import game,give
from decision_engine.joint_search_policy import JointSearchPolicy,value

def test_zero_budget_returns_current_legal_action_without_mutating_world():
    w=game();give(w,'杀');acts=w.legal_actions('P1');before=w.digest()
    action,report=JointSearchPolicy(decision_ms=0).choose(w,'P1',acts)
    assert action in acts and w.digest()==before
    assert not report['completed_round'] and report['mode']=='BASELINE_INCOMPLETE_SEARCH'

def test_terminal_dominates_nonterminal_and_damage_is_not_added_twice():
    w=game();v=value(w,0);w.command('lose_hp',target='P2',amount=1)
    assert value(w,0)>v
    w.match_state.update(ended=True,winner=0)
    assert value(w,0)==10000

def test_small_search_can_complete_and_choose_only_real_candidates():
    w=game();give(w,'杀');actions=[a for a in w.legal_actions('P1') if a['type']=='END_PLAY_PHASE']
    action,report=JointSearchPolicy(decision_ms=3000,samples=1).choose(w,'P1',actions)
    assert action in actions and report['completed_round']
    assert len(report['rankings'])==1


def test_free_empty_slot_equipment_beats_ending_with_it_in_hand():
    w=game();uid=give(w,'八卦阵')
    actions=[a for a in w.legal_actions('P1') if a['type']=='END_PLAY_PHASE' or
             a['type']=='USE_CARD' and a['parameters'].get('uid')==uid]
    assert len(actions)==2
    before=value(w,0)
    action,report=JointSearchPolicy(decision_ms=3000,samples=1).choose(w,'P1',actions)
    assert report['completed_round'] and action['type']=='USE_CARD'
    w.step(action)
    assert value(w,0)>before


def test_setup_candidates_survive_projection_term_replacement_and_end_is_kept():
    from decision_engine.play_policy import choose_action
    w=game(['标/虎/张飞','标/主/孙权','标/虎/赵云','标/主/刘备'])
    equip=give(w,'古锭刀');give(w,'诸葛连弩');give(w,'酒');give(w,'杀');give(w,'闪')
    actions=w.legal_actions('P1');obs=w.observe('P1')
    chosen,packet=choose_action(obs,actions)
    row=next(r for r in packet['candidates'] if r['facts'].get('selected_name')=='古锭刀')
    assert any(t['kind']=='EQUIPMENT_REPLACEMENT_AND_RECOVERY' for t in row['terms'])
    shortlist,_=JointSearchPolicy().shortlist(obs,actions,evaluated=(chosen,packet))
    assert len(shortlist)<=4 and chosen in shortlist
    assert any(a['type']=='END_PLAY_PHASE' for a in shortlist)
    assert any(a['type']=='USE_CARD' and a['parameters'].get('uid') in
               [c for c in w.cards_in('P1','手牌') if w.effective(c,'category','P1')=='武器'] for a in shortlist)


def test_unvalued_delayed_effect_does_not_become_a_false_reason_to_end():
    w=game();uid=give(w,'乐不思蜀');actions=w.legal_actions('P1')
    selected,report=JointSearchPolicy(decision_ms=3000,samples=1).choose(w,'P1',actions)
    assert selected['type']=='USE_CARD' and selected['parameters']['uid']==uid
    assert report['mode']=='BASELINE_UNVALUED_FUTURE_EFFECT'
    assert not report['completed_round']  # conditional heuristic, not solved judgment


def test_same_attack_can_be_good_or_bad_when_actual_victim_skill_changes():
    results=[]
    for disabled in (False,True):
        w=game(['标/虎/张飞','标/谋/郭嘉','标/虎/赵云','标/主/孙权'])
        uid=give(w,'杀');w.players['P1'].hp=w.players['P2'].hp=2
        if disabled:w.players['P2'].character.disabled_skills.append('standard.guo_jia.skill_2')
        actions=[a for a in w.legal_actions('P1') if a['type']=='END_PLAY_PHASE' or
                 a['type']=='USE_CARD' and a['parameters'].get('uid')==uid and a['parameters'].get('targets')==['P2']]
        selected,report=JointSearchPolicy(decision_ms=3000,samples=2).choose(w,'P1',actions)
        assert report['completed_round']
        results.append(selected['type'])
    assert results==['END_PLAY_PHASE','USE_CARD']


def test_attacking_chained_ally_can_win_without_sacrificing_that_ally():
    w=game(['标/虎/张飞','标/主/孙权','标/虎/赵云','标/主/刘备'])
    uid=give(w,'雷杀');w.players['P2'].alive=False;w.players['P2'].hp=0
    w.players['P3'].hp=1;w.players['P4'].hp=3
    armor=give(w,'八卦阵','P3');w.command('equip',player='P3',uid=armor)
    for pid in ('P3','P4'):w.command('set_chained',player=pid,value=True)
    actions=[a for a in w.legal_actions('P1') if a['type']=='END_PLAY_PHASE' or
             a['type']=='USE_CARD' and a['parameters'].get('uid')==uid]
    selected,report=JointSearchPolicy(decision_ms=3000,samples=2).choose(w,'P1',actions)
    assert report['completed_round']
    friendly=next(r for r in report['rankings'] if r['parameters'].get('targets')==['P4'])
    assert friendly['score']>9000  # the real runtime propagates lethal chain damage
    assert friendly['all_sample_terminal_win']


def test_equipment_can_be_more_useful_as_skill_material_than_equipped():
    w=game(['标/虎/张飞','标/主/孙权','标/虎/赵云','标/主/刘备'])
    give(w,'古锭刀');give(w,'闪')
    w.players['P2'].hp=1;w.players['P3'].alive=False;w.players['P3'].hp=0
    actions=w.legal_actions('P1')
    selected,report=JointSearchPolicy(decision_ms=3000,samples=2).choose(w,'P1',actions)
    assert report['completed_round']
    assert selected['type']=='USE_SKILL_CARD' and selected['parameters']['targets']==['P2']
    winner=next(r for r in report['rankings'] if r['action_id']==selected['action_id'])
    assert winner['all_sample_terminal_win']


def test_deeper_timeout_keeps_complete_shallow_comparison():
    from decision_engine.joint_search_policy import Interrupted
    class TimeoutOnDeepening(JointSearchPolicy):
        def continuation(self,worlds,team):raise Interrupted('test_deeper_timeout')
    w=game();give(w,'八卦阵');actions=w.legal_actions('P1');before=w.digest()
    selected,report=TimeoutOnDeepening(decision_ms=3000,samples=1).choose(w,'P1',actions)
    assert report['mode']=='SHARED_SAMPLE_ONE_ACTION_SEARCH'
    assert report['completed_round'] and report['completed_depth']==1
    assert len(report['rankings'])==report['searched_candidate_count']
    assert selected['type']=='USE_CARD' and w.digest()==before


def test_partial_shallow_round_does_not_bias_selection_to_first_root():
    from decision_engine.joint_search_policy import Interrupted
    from decision_engine.play_policy import choose_action
    class TimeoutMidRound(JointSearchPolicy):
        def apply(self,w,a):
            if self.nodes>=1:raise Interrupted('test_partial_root_round')
            return super().apply(w,a)
    w=game();give(w,'八卦阵');actions=w.legal_actions('P1')
    baseline=choose_action(w.observe('P1'),actions)[0]
    selected,report=TimeoutMidRound(decision_ms=3000,samples=1).choose(w,'P1',actions)
    assert selected==baseline and report['completed_depth']==0
    assert not report['completed_round'] and report['rankings']==[]


def test_shallow_timeout_does_not_break_a_wine_then_attack_plan():
    from decision_engine.joint_search_policy import Interrupted
    from decision_engine.play_policy import choose_action
    class ShallowOnly(JointSearchPolicy):
        def continuation(self,worlds,team):raise Interrupted('test_no_combo_depth')
    w=game(['标/虎/张飞','标/主/孙权','标/虎/赵云','标/主/刘备'])
    wine=give(w,'酒');give(w,'杀');actions=w.legal_actions('P1')
    baseline=choose_action(w.observe('P1'),actions)[0]
    assert baseline['parameters'].get('uid')==wine
    selected,report=ShallowOnly(decision_ms=3000,samples=1).choose(w,'P1',actions)
    assert selected==baseline and report['completed_depth']==1
    assert len(report['rankings'])==report['searched_candidate_count']
