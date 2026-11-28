"""Partial observation must never be expanded to an invented complete world."""
from copy import deepcopy
import pytest

from screen_bridge.trial_advisor import advise
from screen_bridge.trial_skill_adapter import ObservedSlice


def sample():
    ids = ['限定/谋/谋周瑜','标/虎/关羽','标/主/孙权','标/虎/张飞']
    return dict(confirmed=True,phase='PLAY',slash_used=0,wine_used=0,skill_mode=True,
        skill_state_confirmed=True,yingzi_bonus=2,fanjian_used=0,fanjian_stage='DECLARE',
        hand=[dict(name='杀',suit='club',rank=6,confirmed=True)],
        players=[dict(id=f'P{i+1}',general_id=tid,hp=3,max_hp=4,team=0 if i in (0,3) else 1,
                      hand_count=1 if i==0 else 3,in_range=i==1,equipment=[]) for i,tid in enumerate(ids)])


def test_real_advice_entry_produces_source_bound_intents_without_world_reconstruction(monkeypatch):
    def forbidden(*args, **kwargs): raise AssertionError('No synthetic complete world in video projection')
    monkeypatch.setattr('world_model.core.GameWorld.__init__', forbidden)
    data=sample();before=deepcopy(data);result=advise(data);s=result['skill_advice']
    assert s['status']=='CONDITIONAL_SKILL_ADVICE'
    assert s['quota']==3 and s['remaining']==3
    assert s['intents'][0]['kind']=='DECLARE_SKILL'
    assert s['intents'][0]['new_card_unknown']
    assert s['skill_id']=='limited.谋周瑜.skill_2'
    assert s['source']=='COMPILED_SOURCE_BOUND_IR' and s['runtime_sha256']
    assert s['model_api_calls']==0 and not s['executable']
    assert data==before


@pytest.mark.parametrize('key,value', [('yingzi_bonus',None),('fanjian_used',None),
    ('yingzi_bonus',4),('yingzi_bonus',True),('skill_state_confirmed',False),('fanjian_stage',None)])
def test_missing_history_never_defaults_to_zero(key,value):
    data=sample();data[key]=value
    s=advise(data)['skill_advice']
    assert s['status']=='BLOCKED' and s['missing'] and not s['intents']


def test_skill_quota_and_identity_are_enforced():
    data=sample();data['fanjian_used']=3
    assert advise(data)['skill_advice']['status']=='BLOCKED'
    data['fanjian_used']=0;data['players'][0]['general_id']='标/谋/周瑜'
    assert advise(data)['skill_advice']['status']=='BLOCKED'


def test_explicitly_disabled_skill_is_not_enabled_by_manual_history_confirmation():
    data=sample();data['players'][0]['skills_enabled']=False
    skill=advise(data)['skill_advice']
    assert skill['status']=='BLOCKED' and not skill['intents']
    assert '禁用' in skill['missing'][0]


def reveal():
    data=sample();data.update(fanjian_used=1,fanjian_stage='REVEAL',fanjian_target='P2',new_card_index=1,reveal_indices=[0,1])
    data['hand'].append(dict(name='杀',suit='heart',rank=7,confirmed=True))
    data['players'][0]['hand_count']=2
    return data


def test_reveal_compares_manual_identity_even_for_same_name():
    data=reveal();s=advise(data)['skill_advice']
    assert s['status']=='CONDITIONAL_SKILL_ADVICE'
    intent=s['intents'][0]
    assert intent['new_card']=='manual:1'
    assert [b['lose_hp'] for b in intent['recipient_choices']]==[1,0]
    assert all(b['is_damage'] is False for b in intent['recipient_choices'])
    assert intent['continuation']


@pytest.mark.parametrize('key,value', [('new_card_index',None),('new_card_index',9),
    ('reveal_indices',[0,0]),('reveal_indices',[0,9]),('fanjian_target','P1'),('fanjian_used',0)])
def test_actual_new_card_and_material_selection_are_required(key,value):
    data=reveal();data[key]=value
    assert advise(data)['skill_advice']['status']=='BLOCKED'


def test_partial_slice_refuses_hidden_hand_access():
    data=sample();slice=ObservedSlice(data['players'],data['hand'],2,'limited.谋周瑜.skill_1')
    with pytest.raises(ValueError): slice.cards_in_zones('P2',['HAND'])
    with pytest.raises(ValueError): slice.read_mark('P2','unknown','unknown')
