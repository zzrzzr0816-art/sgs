import numpy as np
import pytest
from pathlib import Path
import json
from dataclasses import replace
from screen_bridge.video_source import DecodedFrame
from screen_bridge.pipeline_contracts import Frame
from screen_bridge.scene_layout import SceneLayout
from screen_bridge.vision_backends import TemplateBackend, CalibratedHandBackend, observe_local
from screen_bridge.pipeline_contracts import Observation


def setup():
    pixels = np.random.default_rng(1).integers(0, 255, (12, 16, 3), dtype=np.uint8)
    frame = Frame(session_id='s', frame_id='f', source='TEST', pts_ns=0,
        layout_version='l', image_ref='synthetic', width=16, height=12)
    layout = SceneLayout(version='l', width=16, height=12, regions={'hand': (0, 0, 16, 12)})
    return DecodedFrame(frame, pixels), layout


def test_template_candidate_and_version_not_probability():
    packet, layout = setup()
    backend = TemplateBackend({'hand': {'a': packet.pixels[:6, :6]}}, version='test/1')
    row, = observe_local(backend, packet, layout)
    assert row.status == 'CANDIDATE' and row.visible_fields['candidate_label'] == 'a'
    assert row.candidates[0]['score_kind'] == 'NCC_NOT_PROBABILITY'
    assert row.vision_model_version == 'test/1'


def test_tied_templates_stay_unknown():
    packet, layout = setup()
    template = packet.pixels[:6, :6]
    backend = TemplateBackend({'hand': {'a': template, 'b': template}}, version='test/1')
    row, = observe_local(backend, packet, layout)
    assert row.status == 'UNKNOWN' and row.visible_fields['candidate_label'] is None


def test_remote_backend_and_constant_template_refused():
    packet, layout = setup()
    backend = TemplateBackend({'hand': {'a': packet.pixels[:6, :6]}}, version='test/1')
    backend.local_only = False
    with pytest.raises(ValueError, match='local'):
        observe_local(backend, packet, layout)
    with pytest.raises(ValueError, match='constant'):
        TemplateBackend({'hand': {'a': np.zeros((3, 3), np.uint8)}}, version='test/1')


@pytest.mark.parametrize('box,accepted', [((3, 3, 6, 6), True), ((2, 2, 10, 10), True),
    ((1, 3, 6, 6), False), ((3, 1, 6, 6), False), ((3, 3, 11, 6), False),
    ((3, 3, 6, 11), False), ((3, 3, 17, 6), False)])
def test_backend_subbox_inside_region_required(box, accepted):
    packet, _ = setup()
    layout = SceneLayout(version='l', width=16, height=12, regions={'hand': (2, 2, 10, 10)})
    class Backend:
        local_only = True
        vision_model_version = 'subbox/1'
        def observe(self, packet, layout):
            return (Observation(session_id='s', frame_id='f', observation_id='o', region='hand',
                object_type='CARD', bbox=box, status='CANDIDATE', method='SYNTHETIC_TEST',
                visible_fields={}, vision_model_version=self.vision_model_version),)
    if accepted:
        assert observe_local(Backend(), packet, layout)[0].bbox == box
    else:
        with pytest.raises(ValueError):
            observe_local(Backend(), packet, layout)


def calibrated_packet():
    frame = Frame(session_id='s', frame_id='s:0', source='TEST', pts_ns=0,
        layout_version=CalibratedHandBackend.layout_version, image_ref='synthetic', width=431, height=788)
    layout = SceneLayout(version=frame.layout_version, width=431, height=788,
                         regions={'SELF_HAND': CalibratedHandBackend.hand_rect})
    return DecodedFrame(frame, np.zeros((788, 431, 3), np.uint8)), layout


def test_calibrated_hand_mapping_candidate_and_raw_errors(monkeypatch):
    packet, layout = calibrated_packet()
    raw = {'left': 18, 'top': 656, 'name': 'slash', 'suit': 'heart', 'rank': 7,
        'status': 'RECOGNIZED', 'rank_error': .04, 'suit_error': .03,
        'alternatives': [{'name': 'slash', 'error': .02}]}
    monkeypatch.setattr('screen_bridge.cards.read_hand', lambda image, profile: [raw])
    row, = observe_local(CalibratedHandBackend(owner='P2'), packet, layout)
    from screen_bridge.object_tracker import validate_local_observation
    validate_local_observation(row)
    assert row.object_type == 'CARD' and row.status == 'CANDIDATE'
    assert row.visible_fields['owner'] == 'P2'
    assert dict(row.visible_fields['face']) == {'name': 'slash', 'suit': 'heart', 'rank': 7}
    assert row.bbox == (18, 656, 40, 745)
    assert row.candidates[0]['raw_reading']['rank_error'] == .04
    raw['rank_error'] = .99
    assert row.candidates[0]['raw_reading']['rank_error'] == .04
    raw.update(status='UNKNOWN', name=None)
    unknown, = observe_local(CalibratedHandBackend(owner='P1'), packet, layout)
    assert unknown.status == 'UNKNOWN' and unknown.visible_fields['face']['name'] is None


def test_calibrated_hand_requires_owner_and_calibrated_geometry(monkeypatch):
    packet, layout = calibrated_packet()
    calls = []
    monkeypatch.setattr('screen_bridge.cards.read_hand', lambda *args: calls.append(args) or [])
    with pytest.raises(TypeError):
        CalibratedHandBackend()
    with pytest.raises(ValueError):
        CalibratedHandBackend(owner=None)
    bad = SceneLayout(version='other', width=431, height=788, regions=dict(layout.regions))
    wrong_frame = replace(packet.frame, layout_version='other')
    with pytest.raises(ValueError, match='uncalibrated'):
        observe_local(CalibratedHandBackend(owner='P4'), DecodedFrame(wrong_frame, packet.pixels), bad)
    small = SceneLayout(version=layout.version, width=431, height=788,
                        regions={'SELF_HAND': (15, 637, 200, 766)})
    with pytest.raises(ValueError, match='excludes'):
        observe_local(CalibratedHandBackend(owner='P4'), packet, small)
    missing = SceneLayout(version=layout.version, width=431, height=788,
                          regions={'other': CalibratedHandBackend.hand_rect})
    with pytest.raises(ValueError, match='missing_hand_region'):
        observe_local(CalibratedHandBackend(owner='P4'), packet, missing)
    tiny_packet, _ = setup()
    tiny_packet = DecodedFrame(replace(tiny_packet.frame, layout_version=layout.version), tiny_packet.pixels)
    tiny_layout = SceneLayout(version=layout.version, width=16, height=12, regions={'SELF_HAND': (0, 0, 16, 12)})
    with pytest.raises(ValueError, match='uncalibrated'):
        observe_local(CalibratedHandBackend(owner='P4'), tiny_packet, tiny_layout)
    assert calls == []


def test_existing_three_images_are_calibration_only():
    root = Path(__file__).resolve().parents[1]
    labels = json.loads((root / 'screen_bridge/profiles/wechat_431/card_labels.json').read_text(encoding='utf-8'))
    assert labels['training_eligible'] is False
    packet, layout = calibrated_packet()
    count = 0
    import cv2
    for source in labels['sources']:
        image = cv2.imdecode(np.frombuffer((root / source['image']).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        rows = observe_local(CalibratedHandBackend(owner='P4'), DecodedFrame(packet.frame, image), layout)
        assert [dict(row.visible_fields['face']) for row in rows] == [
            {key: card[key] for key in ('name', 'suit', 'rank')} for card in source['cards']]
        assert all(row.status == 'CANDIDATE' and row.visible_fields['owner'] == 'P4' for row in rows)
        count += len(rows)
    assert len(labels['sources']) == 3 and count == 15
