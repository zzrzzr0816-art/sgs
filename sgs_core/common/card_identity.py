from sgs_core.paths import PROJECT_ROOT  # noqa: E402
"""Finite configured pool constraints, without assigning physical copy IDs."""
from collections import Counter
import json
from pathlib import Path

from .object_tracker import face_key
from .pipeline_contracts import to_dict


class CardIdentity:
    def __init__(self, copies=None):
        if copies is None:
            copies = json.loads((PROJECT_ROOT / '卡牌数据/golden_2v2.json').read_text(encoding='utf-8'))['copies']
        self.faces = {}
        for card in copies:
            face = {k: card['printed_' + k] for k in ('name', 'suit', 'rank')}
            self.faces.setdefault(face_key(face), []).append(card['catalog_copy_id'])

    def constrain(self, tracks):
        """Only current visible tracks count; historical sightings are not new cards."""
        tracks = tuple(tracks)
        counts = Counter()
        for track in tracks:
            if track.status not in ('CONFIRMED', 'CANDIDATE') or len(track.face_candidates) != 1:
                continue
            if track.face_candidates[0].get('face_status') != 'CONFIRMED':
                continue
            key = face_key(track.face_candidates[0])
            if key is not None:
                counts[key] += 1
        capacities = tuple({'kind': 'FACE_CAPACITY', 'face': json.loads(key),
            'visible_count': count, 'capacity': len(self.faces.get(key, ())),
            'catalog_candidate_ids': list(self.faces.get(key, ())),
            'status': 'CONTRADICTION' if count > len(self.faces.get(key, ())) else 'CANDIDATE',
            'identity_status': 'NOT_CONFIRMED_PHYSICAL_INSTANCE'} for key, count in sorted(counts.items()))
        # Snapshot ownership/region/group alongside pool constraints, so history
        # never consults the mutable current tracker to reconstruct old cards.
        return capacities + tuple({'kind': 'VISUAL_TRACK', **to_dict(track)} for track in tracks)
