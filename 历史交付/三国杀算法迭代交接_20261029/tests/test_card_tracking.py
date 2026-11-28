import pytest
from screen_bridge.pipeline_contracts import Frame, Observation
from screen_bridge.object_tracker import ObjectTracker
from screen_bridge.card_identity import CardIdentity


def frame(n, **kw):
    return Frame(**(dict(session_id='s', frame_id=f'f{n}', source='TEST', pts_ns=n,
        layout_version='l', image_ref=f'{n}.png', width=100, height=100) | kw))


def card(n, i, name='杀', **kw):
    return Observation(**(dict(session_id='s', frame_id=f'f{n}', observation_id=f'o{n}:{i}',
        object_type='CARD', region='SELF_HAND', bbox=(i * 10, 0, i * 10 + 9, 20),
        method='SYNTHETIC', status='CONFIRMED', visible_fields={
            'owner': 'P3', 'face': {'name': name, 'suit': 'club', 'rank': 8}}) | kw))


def current(tracks, n):
    return [t for t in tracks if t.last_frame_id == f'f{n}' and t.status != 'STALE']


def test_unique_faces_survive_position_reorder():
    tracker = ObjectTracker()
    a = current(tracker.update(frame(1), [card(1, 0), card(1, 1, '闪')]), 1)
    b = current(tracker.update(frame(2), [card(2, 0, '闪'), card(2, 1)]), 2)
    assert a[0].track_id == tracker.last_assignments['o2:1']
    assert a[1].track_id == tracker.last_assignments['o2:0']
    assert all(t.identity_kind == 'VISUAL_TRACK' for t in b)


def test_identical_faces_keep_group_without_arbitrary_identity_reuse():
    tracker = ObjectTracker()
    a = current(tracker.update(frame(1), [card(1, 0), card(1, 1)]), 1)
    b = current(tracker.update(frame(2), [card(2, 1), card(2, 0)]), 2)
    assert {t.track_id for t in a}.isdisjoint(t.track_id for t in b)
    assert len({t.equivalence_group for t in a + b}) == 1
    assert all(t.status == 'CANDIDATE' for t in a + b)


@pytest.mark.parametrize('interruption', ['absent', 'occluded', 'dropped'])
def test_interrupted_tracks_never_silently_reidentify(interruption):
    tracker = ObjectTracker()
    first = tracker.update(frame(1), [card(1, 0)])[0]
    if interruption == 'dropped':
        result = tracker.update(frame(2, dropped_before=1), [card(2, 0)])
    else:
        tracker.update(frame(2), [] if interruption == 'absent' else [card(2, 0, occluded=True)])
        result = tracker.update(frame(3), [card(3, 0)])
    assert next(t for t in result if t.track_id == first.track_id).status == 'STALE'
    assert [t for t in result if t.status == 'CONFIRMED'][0].track_id != first.track_id


def test_stream_duplicate_and_mismatch_rejected_transactionally():
    tracker = ObjectTracker()
    tracker.update(frame(1), [card(1, 0)])
    for f, obs in [(frame(1), []), (frame(2, session_id='other'), []),
                   (frame(2, pts_ns=None, capture_monotonic_ns=2), []),
                   (frame(2, window_id='different-window'), []),
                   (frame(2, layout_version='other'), []), (frame(2), [card(2, 0), card(2, 0)])]:
        with pytest.raises(ValueError):
            tracker.update(f, obs)
    assert tracker.gate.last.frame_id == 'f1'
    assert current(tracker.update(frame(2), [card(2, 0)]), 2)[0].track_id.endswith(':1')


def test_capacity_reports_impossible_face_count_without_assigning_copies():
    tracker = ObjectTracker()
    tracks = tracker.update(frame(1), [card(1, 0), card(1, 1)])
    identity = CardIdentity([{'printed_name': '杀', 'printed_suit': 'club',
                              'printed_rank': 8, 'catalog_copy_id': 'only-copy'}])
    constraint = identity.constrain(tracks)[0]
    assert constraint['status'] == 'CONTRADICTION'
    assert constraint['visible_count'] == 2 and constraint['capacity'] == 1
    assert constraint['identity_status'] == 'NOT_CONFIRMED_PHYSICAL_INSTANCE'
    # Stale sightings are not counted again on a later frame.
    tracks = tracker.update(frame(2), [card(2, 0)])
    assert identity.constrain(tracks)[0]['visible_count'] == 1


def test_uncertain_face_does_not_assert_capacity_violation():
    tracker = ObjectTracker()
    tracks = tracker.update(frame(1), [card(1, 0, status='CANDIDATE')])
    constraints = CardIdentity([]).constrain(tracks)
    assert all(c['kind'] != 'FACE_CAPACITY' for c in constraints)
    assert constraints[0]['kind'] == 'VISUAL_TRACK'


def test_configured_pool_loads_without_claiming_instances():
    assert sum(map(len, CardIdentity().faces.values())) == 160
