"""V01-only development geometry; no cross-recording calibration claim.

Explicit translation of a visible hand crop onto the old classifier canvas.
No image stretching, rule events, HP classification, identity confirmation or
automatic owner assignment. All output bbox coordinates remain in the recording.
"""
from pathlib import Path
import cv2
import numpy as np
from ..scene_layout import CropTranslation, SceneLayout
from ..pipeline_contracts import Observation

V01_LAYOUT_VERSION = 'v01-recording-432x960/1'
V01_HAND_TRANSLATION = CropTranslation(version='v01-hand-translation/2',
    source_size=(432, 960), source_rect=(0, 814, 300, 950),
    canvas_size=(431, 788), canvas_origin=(6, 637))


def v01_layout():
    """Position slots only: player IDs/teams are caller-supplied, not inferred."""
    return SceneLayout(version=V01_LAYOUT_VERSION, width=432, height=960, regions={
        'RECORDING_TOP': (0, 0, 432, 100),
        'PORTRAIT_TOP': (160, 110, 276, 315),
        'PORTRAIT_LEFT': (10, 366, 128, 570),
        'PORTRAIT_RIGHT': (304, 366, 426, 570),
        'PORTRAIT_SELF': (303, 770, 432, 960),
        'BOARD': (0, 100, 432, 764),
        'SELF_SKILLS': (155, 765, 304, 829),
        'SELF_HAND': (0, 814, 300, 950),
        'PROMPTS_UNCALIBRATED': (70, 570, 370, 765),
    })


class RecordingHandBackend:
    local_only = True
    vision_model_version = 'v01-translated-hand-candidates/2'

    def __init__(self, *, owner):
        if owner not in ('P1', 'P2', 'P3', 'P4'):
            raise ValueError('explicit_player_owner_required')
        self.owner = owner

    def observe(self, packet, layout):
        layout.validate_frame(packet.frame)
        expected = v01_layout()
        if (layout.version, layout.width, layout.height) != (expected.version, expected.width, expected.height):
            raise ValueError('unsupported_recording_layout')
        if layout.regions.get('SELF_HAND') != expected.regions['SELF_HAND']:
            raise ValueError('recording_hand_region_mismatch')
        from ..cards import read_hand
        transform = V01_HAND_TRANSLATION
        canvas = transform.apply(packet.pixels)
        profile = Path(__file__).resolve().parents[1] / 'profiles/wechat_431/profile.json'
        readings = read_hand(canvas, profile)
        geometry_method = 'LEGACY_OVERLAPPING_FAN'
        if not readings:
            from ..cards import reading_gray, read_face, suit_bank
            geometry = sparse_hand_strips(packet.pixels)
            bank = suit_bank(profile) if geometry else None
            clean = reading_gray(canvas) if geometry else None
            boxes = [transform.source_to_canvas((x, y, x+22, y+89)) for x, y in geometry]
            readings = [read_face(clean, {'left': box[0], 'top': box[1],
                'center': [box[0]+10, box[1]+65]}, bank) for box in boxes]
            geometry_method = 'V01_PAIRED_VISIBLE_BORDERS_PARTIAL'
        result = []
        for index, reading in enumerate(readings):
            x, y = reading['left'], reading['top']
            original_box = transform.canvas_to_source((x, y, x+22, y+89))
            face = {key: reading.get(key) for key in ('name', 'suit', 'rank')}
            result.append(Observation(session_id=packet.frame.session_id, frame_id=packet.frame.frame_id,
                observation_id=f'{packet.frame.frame_id}:recording-hand:{index}', region='SELF_HAND',
                object_type='CARD', bbox=original_box,
                status='CANDIDATE' if reading.get('status') == 'RECOGNIZED' else 'UNKNOWN',
                method='LOCAL_CROP_TRANSLATION_HAND', visible_fields={'owner': self.owner, 'face': face},
                candidates=({'face': face, 'raw_reading': reading,
                    'coordinate_transform': transform.version, 'canvas_bbox': (x, y, x+22, y+89),
                    'geometry_method': geometry_method,
                    'score_kind': 'CALIBRATION_ERRORS_NOT_PROBABILITY'},),
                vision_model_version=self.vision_model_version))
        return tuple(result)


def sparse_hand_strips(pixels):
    """Partial sparse-card geometry only; no claim to recover full hand count.

    V01 has 88-90px card borders separated by gaps at low card counts, outside
    the old fan detector's <=80px spacing. Require two long vertical borders at
    the visible top baseline; reject interior art lines with a lower start.
    """
    if pixels.shape != (960, 432, 3) or pixels.dtype != np.uint8:
        raise ValueError('unsupported_sparse_hand_pixels')
    gray = cv2.cvtColor(pixels[825:946, 4:299], cv2.COLOR_BGR2GRAY)
    lines = cv2.HoughLinesP(cv2.Canny(gray, 70, 150), 1, np.pi/180,
                            threshold=35, minLineLength=65, maxLineGap=8)
    if lines is None:
        return ()
    edges = {}
    for x1, y1, x2, y2 in lines[:, 0]:
        top, bottom = min(int(y1), int(y2))+825, max(int(y1), int(y2))+825
        if abs(int(x1)-int(x2)) <= 2 and 830 <= top <= 840 and bottom-top >= 70:
            x = round((int(x1)+int(x2))/2)+4
            edges[x] = min(top, edges.get(x, top))
    candidates = sorted((left, right, min(edges[left], edges[right])-1)
        for left in edges for right in edges if 86 <= right-left <= 91)
    result, last_right = [], -1
    for left, right, top in candidates:
        if left >= last_right:
            result.append((left, top))
            last_right = right
    return tuple(result)
