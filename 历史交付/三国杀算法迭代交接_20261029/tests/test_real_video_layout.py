"""Synthetic contract tests; real V01 development measurements live in evidence."""
from dataclasses import replace
import cv2
import numpy as np
import pytest

from screen_bridge.scene_layout import CropTranslation, SceneLayout
from screen_bridge.pipeline_contracts import Frame
from screen_bridge.video_source import DecodedFrame
from screen_bridge.vision_backends import CalibratedHandBackend, observe_local
from screen_bridge.vision_backends.recording_layout import (
    RecordingHandBackend, v01_layout, V01_HAND_TRANSLATION, sparse_hand_strips,
)


def packet():
    layout = v01_layout()
    frame = Frame(session_id='v', frame_id='v:0', source='TEST', pts_ns=123456,
        layout_version=layout.version, image_ref='synthetic:original', width=432, height=960)
    return DecodedFrame(frame, np.zeros((960, 432, 3), np.uint8))


def test_crop_translation_has_no_resampling_and_roundtrips():
    transform = V01_HAND_TRANSLATION
    image = np.random.default_rng(1).integers(0, 255, (960, 432, 3), dtype=np.uint8)
    canvas = transform.apply(image)
    assert canvas.shape == (788, 431, 3)
    assert np.array_equal(canvas[637:773, 6:306], image[814:950, :300])
    assert np.all(canvas[:637] == 160)
    for box in [(10, 831, 32, 920), (108, 834, 130, 923), (0, 814, 300, 950)]:
        assert transform.canvas_to_source(transform.source_to_canvas(box)) == box
    assert transform.source_to_canvas((10, 831, 32, 920)) == (16, 654, 38, 743)
    with pytest.raises(ValueError, match='real_crop'):
        transform.canvas_to_source((0, 0, 10, 10))
    with pytest.raises(ValueError, match='real_crop'):
        transform.source_to_canvas((299, 900, 310, 950))


@pytest.mark.parametrize('changes', [dict(source_rect=(0, 0, 433, 960)),
    dict(canvas_origin=(300, 637)), dict(source_rect=(10.5, 814, 300, 950)),
    dict(source_size=(432, 0)), dict(source_rect=(4, 3, 2, 1))])
def test_invalid_transform_geometry(changes):
    values = dict(version='x', source_size=(432, 960), source_rect=(0, 814, 300, 950),
                  canvas_size=(431, 788), canvas_origin=(6, 637))
    with pytest.raises(ValueError):
        CropTranslation(**(values | changes))


def test_old_calibration_rejects_recording_geometry():
    with pytest.raises(ValueError, match='uncalibrated'):
        observe_local(CalibratedHandBackend(owner='P2'), packet(), v01_layout())


def test_recording_backend_preserves_original_bbox_pts_and_errors(monkeypatch):
    raw = {'left': 16, 'top': 654, 'name': 'visible-label', 'suit': 'heart', 'rank': 7,
        'status': 'RECOGNIZED', 'rank_error': .04, 'alternatives': []}
    monkeypatch.setattr('screen_bridge.cards.read_hand', lambda *args: [raw])
    item = packet()
    row, = observe_local(RecordingHandBackend(owner='P4'), item, v01_layout())
    assert row.bbox == (10, 831, 32, 920)
    assert row.status == 'CANDIDATE' and row.visible_fields['owner'] == 'P4'
    assert row.frame_id == item.frame.frame_id and item.frame.pts_ns == 123456
    assert row.candidates[0]['raw_reading']['rank_error'] == .04
    assert row.candidates[0]['coordinate_transform'] == V01_HAND_TRANSLATION.version
    raw.update(status='UNKNOWN', name=None)
    unknown, = observe_local(RecordingHandBackend(owner='P4'), item, v01_layout())
    assert unknown.status == 'UNKNOWN' and unknown.visible_fields['face']['name'] is None


def test_recording_backend_rejects_wrong_layout_owner_and_crop(monkeypatch):
    item, layout = packet(), v01_layout()
    with pytest.raises(TypeError):
        RecordingHandBackend()
    with pytest.raises(ValueError):
        RecordingHandBackend(owner='unknown')
    wrong = SceneLayout(version='other', width=432, height=960, regions=dict(layout.regions))
    with pytest.raises(ValueError, match='unsupported_recording_layout'):
        observe_local(RecordingHandBackend(owner='P2'), DecodedFrame(replace(item.frame,
            layout_version='other'), item.pixels), wrong)
    regions = dict(layout.regions) | {'SELF_HAND': (0, 810, 300, 950)}
    wrong = SceneLayout(version=layout.version, width=432, height=960, regions=regions)
    with pytest.raises(ValueError, match='hand_region_mismatch'):
        observe_local(RecordingHandBackend(owner='P2'), item, wrong)
    monkeypatch.setattr('screen_bridge.cards.read_hand', lambda *args: [
        {'left': 0, 'top': 0, 'name': None, 'status': 'UNKNOWN'}])
    with pytest.raises(ValueError, match='real_crop'):
        observe_local(RecordingHandBackend(owner='P2'), item, layout)


def test_sparse_border_detector_handles_large_gap_without_inferring_faces():
    image = np.zeros((960, 432, 3), np.uint8)
    for x in (10, 108):
        cv2.rectangle(image, (x, 832), (x+88, 942), (245, 245, 245), -1)
    points = sparse_hand_strips(image)
    assert len(points) == 2
    assert all(abs(x-expected) <= 2 and 830 <= y <= 835 for (x, y), expected in zip(points, (10, 108)))
    assert sparse_hand_strips(np.zeros_like(image)) == ()


def test_sparse_fallback_remains_candidate_and_maps_back(monkeypatch):
    monkeypatch.setattr('screen_bridge.cards.read_hand', lambda *args: [])
    monkeypatch.setattr('screen_bridge.vision_backends.recording_layout.sparse_hand_strips', lambda *args: ((108, 834),))
    monkeypatch.setattr('screen_bridge.cards.suit_bank', lambda *args: {})
    monkeypatch.setattr('screen_bridge.cards.read_face', lambda gray, box, bank: dict(box,
        name=None, suit='heart', rank=1, status='UNKNOWN', rank_error=.5))
    row, = observe_local(RecordingHandBackend(owner='P1'), packet(), v01_layout())
    assert row.bbox == (108, 834, 130, 923) and row.status == 'UNKNOWN'
    assert row.candidates[0]['geometry_method'] == 'V01_PAIRED_VISIBLE_BORDERS_PARTIAL'
