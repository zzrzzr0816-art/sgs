"""Manual inputs are authored test data, never verified video ground truth."""
from copy import deepcopy
import pytest
from screen_bridge.trial_advisor import advise


def snapshot():
    return dict(confirmed=True,phase='PLAY',slash_used=0,wine_used=0,
        hand=[dict(name='杀',suit='club',rank=6,confirmed=True)],
        players=[dict(id=f'P{i}',general_id=name,label=name,hp=3,max_hp=4,
            hand_count=1 if i==1 else 3,team=0 if i in (1,4) else 1,
            in_range=i==2,equipment=[])
            for i,name in enumerate(('谋周瑜','关羽','孙权','张飞'),1)])


def test_partial_advice_retains_identity_and_never_grants_full_legality():
    data=snapshot();before=deepcopy(data);result=advise(data)
    assert result['recommendation']['card_name']=='杀'
    assert result['recommendation']['targets']==['P2']
    assert result['manual_snapshot']['players'][0]['general_id']=='谋周瑜'
    assert not result['executable'] and not result['legal_action_set_complete']
    assert not result['evaluation_audit']['complete_skill_chain_projection']
    assert data==before


@pytest.mark.parametrize('change', ['unconfirmed','unknown_hp','unknown_team','count_mismatch','unknown_card','unreviewed_card','missing_usage'])
def test_missing_or_unconfirmed_facts_are_not_filled_by_defaults(change):
    data=snapshot()
    if change=='unconfirmed':data['confirmed']=False
    elif change=='unknown_hp':data['players'][1]['hp']=None
    elif change=='unknown_team':data['players'][1]['team']=None
    elif change=='count_mismatch':data['players'][0]['hand_count']=4
    elif change=='unknown_card':data['hand'][0]['name']='未知牌'
    elif change=='unreviewed_card':data['hand'][0]['confirmed']=False
    elif change=='missing_usage':data['slash_used']=None
    with pytest.raises(ValueError):advise(data)


def test_used_slash_or_unconfirmed_range_does_not_suggest_attack():
    for mode in ('used','range'):
        data=snapshot()
        if mode=='used':data['slash_used']=1
        else:data['players'][1]['in_range']=False
        result=advise(data)
        assert result['recommendation']['card_name'] is None
        assert result['excluded']


def test_friendly_targets_are_never_selected_for_slash():
    data=snapshot()
    data['players'][1]['team']=0;data['players'][3]['team']=1
    result=advise(data)
    assert result['recommendation']['card_name'] is None
