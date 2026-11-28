from dataclasses import replace
import json
import pytest
from screen_bridge.pipeline_contracts import Frame, Observation, to_dict
from screen_bridge.event_assembler import EventAssembler
from screen_bridge.observed_state import ObservedStateBuilder
from screen_bridge.journal import Journal


def sample(n=1, *, action_id='a'):
    frame = Frame(session_id='s', frame_id=f'f{n}', source='TEST', pts_ns=n,
        layout_version='l', image_ref=f'{n}.png', width=100, height=100)
    observation = Observation(session_id='s', frame_id=f'f{n}', observation_id=f'action{n}',
        object_type='ACTION', region='TABLE', bbox=(0, 0, 10, 10), status='CONFIRMED', method='SYNTHETIC',
        visible_fields={'action_id': action_id, 'kind': 'USE_CARD', 'actor': 'P3', 'targets': ['P1'],
            'materials': [{'source_region': 'SELF_HAND', 'track_id': 's:track:1'},
                          {'source_region': 'EQUIPMENT', 'equivalence_group': 's:face:g'}],
            'virtual_use': {'name': '杀'}, 'parent_event_id': 's:action:parent'})
    events = EventAssembler().assemble(frame, [observation])
    state = ObservedStateBuilder(ruleset_version='r').update(frame, [observation], events=events)
    return events[0], state


def test_direct_entry_persists_contracts_without_text_roundtrip(tmp_path, monkeypatch):
    import screen_bridge.journal as module
    monkeypatch.setattr(module, 'parse_observed', lambda _: pytest.fail('text parser called'))
    journal = Journal(tmp_path)
    event, state = sample()
    result = journal.append_structured(event, state)
    record = journal.get(result['record_id'])
    assert record['structured_event'] == to_dict(event)
    assert record['state_after'] == to_dict(state)
    assert record['event']['type'] == 'USE_CARD'
    assert record['text'] == '' and record['training_eligible'] is False
    assert len(record['structured_event']['materials']) == 2
    assert record['structured_event']['virtual_use']['name'] == '杀'
    assert record['structured_event']['parent_event_id'] == 's:action:parent'
    assert record['state_after']['players']['P1']['hp']['value'] is None
    assert json.loads(journal.path.read_text(encoding='utf-8'))['structured_event'] == to_dict(event)
    assert journal.summaries()[0]['type'] == 'USE_CARD'


def test_identical_retry_is_idempotent_after_restart_and_history_immutable(tmp_path):
    journal = Journal(tmp_path)
    event, state = sample()
    journal.append_structured(event, state)
    before = journal.path.read_bytes()
    assert journal.append_structured(event, state)['duplicate']
    restored = Journal(tmp_path)
    assert restored.append_structured(event, state)['duplicate']
    returned = restored.get('R0000001')
    returned['state_after']['players']['P1']['hp']['value'] = 99
    assert restored.get('R0000001')['state_after']['players']['P1']['hp']['value'] is None
    assert restored.path.read_bytes() == before
    with pytest.raises(ValueError, match='id_changed'):
        restored.append_structured(replace(event, actor='P2'), state)


def test_alignment_revision_clock_and_same_revision_rewrite_rejected(tmp_path):
    journal = Journal(tmp_path)
    event, state = sample()
    with pytest.raises(ValueError, match='alignment'):
        journal.append_structured(event, replace(state, frame_id='wrong'))
    journal.append_structured(event, state)
    e2, s2 = sample(2, action_id='b')
    with pytest.raises(ValueError, match='revision_changed'):
        journal.append_structured(e2, s2)
    s2 = replace(s2, revision=2)
    with pytest.raises(ValueError, match='clock_changed'):
        journal.append_structured(replace(e2, evidence=replace(e2.evidence, time_domain='MONOTONIC')), s2)
    journal.append_structured(e2, s2)
    assert len(journal.records) == 2
    with pytest.raises(ValueError, match='revision_regressed'):
        journal.append_structured(replace(e2, event_id='s:action:older'), replace(s2, revision=0,
            source_event_ids=('s:action:older',)))


def test_multiple_events_share_one_frozen_frame_state(tmp_path):
    journal = Journal(tmp_path)
    e1, state = sample()
    e2 = replace(e1, event_id='s:action:b')
    state = replace(state, source_event_ids=(e1.event_id, e2.event_id))
    journal.append_structured(e1, state)
    journal.append_structured(e2, state)
    assert len(journal.records) == 2
    assert journal.records[0]['state_after'] == journal.records[1]['state_after']
    assert journal.records[0]['snapshot_alignment'] == 'FRAME_END_STATE_EVENT_ORDER_UNKNOWN'


def test_minimal_synthetic_fixture_full_state_journal_path(tmp_path):
    from pathlib import Path
    from screen_bridge.object_tracker import ObjectTracker
    from screen_bridge.card_identity import CardIdentity
    from screen_bridge.world_adapter import assess_world_readiness
    fixture = Path(__file__).resolve().parents[1] / '模拟日志/协作开发/state/synthetic_input.json'
    tracker, identities, assembler = ObjectTracker(), CardIdentity(), EventAssembler()
    builder, journal = ObservedStateBuilder(ruleset_version='synthetic.rules'), Journal(tmp_path)
    first = None
    for row in json.loads(fixture.read_text(encoding='utf-8')):
        frame = Frame(**row['frame'])
        observations = tuple(Observation(**o) for o in row['observations'])
        tracks = tracker.update(frame, observations)
        events = assembler.assemble(frame, observations)
        state = builder.update(frame, observations, events=events, card_constraints=identities.constrain(tracks))
        if first is None:
            first = state
        for event in events:
            journal.append_structured(event, state)
    assert [r['event']['type'] for r in journal.records] == ['HP_CHANGED', 'USE_CARD']
    assert journal.records[0]['structured_event']['rule_event_id'] is None
    assert journal.records[1]['structured_event']['materials'][0]['track_id'] == 'synthetic-state:track:1'
    assert state.players['P1']['hp']['value'] == 3
    assert first.players['P1']['hp']['value'] == 4
    assert next(c for c in first.card_constraints if c['kind'] == 'VISUAL_TRACK')['status'] == 'CONFIRMED'
    assert next(c for c in state.card_constraints if c['kind'] == 'VISUAL_TRACK')['status'] == 'STALE'
    assert assess_world_readiness(state)['status'] == 'REJECTED'
