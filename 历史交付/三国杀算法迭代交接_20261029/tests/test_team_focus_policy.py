import copy
from types import SimpleNamespace
from test_agent_api import game,give,choose
from decision_engine.team_focus_policy import TeamFocusPolicy,evaluate_team_play,choose_team_action


def test_legal_choice_has_complete_audit_and_never_mutates_observation():
    w=game();give(w,'杀');give(w,'无中生有')
    obs=w.observe('P1');actions=w.legal_actions('P1');before=copy.deepcopy(obs)
    action,report=choose_team_action(obs,actions)
    assert action in actions and obs==before
    assert len(report['candidates'])==len(actions)
    assert not report['guaranteed_profit']
    assert all(r['score'] is None for r in report['candidates'] if r['status']=='UNASSESSED')


def test_policy_only_calls_observe_not_private_world_fields():
    w=game();give(w,'杀');obs=w.observe('P1');actions=w.legal_actions('P1')
    proxy=SimpleNamespace(observe=lambda pid:copy.deepcopy(obs))
    assert TeamFocusPolicy().choose(proxy,'P1',actions)[0] in actions


def test_visible_ally_support_is_conditional_and_disappears_if_hand_hidden():
    w=game();give(w,'杀');give(w,'杀','P4')
    obs=w.observe('P1');actions=w.legal_actions('P1')
    obs['distances']['P4']['P2']=1
    seen=evaluate_team_play(obs,actions)
    hidden=copy.deepcopy(obs);hidden['players']['P4'].pop('hand')
    unseen=evaluate_team_play(hidden,actions)
    assert seen['team_pressure']['P2']>unseen['team_pressure']['P2']
    assert any('TEAMMATE_FUTURE_ACTION_NOT_CONFIRMED' in r['unknowns'] for r in seen['candidates'])


def test_last_peach_has_additional_reserve_when_teammate_critical():
    w=game(['标/虎/张飞','标/虎/赵云','标/主/孙权','标/主/刘备'])
    give(w,'桃');give(w,'闪');w.command('lose_hp',target='P4',amount=3)
    report=evaluate_team_play(w.observe('P1'),w.legal_actions('P1'))
    reserved=[r for r in report['candidates'] if any(t['kind']=='LAST_PEACH_TEAM_SURVIVAL_RESERVE' for t in r['terms'])]
    assert reserved and all('P4' in next(t for t in r['terms'] if t['kind']=='LAST_PEACH_TEAM_SURVIVAL_RESERVE')['threatened_allies'] for r in reserved)
    healing=[r for r in report['candidates'] if r['facts']['selected_name']=='桃']
    assert not any(t['kind']=='LAST_PEACH_TEAM_SURVIVAL_RESERVE' for r in healing for t in r['terms'])


def test_response_still_uses_existing_interaction_policy_and_executes():
    w=game();slash=give(w,'杀');give(w,'闪','P2')
    w.step(choose(w,'P1','USE_CARD',uid=slash,targets=['P2']))
    actions=w.legal_actions('P2');action,report=TeamFocusPolicy().choose(w,'P2',actions)
    assert action in actions and action['type']=='RESPOND'
    w.step(action)
    assert w.players['P2'].hp==4


def test_peach_transferred_to_teammate_is_not_mistaken_for_destroyed_rescue():
    w=game();peach=give(w,'桃');w.command('lose_hp',target='P4',amount=3)
    actions=[a for a in w.legal_actions('P1') if a['type']=='ACTIVATE_SKILL' and a['parameters'].get('target')=='P4' and peach in a['parameters'].get('cards',[])]
    assert actions
    report=evaluate_team_play(w.observe('P1'),actions)
    assert not any(t['kind']=='LAST_PEACH_TEAM_SURVIVAL_RESERVE' for r in report['candidates'] for t in r['terms'])
