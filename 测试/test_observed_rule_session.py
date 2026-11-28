from pathlib import Path
import pytest
from 世界模型.observed_session import ObservedRuleSession

ROOT=Path(__file__).resolve().parents[1]
def fact(value):return dict(status='CONFIRMED',value=value,source='AUTHORED_TEST')


def test_observed_state_reaches_real_compiled_rule_query():
    session=ObservedRuleSession(ROOT/'武将建模')
    session.update(45,{'P4':{k:fact(v) for k,v in dict(general_id='标/虎/张飞',hp=4,
        equipment=[],skills_enabled=True,turn_modifiers=[]).items()}})
    result=session.query('P4','slash_limit')
    assert result['status']=='RULE_QUERY_AVAILABLE'
    assert result['value'] is None and result['provenance']  # canonical unlimited quota
    assert session.snapshot()['deck_order']=='UNKNOWN_NOT_CREATED'


def test_unknown_history_or_equipment_blocks_instead_of_guessing():
    session=ObservedRuleSession(ROOT/'武将建模');session.update(1,{'P1':{'general_id':fact('限定/谋/谋周瑜'),'hp':fact(3)}})
    assert session.query('P1','hand_limit')['status']=='MISSING_FACTS'
    assert 'P1.equipment' in session.query('P1','hand_limit')['missing']


def test_repeat_snapshot_does_not_duplicate_event_or_infer_damage():
    session=ObservedRuleSession(ROOT/'武将建模');session.update(68.5,{'P4':{'hp':fact(3)}})
    data={'P4':{'hp':fact(2)}};session.update(71.5,data);session.update(71.5,data)
    assert len(session.events)==1 and session.events[0]['cause']=='UNKNOWN'
    assert session.events[0]['type']=='OBSERVED_FIELD_CHANGED'
    before=session.snapshot()
    with pytest.raises(ValueError):session.update(40,data)
    assert session.snapshot()==before


def test_candidate_never_authorizes_rule_query():
    session=ObservedRuleSession(ROOT/'武将建模');session.update(1,{'P1':{'general_id':{'status':'CANDIDATE','value':'标/虎/张飞'}}})
    assert session.query('P1','slash_limit')['status']=='MISSING_FACTS'


def test_scoped_public_facts_keep_real_runtime_query_available_then_expire():
    session=ObservedRuleSession(ROOT/'武将建模')
    fields={k:dict(fact(v),valid_until_seconds=60) for k,v in dict(general_id='标/虎/张飞',hp=4,
        equipment=[],skills_enabled=True,turn_modifiers=[]).items()}
    session.update(40,{'P4':fields});session.update(58,{})
    assert session.query('P4','slash_limit')['status']=='RULE_QUERY_AVAILABLE'
    assert session.query('P4','slash_limit')['value'] is None
    session.update(62,{})
    assert session.query('P4','slash_limit')['status']=='MISSING_FACTS'
    assert not session.events  # Expiry does not invent game actions.
