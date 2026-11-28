"""Tests for the read-only blind-annotation assistant.

Everything here runs on synthetic frames written to a temporary directory, so no
user image, label or batch manifest is read or written. The checks cover the
three things the assistant must never get wrong: candidates are marked as
candidates, unknown layouts produce no candidates at all, and the generated page
carries one row per analysed image.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

import gen_batch_assist_report as assist  # noqa: E402


def synthetic_frame(width=432, height=960, face=True, cards=True):
    frame = np.full((height, width, 3), 55, np.uint8)
    cv2.rectangle(frame, (0, 0), (width, int(height * 0.45)), (120, 110, 90), -1)
    if face:
        cv2.rectangle(frame, (200, 300), (232, 340), (150, 130, 110), -1)
    if cards:
        # Own-hand cards: bright 44x111 faces in the bottom strip, as measured on the
        # 432x960 frames of this batch.
        for index in range(6):
            x = 11 + index * 44
            cv2.rectangle(frame, (x, 832), (x + 44, 943), (235, 235, 235), -1)
    for index in range(4):
        top = 480 + index * 6
        cv2.rectangle(frame, (8 + index * 12, top), (24 + index * 12, top + 18), (90, 90, 90), -1)
    return frame


def make_batch(tmp_path, frames, labeled_dir=None):
    batch = tmp_path / 'batch'
    images = batch / 'images'
    images.mkdir(parents=True)
    rows = []
    for index, frame in enumerate(frames):
        name = 'frame_%02d.png' % index
        cv2.imwrite(str(images / name), frame)
        rows.append({'file': name, 'video_id': 'V%02d' % (index % 2), 'source_video': 'X.mp4',
                     'requested_seconds': float(index), 'width': frame.shape[1],
                     'height': frame.shape[0], 'annotation_status': 'UNREVIEWED'})
    manifest = {'batch': batch.name, 'images': rows, 'remote_model_calls': 0,
                'training_eligible': False}
    if labeled_dir is not None:
        manifest['labeled_dir'] = labeled_dir
    (batch / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False),
                                         encoding='utf-8')
    return batch


def test_candidates_are_never_training_labels(tmp_path):
    batch = make_batch(tmp_path, [synthetic_frame()])
    report = assist.build_report(batch, tmp_path / 'out', make_thumbnails=False)
    assert report['candidate_status'] == 'CANDIDATE'
    assert report['candidate_method'] == 'AUTO_ASSIST_GEOMETRY'
    assert report['automatic_recognition'] is False
    assert report['training_eligible'] is False
    assert report['remote_model_calls'] == 0
    payload = assist.candidates_payload(report)
    assert payload['training_eligible'] is False
    assert payload['note']


def test_unknown_layout_yields_no_candidates(tmp_path):
    batch = make_batch(tmp_path, [synthetic_frame(width=800, height=600)])
    report = assist.build_report(batch, tmp_path / 'out', make_thumbnails=False)
    row = report['images'][0]
    assert row['layout_version'].startswith('unknown_layout')
    assert row['portraits'] == [] and row['hand_cards'] == []
    assert report['totals']['without_any_candidate'] == 1


def test_hand_cards_from_bright_card_faces(tmp_path):
    batch = make_batch(tmp_path, [synthetic_frame()])
    report = assist.build_report(batch, tmp_path / 'out', make_thumbnails=False)
    row = report['images'][0]
    assert row['layout_version'] == 'wechat_432x960'
    assert len(row['hand_cards']) >= 4
    for card in row['hand_cards']:
        x0, y0, x1, y1 = card['bbox']
        assert x1 - x0 >= 8 and y1 - y0 >= 8
        assert 0 <= x0 < x1 <= 432 and 0 <= y0 < y1 <= 960
        assert card['source'].startswith('bright_card_face')


def test_merged_card_block_is_split_and_flagged(tmp_path):
    frame = synthetic_frame(cards=False)
    # One wide bright block where six cards touch: 264 px at 44 px per card.
    cv2.rectangle(frame, (11, 832), (275, 943), (235, 235, 235), -1)
    batch = make_batch(tmp_path, [frame])
    report = assist.build_report(batch, tmp_path / 'out', make_thumbnails=False)
    row = report['images'][0]
    assert row['suspicious_overlaps'] >= 2
    assert all(card['source'] == 'bright_card_face_split' for card in row['hand_cards'])
    for card in row['hand_cards']:
        assert card['confidence_note']


def test_unknown_layout_yields_no_candidates(tmp_path):
    batch = make_batch(tmp_path, [synthetic_frame(width=800, height=600)])
    report = assist.build_report(batch, tmp_path / 'out', make_thumbnails=False)
    row = report['images'][0]
    assert row['layout_version'].startswith('unknown_layout')
    assert row['portraits'] == [] and row['hand_cards'] == []
    assert report['totals']['without_any_candidate'] == 1


def test_portrait_detection_is_off_for_this_footage():
    # The cascade was measured to fire only on UI text and ornaments on this batch, so
    # the assistant must propose no portrait rather than a plausible-looking wrong box.
    assert assist.PORTRAIT_DETECTION_ENABLED is False
    assert assist.portrait_candidates([[75, 873, 125, 923]], 432, 960) == []
    assert assist.portrait_candidates([[41, 520, 112, 591]], 432, 960) == []


def test_portrait_geometry_is_correct_for_a_real_face(monkeypatch):
    # The geometry stays under test so it is ready for a detector that does fire.
    # The face position mirrors a real seat panel on this footage (left seat, y~520).
    monkeypatch.setattr(assist, 'PORTRAIT_DETECTION_ENABLED', True)
    found = assist.portrait_candidates([[41, 520, 112, 591]], 432, 960)
    assert found
    x0, y0, x1, y1 = found[0]['bbox']
    assert x0 <= 41 and y0 <= 520 and x1 >= 112 and y1 >= 591
    assert 0 <= x0 and 0 <= y0 and x1 <= 432 and y1 <= 960
    # A face in the top strip is the enemy panel above the seats rather than a seated
    # player, a face inside the card strip is card art, and a huge box on the
    # background artwork is not a seat either.
    assert assist.portrait_candidates([[200, 150, 244, 194]], 432, 960) == []
    assert assist.portrait_candidates([[75, 873, 125, 923]], 432, 960) == []
    assert assist.portrait_candidates([[137, 325, 347, 535]], 432, 960) == []


def test_face_rows_converts_detector_output_to_corners():
    # detectMultiScale returns (x, y, width, height); the rest of the pipeline needs
    # corner boxes, and confusing the two is what produced screen-sized candidates.
    assert assist.face_rows([[75, 873, 50, 50]]) == [[75, 873, 125, 923]]


def test_page_has_one_section_per_image_and_totals(tmp_path):
    batch = make_batch(tmp_path, [synthetic_frame(), synthetic_frame(cards=False)])
    report = assist.build_report(batch, tmp_path / 'out', make_thumbnails=False)
    page = assist.render_html(report)
    assert page.count('class="shot"') == 2
    assert 'frame_00.png' in page and 'frame_01.png' in page
    assert '候选不是真值' in page
    assert str(report['batch']) in page


def test_limit_only_truncates_analysis(tmp_path):
    batch = make_batch(tmp_path, [synthetic_frame() for _ in range(3)])
    report = assist.build_report(batch, tmp_path / 'out', limit=2, make_thumbnails=False)
    assert report['image_total'] == 3
    assert report['analyzed_total'] == 2
    assert len(report['images']) == 2


def test_write_outputs_round_trip(tmp_path):
    batch = make_batch(tmp_path, [synthetic_frame()])
    out = tmp_path / 'out'
    report = assist.build_report(batch, out, make_thumbnails=False)
    assist.write_outputs(report, out)
    summary = json.loads((out / 'assist_report.json').read_text(encoding='utf-8'))
    candidates = json.loads((out / 'assist_candidates.json').read_text(encoding='utf-8'))
    assert summary['schema'] == 'annotation-assist-report/1.0'
    assert candidates['schema'] == 'annotation-assist-candidates/1.0'
    assert len(summary['images']) == len(candidates['images']) == 1
    assert (out / 'assist_report.html').read_text(encoding='utf-8').startswith('<!DOCTYPE html>')


def test_batch_manifest_is_not_modified(tmp_path):
    batch = make_batch(tmp_path, [synthetic_frame()])
    before = (batch / 'manifest.json').read_bytes()
    report = assist.build_report(batch, tmp_path / 'out', make_thumbnails=False)
    assist.write_outputs(report, tmp_path / 'out')
    assert (batch / 'manifest.json').read_bytes() == before


def test_missing_images_directory_returns_error(tmp_path, capsys):
    code = assist.main(['--batch', str(tmp_path / 'nope'), '--out', str(tmp_path / 'out')])
    assert code == 1
    assert '不存在' in capsys.readouterr().out


@pytest.mark.parametrize('name', ['assist_report.html', 'assist_report.json',
                                  'assist_candidates.json'])
def test_main_writes_expected_files(tmp_path, name):
    batch = make_batch(tmp_path, [synthetic_frame()])
    out = tmp_path / 'out'
    assert assist.main(['--batch', str(batch), '--out', str(out), '--no-thumbnails']) == 0
    assert (out / name).is_file()
