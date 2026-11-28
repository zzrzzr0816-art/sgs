"""Traceable visible-object annotations; no trainer or strategy labels."""
from dataclasses import dataclass
from collections.abc import Mapping
import re
from sgs_core.common.pipeline_contracts import _bbox, freeze


@dataclass(frozen=True, kw_only=True)
class VideoAnnotation:
    video_sha256: str
    group_id: str
    split: str
    start_pts_ns: int
    end_pts_ns: int
    frame_index: int
    layout_version: str
    bbox: tuple
    visible_fields: dict
    occluded: bool
    review_status: str
    annotation_source: str
    provenance: str
    schema_version: str = 'vision-annotation/1.0'

    def __post_init__(self):
        if self.schema_version != 'vision-annotation/1.0' or not re.fullmatch('[0-9a-f]{64}', self.video_sha256):
            raise ValueError('invalid_annotation_hash_or_version')
        for value in (self.group_id, self.layout_version, self.annotation_source):
            if not isinstance(value, str) or not value.strip():
                raise ValueError('missing_annotation_source_group_or_layout')
        if self.split not in {'DEVELOPMENT', 'VALIDATION', 'SEALED_TEST'}:
            raise ValueError('invalid_dataset_split')
        if any(type(n) is not int or n < 0 for n in (self.start_pts_ns, self.end_pts_ns, self.frame_index)) or self.end_pts_ns < self.start_pts_ns:
            raise ValueError('invalid_annotation_time_or_index')
        if type(self.occluded) is not bool or not isinstance(self.visible_fields, Mapping):
            raise ValueError('invalid_annotation_fields')
        if self.review_status not in {'UNREVIEWED', 'REVIEWED', 'REJECTED'}:
            raise ValueError('invalid_review_status')
        if self.provenance not in {'REAL_VIDEO', 'GENERATED_VIDEO', 'SYNTHETIC_FRAME'}:
            raise ValueError('invalid_annotation_provenance')
        object.__setattr__(self, 'bbox', _bbox(self.bbox))
        object.__setattr__(self, 'visible_fields', freeze(self.visible_fields))

    @property
    def training_eligible(self):
        return self.provenance == 'REAL_VIDEO' and self.review_status == 'REVIEWED' and self.split == 'DEVELOPMENT'


def validate_group_splits(annotations):
    """Reject same match across splits and aliases of one video across groups.

    Human-established complete-match group IDs are required: file hashes alone
    cannot discover that separately exported clips came from the same match.
    """
    groups, videos = {}, {}
    for row in annotations:
        if row.group_id in groups and groups[row.group_id] != row.split:
            raise ValueError('same_match_split_leakage')
        identity = (row.group_id, row.split)
        if row.video_sha256 in videos and videos[row.video_sha256] != identity:
            raise ValueError('same_video_group_or_split_leakage')
        groups[row.group_id], videos[row.video_sha256] = row.split, identity
    return dict(groups)
