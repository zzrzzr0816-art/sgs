"""Reviewed video reference labels, separate from automatic recognition output.

Schema manual-video-event/1.0. Raw frame indices/PTS must be checked against
an independently decoded/probed source index; image file names are not timing.
"""
from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from sgs_core.common.pipeline_contracts import EvidenceRef, Frame, ObservedEvent, _bbox, freeze, to_dict
from .vision_training import validate_group_splits

FACT_KEYS = frozenset({'event_type', 'subject', 'hp_before', 'hp_after', 'actor',
    'targets', 'materials', 'virtual_use', 'parent_event_id', 'cause', 'general_id'})
SPLITS = {'DEVELOPMENT', 'VALIDATION', 'SEALED_TEST'}


def _integer(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f'invalid_{name}')


@dataclass(frozen=True, kw_only=True)
class ManualVideoAnnotation:
    annotation_id: str
    video_sha256: str
    annotator: str
    review_status: str
    split: str
    group_id: str | None
    group_verified: bool
    layout_version: str
    width: int
    height: int
    segment_start_pts_ns: int
    segment_end_pts_ns: int
    start_pts_ns: int
    end_pts_ns: int
    bbox: tuple
    frames: tuple[Mapping, ...]
    facts: Mapping
    source: str = 'REAL_VIDEO'
    annotation_source: str = 'MANUAL_VISUAL_REVIEW'
    schema_version: str = 'manual-video-event/1.0'

    def __post_init__(self):
        if self.schema_version != 'manual-video-event/1.0' or self.source != 'REAL_VIDEO' or self.annotation_source != 'MANUAL_VISUAL_REVIEW':
            raise ValueError('invalid_manual_label_source')
        if not isinstance(self.video_sha256, str) or not re.fullmatch('[0-9a-f]{64}', self.video_sha256):
            raise ValueError('invalid_video_hash')
        for value in (self.annotation_id, self.annotator, self.layout_version):
            if not isinstance(value, str) or not value.strip():
                raise ValueError('missing_annotation_identity')
        if self.group_id is not None and (not isinstance(self.group_id, str) or not self.group_id.strip()):
            raise ValueError('invalid_group_id')
        if type(self.group_verified) is not bool or (self.group_verified and self.group_id is None):
            raise ValueError('verified_group_requires_id')
        if self.review_status not in {'UNREVIEWED', 'REVIEWED', 'REJECTED'} or self.split not in SPLITS:
            raise ValueError('invalid_review_or_split')
        for key in ('width', 'height', 'segment_start_pts_ns', 'segment_end_pts_ns', 'start_pts_ns', 'end_pts_ns'):
            _integer(getattr(self, key), key)
        if not self.width or not self.height:
            raise ValueError('invalid_image_dimensions')
        if not (self.segment_start_pts_ns <= self.start_pts_ns <= self.end_pts_ns <= self.segment_end_pts_ns):
            raise ValueError('label_outside_segment')
        if self.segment_end_pts_ns - self.segment_start_pts_ns > 15_000_000_000:
            raise ValueError('annotation_segment_exceeds_15_seconds')
        box = _bbox(self.bbox)
        if box[2] > self.width or box[3] > self.height:
            raise ValueError('bbox_outside_image')
        object.__setattr__(self, 'bbox', box)
        if not self.frames or len(self.frames) > 60:
            raise ValueError('invalid_evidence_frame_count')
        indices, times = [], []
        for row in self.frames:
            if not isinstance(row, Mapping):
                raise ValueError('invalid_frame_reference')
            _integer(row.get('frame_index'), 'frame_index')
            _integer(row.get('pts_ns'), 'frame_pts')
            if not isinstance(row.get('image_ref'), str) or not row['image_ref'].strip():
                raise ValueError('missing_frame_image_reference')
            indices.append(row['frame_index']); times.append(row['pts_ns'])
        if indices != sorted(set(indices)) or times != sorted(set(times)):
            raise ValueError('non_increasing_frame_references')
        if times[0] != self.start_pts_ns or times[-1] != self.end_pts_ns:
            raise ValueError('evidence_endpoints_mismatch')
        if not isinstance(self.facts, Mapping) or set(self.facts) != FACT_KEYS:
            raise ValueError('all_visible_and_unknown_fields_required')
        for key, fact in self.facts.items():
            if not isinstance(fact, Mapping) or fact.get('status') not in {'CONFIRMED', 'UNKNOWN', 'CANDIDATE'} or 'value' not in fact:
                raise ValueError('invalid_label_fact')
            status, value = fact['status'], fact['value']
            if (status == 'UNKNOWN') != (value is None):
                raise ValueError('unknown_must_be_null')
            refs = fact.get('frame_indices', ())
            if not isinstance(refs, (list, tuple)) or any(type(i) is not int or i < 0 or i not in indices for i in refs):
                raise ValueError('fact_references_unlisted_frame')
            if status == 'CONFIRMED' and not refs:
                raise ValueError('confirmed_fact_requires_frame_evidence')
            if key in {'hp_before', 'hp_after'} and value is not None and type(value) is not int:
                raise ValueError('invalid_hp_value')
            if key in {'actor', 'subject', 'general_id', 'parent_event_id'} and value is not None:
                if not isinstance(value, str) or not value.strip():
                    raise ValueError('invalid_entity_reference')
            if key == 'targets' and value is not None:
                if not isinstance(value, (tuple, list)) or any(not isinstance(v, str) or not v.strip() for v in value):
                    raise ValueError('invalid_structured_targets')
            if key == 'materials' and value is not None:
                if not isinstance(value, (tuple, list)) or any(not isinstance(v, Mapping) for v in value):
                    raise ValueError('invalid_structured_materials')
            if key in {'virtual_use', 'cause'} and value is not None and not isinstance(value, Mapping):
                raise ValueError('invalid_structured_use_or_cause')
        if self.facts['event_type']['value'] not in {'HP_CHANGED', 'USE_CARD', 'RESPONSE', 'CARD_MOVE', None}:
            raise ValueError('unsupported_visual_label_event')
        if self.facts['event_type']['value'] == 'HP_CHANGED':
            before, after = self.facts['hp_before'], self.facts['hp_after']
            if (before['status'] == after['status'] == 'CONFIRMED'
                    and before['value'] == after['value']):
                # This schema describes one change, not a sequence returning to
                # the same endpoint. A compound sequence needs separate labels.
                raise ValueError('hp_changed_requires_distinct_endpoints')
        object.__setattr__(self, 'frames', freeze(self.frames))
        object.__setattr__(self, 'facts', freeze(self.facts))

    @property
    def accepted_fields(self):
        return tuple(sorted(k for k, f in self.facts.items() if self.review_status == 'REVIEWED' and f['status'] == 'CONFIRMED'))

    @property
    def training_eligible(self):
        return (self.review_status == 'REVIEWED' and self.group_verified and self.group_id is not None
                and self.split == 'DEVELOPMENT' and bool(self.accepted_fields))

    def to_payload(self):
        return {**to_dict(self), 'accepted_fields': list(self.accepted_fields),
                'training_eligible': self.training_eligible, 'automatic_recognition': False}


def annotation_from_dict(payload):
    payload = dict(payload)
    derived = {k: payload.pop(k) for k in ('accepted_fields', 'training_eligible', 'automatic_recognition') if k in payload}
    label = ManualVideoAnnotation(**payload)
    expected = label.to_payload()
    if any(derived[k] != expected[k] for k in derived):
        raise ValueError('derived_label_metadata_mismatch')
    return label


def validate_annotation_groups(labels):
    """Same complete-match groups follow vision_training split semantics."""
    grouped, videos = [], {}
    for label in labels:
        identity = (label.group_id, label.split)
        if label.video_sha256 in videos and videos[label.video_sha256] != identity:
            raise ValueError('same_video_group_or_split_leakage')
        videos[label.video_sha256] = identity
        if label.group_id is not None:
            grouped.append(label)
    return validate_group_splits(grouped)


def validate_annotations(labels, *, video_sha256, frame_pts_ns, duration_ns, image_size):
    """frame_pts_ns is the trusted original decoded-frame-index -> PTS index."""
    labels = tuple(labels)
    seen = set()
    for label in labels:
        if label.annotation_id in seen:
            raise ValueError('duplicate_annotation_id')
        seen.add(label.annotation_id)
        if label.video_sha256 != video_sha256:
            raise ValueError('source_video_hash_mismatch')
        if (label.width, label.height) != tuple(image_size) or label.segment_end_pts_ns > duration_ns:
            raise ValueError('source_dimensions_or_duration_mismatch')
        for row in label.frames:
            if row['frame_index'] not in frame_pts_ns or frame_pts_ns[row['frame_index']] != row['pts_ns']:
                raise ValueError('original_frame_pts_mismatch')
    validate_annotation_groups(labels)
    return labels


def load_annotations(path, *, video_path, frame_pts_ns, duration_ns, image_size):
    """Import local labels and verify source bytes. Never invokes OCR or APIs."""
    if str(video_path).startswith(('\\\\', '//')):
        raise ValueError('network_video_path_forbidden')
    digest = hashlib.sha256()
    with Path(video_path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    payload = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    labels = [annotation_from_dict(row) for row in payload]
    return validate_annotations(labels, video_sha256=digest.hexdigest(), frame_pts_ns=frame_pts_ns,
        duration_ns=duration_ns, image_size=image_size)


def comparison_frames(label, *, session_id):
    return tuple(Frame(session_id=session_id, frame_id=f'{label.video_sha256}:{row["frame_index"]}',
        source='VIDEO', layout_version=label.layout_version, image_ref=row['image_ref'],
        width=label.width, height=label.height, pts_ns=row['pts_ns']) for row in label.frames)


def reference_event(label, *, session_id):
    """Explicit manual reference for evaluation; not an automatic observation."""
    if label.review_status != 'REVIEWED' or 'event_type' not in label.accepted_fields:
        raise ValueError('reviewed_event_type_required')
    frames = comparison_frames(label, session_id=session_id)
    return ObservedEvent(session_id=session_id, event_id=f'manual:{label.annotation_id}',
        event_type=label.facts['event_type']['value'], status='CONFIRMED',
        evidence=EvidenceRef(session_id=session_id, frame_ids=tuple(f.frame_id for f in frames),
            image_refs=tuple(f.image_ref for f in frames), time_domain='VIDEO_PTS',
            start_ns=label.start_pts_ns, end_ns=label.end_pts_ns),
        fields={'annotation_source': label.annotation_source, 'annotator': label.annotator,
            'facts': to_dict(label.facts), 'automatic_recognition': False,
            'training_eligible': label.training_eligible})
