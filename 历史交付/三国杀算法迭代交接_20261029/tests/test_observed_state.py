import pytest
from screen_bridge.pipeline_contracts import Frame, Observation, to_dict
from screen_bridge.observed_state import ObservedStateBuilder
from screen_bridge.world_adapter import assess_world_readiness


def frame(n, **kw):
    return Frame(**(dict(session_id='s', frame_id=f'f{n}', source='TEST', pts_ns=n,
        layout_version='l', image_ref=f'{n}.png', width=100, height=100) | kw))


def player(n, status='CONFIRMED', **values):
    return Observation(session_id='s', frame_id=f'f{n}', observation_id=f'p{n}',
        object_type='PLAYER', region='P1', bbox=(0, 0, 10, 10), status=status,
        method='SYNTHETIC', visible_fields={'player_id': 'P1', 'fields': values})


def test_four_unknown_players_without_alive_or_empty_zone_defaults():
    state = ObservedStateBuilder(ruleset_version='r').update(frame(1), [])
    assert set(state.players) == {'P1', 'P2', 'P3', 'P4'}
    for p in state.players.values():
        for field in ('hp', 'alive', 'equipment', 'judge_zone', 'hand_count'):
            assert p[field]['status'] == 'UNKNOWN' and p[field]['value'] is None
    report = assess_world_readiness(state)
    assert report['status'] == 'REJECTED' and not report['world_constructed']
    assert 'P1.alive' in report['missing']


def test_candidate_and_stale_values_never_become_confirmed_or_backfill_history():
    builder = ObservedStateBuilder(ruleset_version='r')
    first = builder.update(frame(1), [player(1, hp=4)])
    snapshot = to_dict(first)
    candidate = builder.update(frame(2), [player(2, 'CANDIDATE', hp=2)])
    assert candidate.players['P1']['hp']['status'] == 'CANDIDATE'
    stale = builder.update(frame(3, dropped_before=2), [])
    assert stale.players['P1']['hp']['status'] == 'STALE'
    assert to_dict(first) == snapshot
    copy = to_dict(first)
    copy['players']['P1']['hp']['value'] = 99
    assert first.players['P1']['hp']['value'] == 4
    with pytest.raises(TypeError):
        first.players['P1']['hp']['value'] = 99


def test_zero_hp_and_explicit_empty_zones_are_valid_observations():
    state = ObservedStateBuilder(ruleset_version='r').update(frame(1), [player(1, hp=0, alive=True, equipment=[])])
    assert state.players['P1']['hp']['value'] == 0
    assert state.players['P1']['equipment']['status'] == 'CONFIRMED'
    assert state.players['P1']['equipment']['value'] == ()


def test_bad_event_alignment_and_bad_player_fields_do_not_consume_frame():
    from screen_bridge.event_assembler import EventAssembler
    builder = ObservedStateBuilder(ruleset_version='r')
    assembler = EventAssembler()
    assembler.assemble(frame(1), [player(1, hp=4)])
    events = assembler.assemble(frame(2), [player(2, hp=3)])
    with pytest.raises(ValueError):
        builder.update(frame(1), [], events=events)
    for bad in [dict(hp=True), dict(hand_count=-1), dict(alive=1), dict(unknown=2)]:
        with pytest.raises(ValueError):
            builder.update(frame(1), [player(1, **bad)])
    assert builder.revision == 0
    assert builder.update(frame(1), []).revision == 1


def test_context_and_pool_constraints_are_frozen_and_gate_readiness():
    obs = Observation(session_id='s', frame_id='f1', observation_id='c1', object_type='CONTEXT',
        region='TABLE', bbox=(0, 0, 10, 10), status='CONFIRMED', method='SYNTHETIC',
        visible_fields={'turn': 'P1', 'phase': 'PLAY', 'window': 'w'})
    state = ObservedStateBuilder(ruleset_version='r').update(frame(1), [obs],
        card_constraints=[{'status': 'CONTRADICTION', 'kind': 'FACE_CAPACITY'}])
    assert state.phase['value'] == 'PLAY' and state.window['status'] == 'CONFIRMED'
    assert len(assess_world_readiness(state)['contradictions']) == 1


def test_complete_public_fields_only_report_prepared_not_constructed():
    observations = []
    for i in range(1, 5):
        observations.append(Observation(session_id='s', frame_id='f1', observation_id=f'p{i}',
            object_type='PLAYER', region=f'P{i}', bbox=(0, 0, 10, 10), status='CONFIRMED', method='SYNTHETIC',
            visible_fields={'player_id': f'P{i}', 'fields': dict(hp=4, max_hp=4, alive=True,
                general_id='synthetic.fixture', team=i % 2, seat_id=i, hand_count=4, equipment=[], judge_zone=[])}))
    observations.append(Observation(session_id='s', frame_id='f1', observation_id='ctx', object_type='CONTEXT',
        region='TABLE', bbox=(0, 0, 10, 10), status='CONFIRMED', method='SYNTHETIC',
        visible_fields={'turn': 'P1', 'phase': 'PLAY', 'window': 'w'}))
    state = ObservedStateBuilder(ruleset_version='r').update(frame(1), observations)
    report = assess_world_readiness(state)
    assert report['status'] == 'PREPARED' and not report['world_constructed']
