import json

import pytest

from 屏幕桥接.pipeline_contracts import Frame, Observation, to_dict
from 屏幕桥接.stable_state import StableState
from 屏幕桥接.world_adapter import assess_world_readiness


def frame(n, **changes):
    return Frame(**(dict(session_id='s', frame_id=f'f{n}', source='TEST',
                         pts_ns=n * 1_000_000, layout_version='l',
                         image_ref=f'{n}.png', width=100, height=100) | changes))


def player(n, pid='P1', status='CONFIRMED', occluded=False, tag='', **fields):
    return Observation(session_id='s', frame_id=f'f{n}',
                       observation_id=f'p{n}{pid}{tag}', object_type='PLAYER',
                       region=pid, bbox=(0, 0, 10, 10), status=status,
                       method='SYNTHETIC', occluded=occluded,
                       visible_fields={'player_id': pid, 'fields': fields})


def context(n, **fields):
    return Observation(session_id='s', frame_id=f'f{n}',
                       observation_id=f'c{n}', object_type='CONTEXT',
                       region='TABLE', bbox=(0, 0, 10, 10), status='CONFIRMED',
                       method='SYNTHETIC', visible_fields=fields)


def all_players(n):
    rows = [player(n, pid=f'P{i}', hp=4, max_hp=4, alive=True,
                   general_id=f'standard/g{i}', team=i % 2, seat_id=i,
                   hand_count=4, equipment=[], judge_zone=[], armor=0, marks={})
            for i in range(1, 5)]
    rows.append(context(n, turn='P1', phase='PLAY', window='PHASE_ACTIVE_WINDOW'))
    return rows


def stable(**changes):
    return StableState(**({'session_id': 's', 'ruleset_version': 'r'} | changes))


def test_first_read_confirms_and_second_agreement_keeps_evidence():
    state = stable()
    first = state.update(frame(1), [player(1, hp=4)])
    assert first.slots['P1'].fields['hp'].status == 'CONFIRMED'
    second = state.update(frame(2), [player(2, hp=4)])
    hp = second.slots['P1'].fields['hp']
    assert hp.status == 'CONFIRMED' and hp.value == 4
    assert hp.evidence.frame_ids == ('f1',)


def test_single_different_reading_never_flips_a_confirmed_value():
    state = stable()
    state.update(frame(1), [player(1, hp=4)])
    state.update(frame(2), [player(2, hp=4)])
    noisy = state.update(frame(3), [player(3, hp=2)])
    hp = noisy.slots['P1'].fields['hp']
    assert hp.status == 'CONFIRMED' and hp.value == 4
    assert hp.candidates and hp.candidates[0]['value'] == 2
    recovered = state.update(frame(4), [player(4, hp=4)])
    hp = recovered.slots['P1'].fields['hp']
    assert hp.status == 'CONFIRMED' and hp.value == 4 and not hp.candidates


def test_real_change_requires_two_agreeing_reads():
    state = stable()
    state.update(frame(1), [player(1, hp=4)])
    state.update(frame(2), [player(2, hp=4)])
    pending = state.update(frame(3), [player(3, hp=3)])
    assert pending.slots['P1'].fields['hp'].value == 4
    changed = state.update(frame(4), [player(4, hp=3)])
    hp = changed.slots['P1'].fields['hp']
    assert hp.status == 'CONFIRMED' and hp.value == 3
    assert hp.evidence.frame_ids == ('f3', 'f4')


def test_equipment_rows_merge_per_slot_instead_of_replacing():
    weapon = {'name': '古锭刀', 'slot': 'weapon', 'suit': 'spade', 'rank': 1}
    armor = {'name': '八卦阵', 'slot': 'armor'}
    state = stable()
    state.update(frame(1), [player(1, equipment=[weapon])])
    state.update(frame(2), [player(2, equipment=[weapon, armor])])
    snapshot = state.update(frame(3), [player(3, equipment=[weapon, armor])])
    gear = snapshot.slots['P1'].fields['equipment']
    assert gear.status == 'CONFIRMED'
    assert {row['name'] for row in gear.value} == {'古锭刀', '八卦阵'}
    # Seeing only one row again must not drop the other confirmed slot.
    snapshot = state.update(frame(4), [player(4, equipment=[armor])])
    snapshot = state.update(frame(5), [player(5, equipment=[armor])])
    gear = snapshot.slots['P1'].fields['equipment']
    assert {row['name'] for row in gear.value} == {'古锭刀', '八卦阵'}
    # A positively read empty area clears after two agreeing reads.
    state.update(frame(6), [player(6, equipment=[])])
    snapshot = state.update(frame(7), [player(7, equipment=[])])
    assert snapshot.slots['P1'].fields['equipment'].value == ()


def test_occluded_frames_keep_last_confirmed_value_without_expiry():
    state = stable()
    state.update(frame(1), [player(1, hp=4)])
    state.update(frame(2), [player(2, hp=4)])
    snapshot = None
    for n in range(3, 34):
        snapshot = state.update(frame(n), [])
    hp = snapshot.slots['P1'].fields['hp']
    assert hp.status == 'CONFIRMED' and hp.value == 4
    assert 'P1.hp' not in snapshot.blocking_fields
    assert 'P1.hp' not in snapshot.critical_gaps


def test_same_frame_disagreement_is_conflict_and_then_resolves():
    state = stable()
    state.update(frame(1), [player(1, hp=4)])
    state.update(frame(2), [player(2, hp=4)])
    conflict = state.update(frame(3), [player(3, hp=2, tag='a'), player(3, hp=5, tag='b')])
    hp = conflict.slots['P1'].fields['hp']
    assert hp.status == 'CONFLICT' and hp.value == 4 and hp.reason
    assert 'P1.hp' in conflict.critical_gaps
    resolved = state.update(frame(4), [player(4, hp=4)])
    hp = resolved.slots['P1'].fields['hp']
    assert hp.status == 'CONFIRMED' and not hp.reason


def test_general_identity_survives_one_bad_frame():
    state = stable()
    state.update(frame(1), [player(1, general_id='standard/jia')])
    state.update(frame(2), [player(2, general_id='standard/jia')])
    bad = state.update(frame(3), [player(3, general_id='standard/yi')])
    assert bad.slots['P1'].fields['general'].value == 'standard/jia'
    back = state.update(frame(4), [player(4, general_id='standard/jia')])
    assert back.slots['P1'].fields['general'].value == 'standard/jia'


def test_equipment_absence_is_not_removal():
    gear = [{'name': '八卦阵', 'slot': '防具'}]
    state = stable()
    state.update(frame(1), [player(1, equipment=gear)])
    state.update(frame(2), [player(2, equipment=gear)])
    snapshot = None
    for n in range(3, 20):
        snapshot = state.update(frame(n), [])
    fact = snapshot.slots['P1'].fields['equipment']
    assert fact.status == 'CONFIRMED' and fact.value[0]['name'] == '八卦阵'


def test_visible_hand_is_confirmed_only_for_own_seat():
    hand = [{'name': '杀', 'suit': 'spade', 'rank': 7},
            {'name': '闪', 'suit': 'heart', 'rank': 2}]
    state = stable()
    state.update(frame(1), [player(1, pid='P3', hand=hand), player(1, pid='P2', hand=hand)])
    snapshot = state.update(frame(2), [player(2, pid='P3', hand=hand), player(2, pid='P2', hand=hand)])
    assert snapshot.slots['P3'].fields['hand'].status == 'CONFIRMED'
    assert len(snapshot.slots['P3'].fields['hand'].value) == 2
    assert snapshot.slots['P2'].fields['hand'].status == 'UNKNOWN'


def test_occluded_hand_keeps_last_confirmed_without_blocking_simulation():
    hand = [{'name': '杀', 'suit': 'spade', 'rank': 7}]
    state = stable()
    state.update(frame(1), all_players(1) + [player(1, pid='P3', hand=hand)])
    snapshot = state.update(frame(2), all_players(2) + [player(2, pid='P3', hand=hand)])
    assert not snapshot.critical_gaps
    assert 'P3.hand' not in snapshot.critical_gaps
    assert snapshot.simulation_gaps == ()
    for n in range(3, 60):
        snapshot = state.update(frame(n), all_players(n))
    assert snapshot.slots['P3'].fields['hand'].status == 'CONFIRMED'
    assert 'P3.hand' not in snapshot.simulation_gaps
    assert not snapshot.critical_gaps


def test_observed_state_is_complete_ready_and_serialisable():
    state = stable()
    state.update(frame(1), all_players(1))
    snapshot = state.update(frame(2), all_players(2))
    observed = snapshot.observed_state()
    assert observed.player_facts['P1'].fields['hp'].value == 4
    assert observed.player_facts['P1'].fields['general'].value == 'standard/g1'
    report = assess_world_readiness(observed)
    assert report['status'] == 'PREPARED' and not report['world_constructed']
    json.dumps(to_dict(observed))


def test_opponent_hand_count_is_kept_but_content_stays_unknown():
    state = stable()
    state.update(frame(1), [player(1, pid='P2', hand_count=6)])
    snapshot = state.update(frame(2), [player(2, pid='P2', hand_count=6)])
    assert snapshot.slots['P2'].fields['hand_count'].value == 6
    assert snapshot.slots['P2'].fields['hand'].status == 'UNKNOWN'


def test_visible_cards_produce_deck_pool_constraints():
    hand = [{'name': '杀', 'suit': 'spade', 'rank': 7}]
    state = stable()
    state.update(frame(1), [player(1, pid='P3', hand=hand)])
    snapshot = state.update(frame(2), [player(2, pid='P3', hand=hand)])
    rows = [row for row in snapshot.card_constraints
            if row['face'] == {'name': '杀', 'suit': 'spade', 'rank': 7}]
    assert rows and rows[0]['visible_count'] == 1 and rows[0]['capacity'] >= 1
    assert rows[0]['remaining'] == rows[0]['capacity'] - 1


def test_frame_order_and_session_are_enforced():
    state = stable()
    state.update(frame(5), [])
    assert state.update(frame(5), []) is state.latest
    with pytest.raises(ValueError):
        state.update(frame(4), [])
    with pytest.raises(ValueError):
        state.update(frame(6, session_id='other'), [])


def test_reset_forgets_the_previous_match():
    state = stable()
    state.update(frame(1), [player(1, hp=4)])
    assert state.latest.slots['P1'].fields['hp'].status == 'CONFIRMED'
    state.reset()
    snapshot = state.update(frame(2), [])
    assert snapshot.slots['P1'].fields['hp'].status == 'UNKNOWN'
    assert snapshot.revision == 1


def test_occluded_or_candidate_reads_do_not_change_state():
    state = stable()
    state.update(frame(1), [player(1, hp=4)])
    state.update(frame(2), [player(2, hp=4)])
    occluded = state.update(frame(3), [player(3, hp=1, occluded=True)])
    assert occluded.slots['P1'].fields['hp'].value == 4
    candidate = state.update(frame(4), [player(4, hp=1, status='CANDIDATE')])
    assert candidate.slots['P1'].fields['hp'].value == 4
