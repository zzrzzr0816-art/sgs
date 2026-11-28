from dataclasses import replace
import pytest
from screen_bridge.vision_training import VideoAnnotation, validate_group_splits
from screen_bridge.pipeline_contracts import to_dict


def annotation(**changes):
    return VideoAnnotation(**(dict(video_sha256='a'*64, group_id='match1', split='DEVELOPMENT',
        start_pts_ns=0, end_pts_ns=100, frame_index=0, layout_version='l', bbox=(0, 0, 4, 4),
        visible_fields={'card': None}, occluded=True, review_status='UNREVIEWED',
        annotation_source='human:pending', provenance='SYNTHETIC_FRAME') | changes))


def test_visible_annotation_frozen_provenance_gate():
    row = annotation()
    assert not row.training_eligible
    assert not replace(row, review_status='REVIEWED').training_eligible
    reviewed = replace(row, provenance='REAL_VIDEO', review_status='REVIEWED')
    assert reviewed.training_eligible
    assert not replace(reviewed, split='SEALED_TEST').training_eligible
    with pytest.raises(TypeError):
        row.visible_fields['card'] = 'slash'
    assert to_dict(row)['visible_fields'] == {'card': None}


def test_same_match_clips_must_share_split():
    row = annotation()
    clip = replace(row, video_sha256='b'*64)
    assert validate_group_splits([row, clip]) == {'match1': 'DEVELOPMENT'}
    with pytest.raises(ValueError, match='match_split'):
        validate_group_splits([row, replace(clip, split='SEALED_TEST')])
    with pytest.raises(ValueError, match='video_group'):
        validate_group_splits([row, replace(row, group_id='alias')])


@pytest.mark.parametrize('changes', [dict(video_sha256='x'), dict(group_id=''), dict(start_pts_ns=-1),
    dict(end_pts_ns=-1), dict(frame_index=True), dict(review_status='AUTO_CONFIRMED'), dict(split='RANDOM_FRAME')])
def test_invalid_annotation_rejected(changes):
    with pytest.raises(ValueError):
        annotation(**changes)
