"""Local recognizer contract and deterministic template baseline.

Third-party implementations require separate runtime network auditing; declaring
local_only is a contract constraint, not a sandbox or proof about plugins.
"""
from typing import Protocol
from pathlib import Path
import cv2
import numpy as np
from ..pipeline_contracts import Observation, validate_observation_frame


class LocalVisionBackend(Protocol):
    local_only: bool
    vision_model_version: str

    def observe(self, packet, layout) -> tuple[Observation, ...]: ...


def observe_local(backend: LocalVisionBackend, packet, layout):
    if backend.local_only is not True or not backend.vision_model_version.strip():
        raise ValueError('local_versioned_backend_required')
    layout.validate_frame(packet.frame)
    observations = tuple(backend.observe(packet, layout))
    for row in observations:
        validate_observation_frame(row, packet.frame)
        if row.region not in layout.regions:
            raise ValueError('backend_region_mismatch')
        x1, y1, x2, y2 = layout.regions[row.region]
        bx1, by1, bx2, by2 = row.bbox
        if not (x1 <= bx1 < bx2 <= x2 and y1 <= by1 < by2 <= y2):
            raise ValueError('backend_region_mismatch')
        if row.vision_model_version != backend.vision_model_version:
            raise ValueError('backend_version_mismatch')
    return observations


class CalibratedHandBackend:
    """Thin read_hand adapter for the existing 431x788 calibration only.

    The caller must explicitly bind a player to this verified layout. Geometry
    describes the visible 22x89 text strip, not a guessed full card rectangle.
    Calibration matches remain candidates, with raw errors retained verbatim.
    """
    local_only = True
    vision_model_version = 'calibrated-hand/wechat_431/1'
    layout_version = 'wechat_431/1'
    hand_rect = (15, 637, 298, 766)

    def __init__(self, *, owner, region='SELF_HAND'):
        if owner not in ('P1', 'P2', 'P3', 'P4'):
            raise ValueError('explicit_player_owner_required')
        if not isinstance(region, str) or not region.strip():
            raise ValueError('missing_hand_region')
        self.owner, self.region = owner, region

    def observe(self, packet, layout):
        layout.validate_frame(packet.frame)
        if (layout.version, layout.width, layout.height) != (self.layout_version, 431, 788):
            raise ValueError('uncalibrated_hand_layout')
        if self.region not in layout.regions:
            raise ValueError('missing_hand_region')
        region = layout.regions[self.region]
        hx1, hy1, hx2, hy2 = self.hand_rect
        if not (region[0] <= hx1 and region[1] <= hy1 and hx2 <= region[2] and hy2 <= region[3]):
            raise ValueError('hand_region_excludes_calibration')
        from ..cards import read_hand
        profile = Path(__file__).resolve().parents[1] / 'profiles/wechat_431/profile.json'
        readings = read_hand(packet.pixels, profile)
        result = []
        for index, reading in enumerate(readings):
            left, top = reading['left'], reading['top']
            box = (left, top, left + 22, top + 89)
            if not (region[0] <= box[0] < box[2] <= region[2] and region[1] <= box[1] < box[3] <= region[3]):
                raise ValueError('calibrated_card_outside_region')
            face = {key: reading.get(key) for key in ('name', 'suit', 'rank')}
            result.append(Observation(session_id=packet.frame.session_id, frame_id=packet.frame.frame_id,
                observation_id=f'{packet.frame.frame_id}:calibrated-hand:{index}', region=self.region,
                object_type='CARD', bbox=box,
                status='CANDIDATE' if reading.get('status') == 'RECOGNIZED' else 'UNKNOWN',
                method='LOCAL_CALIBRATED_HAND', visible_fields={'owner': self.owner, 'face': face},
                candidates=({'owner': self.owner, 'face': face, 'raw_reading': reading,
                    'score_kind': 'CALIBRATION_ERRORS_NOT_PROBABILITY'},),
                vision_model_version=self.vision_model_version))
        return tuple(result)


class TemplateBackend:
    """Per-region candidate scores; even a high score does not assert identity.

    templates maps region -> label -> uint8 gray/BGR patch. Constant patches
    are invalid for normalized correlation. No rule legality inferred.
    """
    local_only = True

    def __init__(self, templates, *, version, minimum_score=0.94, minimum_margin=0.03):
        if not version.strip() or not 0 <= minimum_score <= 1 or not 0 < minimum_margin <= 2:
            raise ValueError('invalid_template_configuration')
        self.vision_model_version = version
        self.minimum_score, self.minimum_margin = minimum_score, minimum_margin
        self._templates = {}
        for region, labels in templates.items():
            if not labels:
                raise ValueError('empty_region_templates')
            self._templates[region] = {}
            for label, image in labels.items():
                if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.size == 0:
                    raise ValueError('invalid_template_pixels')
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
                if gray.ndim != 2 or gray.std() < 3:
                    raise ValueError('constant_or_invalid_template')
                self._templates[region][label] = gray.copy()

    def observe(self, packet, layout):
        layout.validate_frame(packet.frame)
        gray = cv2.cvtColor(packet.pixels, cv2.COLOR_BGR2GRAY)
        rows = []
        for region, templates in self._templates.items():
            box = layout.regions[region]
            x1, y1, x2, y2 = box
            crop = gray[y1:y2, x1:x2]
            scores = []
            for label, template in templates.items():
                if template.shape[0] > crop.shape[0] or template.shape[1] > crop.shape[1]:
                    raise ValueError('template_outside_region')
                score = float(cv2.matchTemplate(crop, template, cv2.TM_CCOEFF_NORMED).max())
                scores.append({'label': label, 'score': score, 'score_kind': 'NCC_NOT_PROBABILITY'})
            scores.sort(key=lambda row: (-row['score'], row['label']))
            margin = scores[0]['score'] - (scores[1]['score'] if len(scores) > 1 else -1)
            accepted = scores[0]['score'] >= self.minimum_score and margin >= self.minimum_margin
            rows.append(Observation(session_id=packet.frame.session_id, frame_id=packet.frame.frame_id,
                observation_id=f'{packet.frame.frame_id}:template:{region}', region=region,
                object_type='TEMPLATE_CANDIDATE', bbox=box, status='CANDIDATE' if accepted else 'UNKNOWN',
                method='LOCAL_TEMPLATE_NCC', candidates=tuple(scores),
                visible_fields={'candidate_label': scores[0]['label'] if accepted else None},
                vision_model_version=self.vision_model_version))
        return tuple(rows)
