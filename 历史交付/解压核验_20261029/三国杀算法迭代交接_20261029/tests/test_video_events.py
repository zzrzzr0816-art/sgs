import pytest
from screen_bridge.pipeline_contracts import Frame, Observation
from screen_bridge.event_assembler import EventAssembler


def frame(n, **kw):
    return Frame(**(dict(session_id='s', frame_id=f'f{n}', source='TEST', pts_ns=n,
        layout_version='l', image_ref=f'{n}.png', width=100, height=100) | kw))


def hp(n, value, **kw):
    return Observation(**(dict(session_id='s', frame_id=f'f{n}', observation_id=f'hp{n}',
        object_type='PLAYER', region='P1', bbox=(0, 0, 9, 20), method='SYNTHETIC',
        status='CONFIRMED', visible_fields={'player_id': 'P1', 'fields': {'hp': value}}) | kw))


def action(n, **fields):
    return Observation(session_id='s', frame_id=f'f{n}', observation_id=f'act{n}',
        object_type='ACTION', region='TABLE', bbox=(0, 0, 9, 20), method='SYNTHETIC',
        status='CONFIRMED', visible_fields=dict(action_id='a', kind='RESPONSE', actor='P3',
        targets=['P1'], materials=[{'source_region': 'SELF_HAND', 'track_id': 's:track:1'}],
        virtual_use={'name': '闪', 'skill_id': 'synthetic.fixture'}, parent_event_id='s:action:parent') | fields)


def test_hp_change_has_unknown_cause_and_no_damage_rule():
    assembler = EventAssembler()
    assert assembler.assemble(frame(1), [hp(1, 4)]) == ()
    event, = assembler.assemble(frame(2), [hp(2, 2)])
    assert event.event_type == 'HP_CHANGED' and event.rule_event_id is None
    assert event.fields['cause'] == 'UNKNOWN'
    assert event.fields['hp_before'] == 4 and event.fields['hp_after'] == 2
    assert event.evidence.frame_ids == ('f1', 'f2')


@pytest.mark.parametrize('kind', ['gap', 'candidate', 'absent', 'occluded'])
def test_no_hp_delta_across_unknown_continuity(kind):
    assembler = EventAssembler()
    assembler.assemble(frame(1), [hp(1, 4)])
    f = frame(2, dropped_before=1) if kind == 'gap' else frame(2)
    obs = [] if kind == 'absent' else [hp(2, 3, **({'status': 'CANDIDATE'} if kind == 'candidate' else {'occluded': True} if kind == 'occluded' else {}))]
    assert assembler.assemble(f, obs) == ()
    events = assembler.assemble(frame(3), [hp(3, 2)])
    assert (len(events) == 1) if kind == 'gap' else events == ()


def test_response_and_conversion_materials_causality_are_one_event():
    assembler = EventAssembler()
    event, = assembler.assemble(frame(1), [action(1)])
    assert event.event_type == 'RESPONSE' and event.rule_event_id is None
    assert event.virtual_use['name'] == '闪'
    assert event.materials[0]['source_region'] == 'SELF_HAND'
    assert event.parent_event_id == 's:action:parent'
    assert assembler.assemble(frame(2), [action(2)]) == ()
    with pytest.raises(ValueError, match='action_id_changed'):
        assembler.assemble(frame(3), [action(3, actor='P2')])
    assert assembler.gate.last.frame_id == 'f2'


def test_invalid_material_and_asserted_rule_are_rejected_before_commit():
    assembler = EventAssembler()
    for fields in [dict(materials=[{'track_id': 'x'}]), dict(rule_event_id='AFTER_DAMAGE')]:
        with pytest.raises(ValueError):
            assembler.assemble(frame(1), [action(1, **fields)])
    assert assembler.gate.last is None
    assert len(assembler.assemble(frame(1), [action(1)])) == 1


def test_duplicate_action_in_same_frame_is_idempotent():
    from dataclasses import replace
    a = action(1)
    result = EventAssembler().assemble(frame(1), [a, replace(a, observation_id='another')])
    assert len(result) == 1


def test_duplicate_player_field_rejected_before_hp_history_mutation():
    from dataclasses import replace
    assembler = EventAssembler()
    a = hp(1, 3)
    with pytest.raises(ValueError):
        assembler.assemble(frame(1), [a, replace(a, observation_id='another')])
    assert assembler.hp == {} and assembler.gate.last is None


@pytest.mark.parametrize('changes', [dict(status='CANDIDATE'), dict(occluded=True)])
def test_candidate_action_does_not_consume_id_before_confirmation(changes):
    from dataclasses import replace
    assembler = EventAssembler()
    assert assembler.assemble(frame(1), [replace(action(1), **changes)]) == ()
    events = assembler.assemble(frame(2), [action(2)])
    assert len(events) == 1 and events[0].status == 'CONFIRMED'
    assert assembler.assemble(frame(3), [action(3)]) == ()


@pytest.mark.parametrize('fields', [dict(materials=None), dict(materials=[{'source_region': 'HAND', 'track_id': 1}]),
    dict(targets='P1'), dict(parent_event_id='s:action:a')])
def test_malformed_or_self_causal_action_rejected(fields):
    with pytest.raises(ValueError):
        EventAssembler().assemble(frame(1), [action(1, **fields)])
