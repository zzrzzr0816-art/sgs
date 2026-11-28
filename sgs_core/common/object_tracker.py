"""Conservative local observations and visual identity; never server card IDs."""
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
import hashlib
import json

from .pipeline_contracts import CardTrack, freeze, validate_observation_frame

PLAYER_FIELDS = frozenset(('hp', 'max_hp', 'alive', 'general_id', 'team', 'seat_id',
    'hand_count', 'hand', 'equipment', 'judge_zone', 'armor', 'marks', 'usage_counter',
    'native_skills', 'granted_skills', 'temporary_skills', 'disabled_skills'))


def validate_local_observation(obs, players=('P1', 'P2', 'P3', 'P4')):
    """Schema state-observation/1.0. REGION_CHANGE is intentionally ignored."""
    f = obs.visible_fields
    if obs.object_type == 'PLAYER':
        if f.get('player_id') not in players or not isinstance(f.get('fields'), Mapping):
            raise ValueError('invalid_player_observation')
        if set(f['fields']) - PLAYER_FIELDS:
            raise ValueError('unknown_player_field')
        for key, value in f['fields'].items():
            if value is None:
                continue
            if key in ('hp', 'max_hp', 'hand_count', 'armor', 'seat_id') and type(value) is not int:
                raise ValueError('invalid_numeric_player_field')
            if key in ('max_hp', 'hand_count', 'armor') and value < 0:
                raise ValueError('negative_player_resource')
            if key == 'alive' and type(value) is not bool:
                raise ValueError('invalid_alive')
            if key == 'hand':
                if not isinstance(value, (tuple, list)):
                    raise ValueError('invalid_visible_hand')
                for card in value:
                    if (not isinstance(card, Mapping)
                            or not isinstance(card.get('name'), str) or not card['name'].strip()
                            or not isinstance(card.get('suit'), str) or not card['suit'].strip()
                            or type(card.get('rank')) not in (str, int)):
                        raise ValueError('invalid_visible_hand_face')
    elif obs.object_type == 'CARD':
        if f.get('owner') is not None and f['owner'] not in players:
            raise ValueError('invalid_card_owner')
        if not isinstance(f.get('face', {}), Mapping):
            raise ValueError('invalid_card_face')
    elif obs.object_type == 'CONTEXT':
        if set(f) - {'turn', 'phase', 'window'}:
            raise ValueError('unknown_context_field')
    elif obs.object_type == 'ACTION':
        if not isinstance(f.get('action_id'), str) or not f['action_id'].strip():
            raise ValueError('missing_action_id')
        if f.get('kind') not in ('USE_CARD', 'RESPONSE', 'CARD_MOVE'):
            raise ValueError('unknown_visual_action_kind')
        if f.get('actor') is not None and f['actor'] not in players:
            raise ValueError('invalid_action_actor')
        if not isinstance(f.get('targets', ()), (tuple, list)) or any(t not in players for t in f.get('targets', ())):
            raise ValueError('invalid_action_target')
        if 'rule_event_id' in f:
            raise ValueError('visual_action_cannot_assert_rule_timing')
        if not isinstance(f.get('materials', ()), (tuple, list)):
            raise ValueError('invalid_action_materials')
        for material in f.get('materials', ()):
            if (not isinstance(material, Mapping) or not material.get('source_region')
                    or not (material.get('track_id') or material.get('equivalence_group'))):
                raise ValueError('material_requires_region_and_identity_reference')
            if any(key in material and (not isinstance(material[key], str) or not material[key].strip())
                   for key in ('source_region', 'track_id', 'equivalence_group')):
                raise ValueError('invalid_material_reference')
        if f.get('parent_event_id') is not None and (not isinstance(f['parent_event_id'], str)
                                                    or not f['parent_event_id'].strip()):
            raise ValueError('invalid_parent_event_reference')
        if f.get('parent_event_id') == f"{obs.session_id}:action:{f['action_id']}":
            raise ValueError('self_causal_action')
        if f.get('virtual_use') is not None and not isinstance(f['virtual_use'], Mapping):
            raise ValueError('invalid_virtual_use')
    elif obs.object_type != 'REGION_CHANGE':
        raise ValueError('unsupported_observation_type')


class FrameGate:
    """Validate a complete batch before committing stream order/dedup state."""
    def __init__(self, players=('P1', 'P2', 'P3', 'P4')):
        self.players = tuple(players)
        self.last = None
        self.frame_ids = set()
        self.observation_ids = set()

    def check(self, frame, observations):
        if frame.frame_id in self.frame_ids:
            raise ValueError('duplicate_frame')
        if self.last is not None:
            old = self.last
            if (old.session_id, old.source, old.time_domain, old.layout_version, old.window_id, old.width, old.height) != (
                    frame.session_id, frame.source, frame.time_domain, frame.layout_version, frame.window_id, frame.width, frame.height):
                raise ValueError('stream_or_layout_changed')
            if frame.time_ns <= old.time_ns:
                raise ValueError('non_increasing_frame_time')
        ids, field_ids = set(), set()
        for obs in observations:
            validate_observation_frame(obs, frame)
            if obs.observation_id in ids or obs.observation_id in self.observation_ids:
                raise ValueError('duplicate_observation')
            ids.add(obs.observation_id)
            validate_local_observation(obs, self.players)
            if obs.object_type in ('PLAYER', 'CONTEXT'):
                prefix = obs.visible_fields.get('player_id', 'context')
                keys = obs.visible_fields['fields'] if obs.object_type == 'PLAYER' else obs.visible_fields
                for key in keys:
                    if (prefix, key) in field_ids:
                        raise ValueError('conflicting_field_observations')
                    field_ids.add((prefix, key))

    def commit(self, frame, observations):
        self.frame_ids.add(frame.frame_id)
        self.observation_ids.update(o.observation_id for o in observations)
        self.last = frame


def face_key(face):
    if not all(face.get(k) is not None for k in ('name', 'suit', 'rank')):
        return None
    return json.dumps({k: face[k] for k in ('name', 'suit', 'rank')}, sort_keys=True, ensure_ascii=False)


class ObjectTracker:
    def __init__(self, *, players=('P1', 'P2', 'P3', 'P4')):
        self.gate = FrameGate(players)
        self.tracks = {}
        self._keys = {}
        self._number = 0
        self.last_assignments = freeze({})

    def update(self, frame, observations):
        observations = tuple(observations)
        self.gate.check(frame, observations)
        cards = [o for o in observations if o.object_type == 'CARD']
        keys = [(o.visible_fields.get('owner'), o.region, face_key(o.visible_fields.get('face', {}))) for o in cards]
        counts = Counter(keys)
        old = {}
        if not frame.dropped_before:
            for tid, track in self.tracks.items():
                if track.status == 'CONFIRMED':
                    old.setdefault(self._keys[tid], []).append(tid)
        self.tracks = {tid: replace(t, status='STALE') for tid, t in self.tracks.items()}
        assignments = {}
        for obs, key in zip(cards, keys):
            # Same-face positions cannot establish physical identity. Keep a
            # group, but allocate new tracks rather than arbitrarily swapping IDs.
            reusable = old.get(key, [])
            confirmed = obs.status == 'CONFIRMED' and not obs.occluded and key[2] is not None
            tid = reusable[0] if confirmed and counts[key] == 1 and len(reusable) == 1 else None
            if tid is None:
                self._number += 1
                tid = f'{frame.session_id}:track:{self._number}'
            group = None
            if key[2] is not None:
                group = f'{frame.session_id}:face:' + hashlib.sha256(key[2].encode()).hexdigest()[:16]
            face = obs.visible_fields.get('face', {})
            candidates = ({**face, 'face_status': 'CONFIRMED' if confirmed else obs.status},) if face else obs.candidates
            status = 'STALE' if obs.occluded else obs.status
            if status == 'CONFIRMED' and (not confirmed or counts[key] > 1 or len(reusable) > 1):
                status = 'CANDIDATE'
            self.tracks[tid] = CardTrack(session_id=frame.session_id, track_id=tid,
                region=obs.region, owner=key[0], last_frame_id=frame.frame_id, status=status,
                face_candidates=candidates, equivalence_group=group)
            self._keys[tid] = key
            assignments[obs.observation_id] = tid
        self.last_assignments = freeze(assignments)
        self.gate.commit(frame, observations)
        return tuple(self.tracks.values())
