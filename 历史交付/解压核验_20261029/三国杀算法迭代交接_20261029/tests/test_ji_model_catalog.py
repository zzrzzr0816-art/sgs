"""All Ji models must be accounted for without hiding source/runtime gaps."""
from scripts.build_ji_model_catalog import collect


def test_all_ji_characters_have_complete_skill_entries_and_honest_runtime_status():
    catalog,packet=collect()
    assert catalog['stats']['characters']==38
    assert catalog['stats']['skills']==83
    assert catalog['stats']['structured_characters']==37
    assert catalog['stats']['structured_skills']==81
    assert catalog['stats']['partial_characters']==1
    assert catalog['stats']['partial_skills']==2
    assert catalog['stats']['runtime_characters']==27
    assert catalog['stats']['runtime_skills']==57
    assert len({r['template_id'] for r in packet['characters']})==38
    for row in packet['characters']:
        assert row['template_id'].startswith('极/')
        assert row['skills']
        if row['execution_status']=='EXECUTABLE':
            assert all(s['status']=='EXECUTABLE' for s in row['runtime_model']['skills'])
        for skill in row['skills']:
            if skill['rule_ir']:
                assert skill['rule_ir']['branches']
                assert skill['card_needs']['semantics']=='DECISION_SUPPORT_NOT_LEGALITY_OR_GIFT_COMMAND'
            else:
                assert row['template_id']=='极/权/极司马懿'
                assert skill['modeling_status']=='BLOCKED_SOURCE' and skill['rule_dependencies']


def test_partial_sima_yi_keeps_source_gap_and_never_grants_standard_versions():
    _,packet=collect()
    row=next(r for r in packet['characters'] if r['template_id']=='极/权/极司马懿')
    assert row['modeling_status']=='PARTIAL_SOURCE' and row['execution_status']=='NOT_INSTALLED'
    assert len(row['skills'])==2 and all(s['rule_ir'] for s in row['skills'])
    yinren=row['skills'][0]['rule_ir']
    assert len(yinren['rule_dependencies'])==3
    costs=yinren['branches'][0]['costs']
    assert {e['phase'] for e in costs}=={'PLAY','DISCARD'}
    import json
    assert '标/' not in json.dumps(row,ensure_ascii=False)
    duoquan=row['skills'][1]['rule_ir']
    from scripts.build_ji_model_catalog import operations
    assert {'PRIVATE_VIEW','SUBSCRIBE','NULLIFY_CARD_EFFECT','REPLAY_CARD_EFFECTS'}<=set(operations(duoquan))
