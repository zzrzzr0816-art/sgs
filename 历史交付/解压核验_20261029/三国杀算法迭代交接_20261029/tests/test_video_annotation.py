from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import pytest

from screen_bridge.pipeline_contracts import to_dict
from screen_bridge.video_annotation import (ManualVideoAnnotation, annotation_from_dict,
    load_annotations, validate_annotations, validate_annotation_groups,
    comparison_frames, reference_event, FACT_KEYS)


def payload():
    facts = {k: {'status': 'UNKNOWN', 'value': None, 'frame_indices': []} for k in FACT_KEYS}
    for key, value, refs in [('event_type', 'HP_CHANGED', [30, 60]), ('subject', 'RIGHT', [30, 60]),
                             ('hp_before', 3, [30]), ('hp_after', 2, [60])]:
        facts[key] = {'status': 'CONFIRMED', 'value': value, 'frame_indices': refs}
    return dict(annotation_id='a', video_sha256='a' * 64, annotator='synthetic-reviewer',
        review_status='REVIEWED', split='DEVELOPMENT', group_id=None, group_verified=False,
        layout_version='layout', width=432, height=960, segment_start_pts_ns=0,
        segment_end_pts_ns=3_000_000_000, start_pts_ns=1_000_000_000, end_pts_ns=2_000_000_000,
        bbox=[315, 457, 330, 515], frames=[dict(frame_index=30, pts_ns=1_000_000_000, image_ref='f30.png'),
            dict(frame_index=60, pts_ns=2_000_000_000, image_ref='f60.png')], facts=facts)


def validate(label, **kw):
    return validate_annotations([label], **(dict(video_sha256='a' * 64,
        frame_pts_ns={30: 1_000_000_000, 60: 2_000_000_000}, duration_ns=3_000_000_000,
        image_size=(432, 960)) | kw))


def test_reviewed_manual_label_stays_nonautomatic_ungrouped_not_training():
    label = annotation_from_dict(payload())
    assert validate(label) == (label,)
    assert not label.training_eligible and label.group_id is None
    assert label.accepted_fields == ('event_type', 'hp_after', 'hp_before', 'subject')
    event = reference_event(label, session_id='s')
    assert event.rule_event_id is None and event.actor is None and event.targets == ()
    assert event.fields['facts']['cause']['status'] == 'UNKNOWN'
    assert not event.fields['automatic_recognition']
    assert comparison_frames(label, session_id='s')[0].pts_ns == 1_000_000_000


def test_immutable_and_detached_payload():
    source = payload()
    label = annotation_from_dict(source)
    source['facts']['hp_before']['value'] = 99
    assert label.facts['hp_before']['value'] == 3
    with pytest.raises(TypeError):
        label.facts['hp_before']['value'] = 99
    exported = label.to_payload()
    exported['facts']['hp_before']['value'] = 99
    assert annotation_from_dict(label.to_payload()) == label


@pytest.mark.parametrize('changes', [dict(review_status='UNREVIEWED'), dict(review_status='REJECTED'),
    dict(split='VALIDATION'), dict(group_verified=False)])
def test_training_requires_reviewed_verified_development_group(changes):
    label = annotation_from_dict(payload() | dict(group_id='match', group_verified=True) | changes)
    assert not label.training_eligible
    assert replace(label, group_verified=True, group_id='match', review_status='REVIEWED', split='DEVELOPMENT').training_eligible
    if label.review_status != 'REVIEWED':
        assert label.accepted_fields == ()
        with pytest.raises(ValueError):
            reference_event(label, session_id='s')


@pytest.mark.parametrize('changes', [dict(source='GENERATED_VIDEO'), dict(annotation_source='AUTOMATIC'),
    dict(video_sha256='invalid'), dict(segment_end_pts_ns=16_000_000_000), dict(start_pts_ns=0),
    dict(bbox=[0, 0, 500, 960]), dict(width=0), dict(group_verified=True), dict(frames=[]),
    dict(end_pts_ns=4_000_000_000)])
def test_invalid_source_time_bbox_or_references_rejected(changes):
    with pytest.raises(ValueError):
        annotation_from_dict(payload() | changes)


@pytest.mark.parametrize('kw', [dict(video_sha256='b' * 64), dict(duration_ns=2_000_000_000),
    dict(image_size=(960, 432)), dict(frame_pts_ns={30: 1_000_000_001, 60: 2_000_000_000}),
    dict(frame_pts_ns={30: 1_000_000_000})])
def test_import_requires_original_hash_pts_size_duration(kw):
    with pytest.raises(ValueError):
        validate(annotation_from_dict(payload()), **kw)


def test_candidate_unknown_cannot_claim_accepted_and_no_unknown_defaults():
    source = payload()
    source['facts']['hp_before']['status'] = 'CANDIDATE'
    label = annotation_from_dict(source)
    assert 'hp_before' not in label.accepted_fields
    with pytest.raises(ValueError):
        annotation_from_dict(source | dict(accepted_fields=['event_type', 'hp_before']))
    source['facts']['cause']['value'] = 'DAMAGE'
    with pytest.raises(ValueError):
        annotation_from_dict(source)
    missing = payload()
    del missing['facts']['materials']
    with pytest.raises(ValueError):
        annotation_from_dict(missing)


def test_confirmed_fact_requires_listed_frame_and_no_metadata_forgery():
    source = payload()
    source['facts']['hp_after']['frame_indices'] = [999]
    with pytest.raises(ValueError):
        annotation_from_dict(source)
    for metadata in [dict(training_eligible=True), dict(automatic_recognition=True)]:
        with pytest.raises(ValueError):
            annotation_from_dict(payload() | metadata)


@pytest.mark.parametrize('key,value', [('materials', 'a red card'), ('targets', 'RIGHT'),
    ('virtual_use', 'converted slash'), ('cause', 'damage'), ('hp_after', True)])
def test_free_text_cannot_replace_structured_label_fields(key, value):
    source = payload()
    source['facts'][key] = {'status': 'CONFIRMED', 'value': value, 'frame_indices': [60]}
    with pytest.raises(ValueError):
        annotation_from_dict(source)


def test_group_split_leakage_even_across_different_videos():
    a = annotation_from_dict(payload() | dict(group_id='match', group_verified=True))
    b = replace(a, annotation_id='b', video_sha256='b' * 64, split='SEALED_TEST')
    with pytest.raises(ValueError, match='same_match_split_leakage'):
        validate_annotation_groups([a, b])
    with pytest.raises(ValueError, match='same_video_group_or_split_leakage'):
        validate_annotation_groups([a, replace(a, group_id='other')])


def test_load_hashes_actual_local_bytes_and_checks_reference_metadata(tmp_path):
    video = tmp_path / 'source.bin'
    video.write_bytes(b'synthetic bytes, not a real video')
    source = payload() | dict(video_sha256=hashlib.sha256(video.read_bytes()).hexdigest())
    labels = tmp_path / 'labels.json'
    labels.write_text(json.dumps([source]), encoding='utf-8')
    args = dict(video_path=video, frame_pts_ns={30: 1_000_000_000, 60: 2_000_000_000},
                duration_ns=3_000_000_000, image_size=(432, 960))
    assert len(load_annotations(labels, **args)) == 1
    video.write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash_mismatch'):
        load_annotations(labels, **args)


def test_v01_real_manual_label_import_and_unknown_cause():
    root = Path(__file__).resolve().parents[1]
    evidence = root / '模拟日志/协作开发/state/real-video-annotation'
    video = root / 'video/06b592915bd41c9602c3ab9258446797.mp4'
    if not video.exists():
        pytest.skip('user-provided V01 not present')
    index = json.loads((evidence / 'event_frame_index.json').read_text(encoding='utf-8'))
    labels = load_annotations(evidence / 'V01-labels.json', video_path=video,
        frame_pts_ns={r['frame_index']: r['pts_ns'] for r in index['frames']},
        duration_ns=217_466_333_000, image_size=(432, 960))
    label, = labels
    assert label.facts['hp_before']['value'] == 3 and label.facts['hp_after']['value'] == 2
    assert label.facts['cause']['value'] is None and not label.training_eligible
    assert label.facts['materials']['status'] == 'UNKNOWN'
    assert not label.to_payload()['automatic_recognition']


def test_hp_changed_equal_endpoints_without_intermediate_changes_rejected():
    source = payload()
    source['facts']['hp_after']['value'] = 3
    with pytest.raises(ValueError, match='distinct_endpoints'):
        annotation_from_dict(source)


@pytest.mark.parametrize('bad_ref', [30.0, True, 60.0])
def test_fact_frame_indices_require_strict_nonbool_integers(bad_ref):
    source = payload()
    source['facts']['hp_before']['frame_indices'] = [bad_ref]
    with pytest.raises(ValueError, match='unlisted_frame'):
        annotation_from_dict(source)


def test_exact_exec002_real_label_mutations_rejected_without_changing_original():
    root = Path(__file__).resolve().parents[1]
    path = root / '模拟日志/协作开发/state/real-video-annotation/V01-labels.json'
    original = path.read_bytes()
    row = json.loads(original)[0]
    for mutation in ('same_hp', 'float_index'):
        altered = deepcopy(row)
        if mutation == 'same_hp':
            altered['facts']['hp_after']['value'] = 3
        else:
            altered['facts']['hp_before']['frame_indices'] = [2055.0]
        with pytest.raises(ValueError):
            annotation_from_dict(altered)
    assert annotation_from_dict(row).facts['hp_after']['value'] == 2
    assert path.read_bytes() == original
