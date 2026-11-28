"""Temporal stabilization of per-player screen facts.

A recognition frame is evidence, not state.  This layer keeps the last
confirmed value per field, so one missed, occluded or misread frame never
blanks a value, removes a card or flips equipment.  A change becomes
CONFIRMED only after repeated agreeing observations; simultaneous
contradictory readings become CONFLICT and block simulation until resolved.

The output is a PlayerSlot per seat with per-field status, candidates and the
exact evidence frames.  Opponent hands are never filled in here: only their
hand count and the finite deck pool are known.  A confirmed value does not
expire because a region is occluded or momentarily unreadable; only repeated
agreeing evidence for a different reading can replace it.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
import json

from sgs_core.common.object_tracker import face_key, validate_local_observation
from sgs_core.common.pipeline_contracts import (EvidenceRef, Fact, Frame, ObservedState,
                                 PLAYER_FACT_FIELDS, PlayerSlot, to_dict)

LEGACY_TO_FACT = {'general_id': 'general', 'team': 'faction',
                  'native_skills': 'skills'}
FACT_TO_LEGACY = {'general': 'general_id', 'faction': 'team'}
CONTEXT_FIELDS = ('turn', 'phase', 'window')
ZONE_FIELDS = ('equipment', 'judge_zone', 'marks')

# Fields that must be stable before an action may be simulated.  A hidden
# opponent hand is deliberately not here: it is represented as unknown and
# constrained by the deck pool instead of blocking every decision.
CRITICAL_FIELDS = ('general', 'faction', 'hp', 'max_hp', 'alive', 'hand_count')
SELF_SIMULATION_FIELDS = CRITICAL_FIELDS + ('hand',)


@dataclass(frozen=True)
class FieldPolicy:
    confirm_reads: int = 2
    pending_ttl: int = 12


_POLICIES = {
    'general': FieldPolicy(2),
    'faction': FieldPolicy(2),
    'skills': FieldPolicy(2),
    'max_hp': FieldPolicy(2),
    'seat_id': FieldPolicy(1),
    'alive': FieldPolicy(2),
    'hp': FieldPolicy(2),
    'armor': FieldPolicy(2),
    'hand_count': FieldPolicy(2),
    'hand': FieldPolicy(2),
    'equipment': FieldPolicy(2),
    'judge_zone': FieldPolicy(2),
    'marks': FieldPolicy(2),
}
_CONTEXT_POLICY = FieldPolicy(2)


def _normalise(name, value):
    """Drop display-only noise so the same card does not look like a change."""
    if name == 'hand':
        if not isinstance(value, (list, tuple)):
            return None
        cards = []
        for card in value:
            if isinstance(card, Mapping) and face_key(card) is not None:
                cards.append({key: card[key] for key in ('name', 'suit', 'rank')})
        return cards
    if name in ('equipment', 'judge_zone'):
        if not isinstance(value, (list, tuple)):
            return None
        keys = ('name', 'slot', 'suit', 'rank') if name == 'equipment' else ('name', 'suit', 'rank')
        rows = []
        for row in value:
            if isinstance(row, Mapping) and row.get('name'):
                rows.append({key: row[key] for key in keys if row.get(key) is not None})
        return rows
    if name == 'marks':
        if not isinstance(value, Mapping):
            return None
        return {str(key): int(count) for key, count in value.items()
                if isinstance(count, int) and not isinstance(count, bool)}
    return value


def _identity_key(name, value):
    if value is None:
        return None
    if name == 'hand':
        return tuple(sorted(key for key in (face_key(card) for card in value) if key))
    if name == 'equipment':
        return tuple(sorted(f"{row.get('slot')}|{row.get('name')}" for row in value if isinstance(row, Mapping)))
    if name == 'judge_zone':
        return tuple(sorted(str(row.get('name')) for row in value if isinstance(row, Mapping)))
    if name == 'marks':
        return tuple(sorted(value.items()))
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _span(first, last):
    ids, refs = [first.frame_id], [first.image_ref]
    if last.frame_id != first.frame_id:
        ids.append(last.frame_id)
        refs.append(last.image_ref)
    return EvidenceRef(session_id=first.session_id, frame_ids=tuple(ids),
                       time_domain=first.time_domain, start_ns=first.time_ns,
                       end_ns=last.time_ns, image_refs=tuple(refs))


@dataclass
class _Memory:
    value: object = None
    settled: bool = False
    status: str = 'UNKNOWN'
    evidence: EvidenceRef | None = None
    method: str | None = None
    idle: int = 0
    pending_value: object = None
    pending_count: int = 0
    pending_first: Frame | None = None
    pending_last: Frame | None = None
    pending_method: str | None = None
    reason: str | None = None

    def clear_pending(self):
        self.pending_value = None
        self.pending_count = 0
        self.pending_first = None
        self.pending_last = None
        self.pending_method = None


class CardBudget:
    """Finite configured pool: what is visible, what may still be hidden."""

    def __init__(self, copies=None):
        try:
            from sgs_core.common.card_identity import CardIdentity
            self.faces = CardIdentity(copies).faces
        except (OSError, ValueError, KeyError):
            self.faces = {}

    def summarize(self, faces):
        counts = Counter()
        for face in faces:
            key = face_key(face or {})
            if key is not None:
                counts[key] += 1
        rows = []
        for key, visible in sorted(counts.items()):
            capacity = len(self.faces.get(key, ()))
            rows.append({'kind': 'FACE_POOL', 'face': json.loads(key),
                         'visible_count': visible, 'capacity': capacity,
                         'remaining': max(0, capacity - visible),
                         'status': ('CONTRADICTION' if key in self.faces and visible > capacity
                                    else 'OK' if key in self.faces else 'OUTSIDE_POOL')})
        return tuple(rows)


@dataclass(frozen=True)
class StableSnapshot:
    session_id: str
    revision: int
    frame_id: str
    frame_index: int
    own_seat: str
    ruleset_version: str
    slots: object
    context: object
    blocking_fields: tuple
    critical_gaps: tuple
    simulation_gaps: tuple
    pending: tuple
    card_constraints: tuple = ()

    @property
    def ready(self):
        return not self.critical_gaps

    def compact(self):
        players = {}
        for seat, slot in self.slots.items():
            fields = {}
            for name, fact in slot.fields.items():
                row = {'status': fact.status, 'value': to_dict(fact.value)}
                if fact.candidates:
                    row['candidates'] = [to_dict(candidate) for candidate in fact.candidates]
                if fact.reason:
                    row['reason'] = fact.reason
                if fact.evidence is not None:
                    row['evidence'] = list(fact.evidence.frame_ids)
                fields[name] = row
            players[seat] = {'blocking': list(slot.blocking_fields), 'fields': fields}
        return {'session_id': self.session_id, 'revision': self.revision,
                'frame_id': self.frame_id, 'own_seat': self.own_seat,
                'players': players, 'context': {name: dict(value) for name, value in self.context.items()},
                'blocking_fields': list(self.blocking_fields),
                'critical_gaps': list(self.critical_gaps),
                'simulation_gaps': list(self.simulation_gaps),
                'pending': list(self.pending),
                'card_constraints': [dict(row) for row in self.card_constraints]}

    def observed_state(self):
        players = {}
        for seat, slot in self.slots.items():
            legacy = {}
            for name, fact in slot.fields.items():
                legacy[FACT_TO_LEGACY.get(name, name)] = {
                    'status': fact.status, 'value': to_dict(fact.value),
                    'source': (to_dict(fact.evidence) if fact.evidence is not None else None)}
            players[seat] = legacy
        return ObservedState(session_id=self.session_id, revision=self.revision,
                             frame_id=self.frame_id, players=players,
                             ruleset_version=self.ruleset_version,
                             turn=self.context['turn'], phase=self.context['phase'],
                             window=self.context['window'], player_facts=self.slots,
                             card_constraints=self.card_constraints)


class StableState:
    def __init__(self, *, session_id, ruleset_version, players=('P1', 'P2', 'P3', 'P4'),
                 own_seat='P3'):
        if len(players) != 4 or len(set(players)) != 4:
            raise ValueError('four_unique_player_slots_required')
        if own_seat not in players:
            raise ValueError('own_seat must be one of the player slots')
        self.session_id = session_id
        self.ruleset_version = ruleset_version
        self.players = tuple(players)
        self.own_seat = own_seat
        self.memory = {seat: {name: _Memory() for name in PLAYER_FACT_FIELDS}
                       for seat in self.players}
        self.context = {name: _Memory() for name in CONTEXT_FIELDS}
        self.budget = CardBudget()
        self.frame_index = 0
        self.revision = 0
        self.latest = None
        self._last_frame = None

    # ---- frame ingestion ------------------------------------------------
    def reset(self):
        """Start a new match in the same worker process."""
        self.memory = {seat: {name: _Memory() for name in PLAYER_FACT_FIELDS}
                       for seat in self.players}
        self.context = {name: _Memory() for name in CONTEXT_FIELDS}
        self.frame_index = 0
        self.revision = 0
        self.latest = None
        self._last_frame = None

    def update(self, frame, observations, *, visible_cards=()):
        observations = tuple(observations)
        if frame.session_id != self.session_id:
            raise ValueError('session_mismatch')
        if self._last_frame is not None:
            if frame.frame_id == self._last_frame.frame_id:
                return self.latest
            if (frame.time_domain != self._last_frame.time_domain
                    or frame.time_ns <= self._last_frame.time_ns):
                raise ValueError('non_increasing_frame_time')
        active = {}
        context_read = {}
        for observation in observations:
            validate_local_observation(observation, self.players)
            if observation.occluded or observation.status != 'CONFIRMED':
                continue
            if observation.object_type == 'PLAYER':
                seat = observation.visible_fields['player_id']
                for raw_name, raw_value in (observation.visible_fields.get('fields') or {}).items():
                    if raw_value is None:
                        continue
                    name = LEGACY_TO_FACT.get(raw_name, raw_name)
                    if name not in PLAYER_FACT_FIELDS:
                        continue
                    # Hidden hands are never inferred from a guess: only the
                    # own seat has a physically visible hand panel.
                    if name == 'hand' and seat != self.own_seat:
                        continue
                    value = _normalise(name, raw_value)
                    if value is None:
                        continue
                    active.setdefault((seat, name), []).append((value, observation.method))
            elif observation.object_type == 'CONTEXT':
                for name in CONTEXT_FIELDS:
                    value = observation.visible_fields.get(name)
                    if value is not None:
                        context_read.setdefault(name, []).append((value, observation.method))
        self.frame_index += 1
        for seat in self.players:
            for name, memory in self.memory[seat].items():
                self._age(memory, _POLICIES[name], (seat, name) in active)
        for name, memory in self.context.items():
            self._age(memory, _CONTEXT_POLICY, name in context_read)
        for (seat, name), rows in active.items():
            keys = {_identity_key(name, value) for value, _ in rows}
            if len(keys) > 1:
                self._conflict(self.memory[seat][name], frame, '同一帧出现不一致读数')
            else:
                value, method = rows[0]
                self._observe(seat, name, value, frame, method)
        for name, rows in context_read.items():
            keys = {_identity_key(name, value) for value, _ in rows}
            if len(keys) > 1:
                self._conflict(self.context[name], frame, '同一帧出现不一致读数')
            else:
                self._observe_memory(self.context[name], name, rows[0][0], frame,
                                     rows[0][1], _CONTEXT_POLICY)
        self.revision += 1
        snapshot = self._snapshot(frame, visible_cards)
        self._last_frame = frame
        self.latest = snapshot
        return snapshot

    # ---- memory transitions --------------------------------------------
    def _age(self, memory, policy, observed):
        if observed:
            return
        # An unreadable region is not a fact change.  Occlusion, card
        # animations or a covering prompt only mean "no evidence this frame",
        # so the last confirmed value is kept as CONFIRMED instead of expiring.
        memory.idle += 1
        if memory.pending_count and memory.idle > policy.pending_ttl:
            memory.clear_pending()

    def _observe(self, seat, name, value, frame, method):
        if name == 'equipment':
            value = self._merge_equipment(self.memory[seat][name], value)
        self._observe_memory(self.memory[seat][name], name, value, frame, method,
                             _POLICIES[name])

    @staticmethod
    def _merge_equipment(memory, value):
        """Merge equipment per slot instead of replacing the whole list.

        A status read can see only one of several equipped cards (OCR misses a
        line, a card is highlighted).  A missing row is not a removal: the last
        confirmed row for that slot stays until the area is positively read as
        empty.  An empty observation clears after the usual double agreement.
        """
        if not value:
            return ()
        slots = {}
        for row in (memory.value if memory.settled else ()) or ():
            slots[row.get('slot') or row.get('name')] = row
        for row in value:
            slots[row.get('slot') or row.get('name')] = row
        return tuple(slots.values())

    def _observe_memory(self, memory, name, value, frame, method, policy):
        memory.idle = 0
        key = _identity_key(name, value)
        if memory.settled and _identity_key(name, memory.value) == key:
            memory.status = 'CONFIRMED'
            memory.reason = None
            memory.clear_pending()
            return
        if not memory.settled and memory.status != 'CONFLICT':
            # First acquisition is used immediately; only later changes need
            # repeated agreement.  A missed frame never removes this value.
            memory.value = value
            memory.settled = True
            memory.status = 'CONFIRMED'
            memory.evidence = _span(frame, frame)
            memory.method = method
            memory.clear_pending()
            return
        if memory.status == 'CONFLICT':
            memory.reason = None
            memory.status = 'CONFIRMED' if memory.settled else 'UNKNOWN'
            memory.clear_pending()
        if memory.pending_count and _identity_key(name, memory.pending_value) == key:
            memory.pending_count += 1
            memory.pending_last = frame
        else:
            memory.pending_count = 1
            memory.pending_value = value
            memory.pending_first = frame
            memory.pending_last = frame
            memory.pending_method = method
        if memory.pending_count >= policy.confirm_reads:
            memory.value = memory.pending_value
            memory.settled = True
            memory.status = 'CONFIRMED'
            memory.evidence = _span(memory.pending_first, memory.pending_last)
            memory.method = memory.pending_method
            memory.reason = None
            memory.clear_pending()

    def _conflict(self, memory, frame, reason):
        memory.status = 'CONFLICT'
        memory.reason = reason
        if memory.evidence is None:
            memory.evidence = _span(frame, frame)
        memory.clear_pending()

    # ---- snapshot -------------------------------------------------------
    def _field_fact(self, seat, name, memory, policy):
        if memory.status == 'CONFLICT':
            return Fact(field_name=name, status='CONFLICT', value=memory.value,
                        evidence=memory.evidence, method=memory.method,
                        reason=memory.reason or '读数冲突',
                        ruleset_version=self.ruleset_version)
        if memory.settled:
            candidates = ()
            if memory.pending_count:
                candidates = ({'value': to_dict(memory.pending_value),
                               'agreement': memory.pending_count,
                               'required': policy.confirm_reads},)
            return Fact(field_name=name, status='CONFIRMED', value=memory.value,
                        candidates=candidates, evidence=memory.evidence,
                        method=memory.method, ruleset_version=self.ruleset_version)
        if memory.pending_count:
            return Fact(field_name=name, status='CANDIDATE',
                        candidates=({'value': to_dict(memory.pending_value),
                                     'agreement': memory.pending_count,
                                     'required': policy.confirm_reads},),
                        evidence=_span(memory.pending_first, memory.pending_last),
                        method=memory.pending_method)
        return Fact(field_name=name, status='UNKNOWN')

    def _context_fact(self, memory, policy):
        if memory.status == 'CONFLICT':
            return {'status': 'CONFLICT', 'value': memory.value, 'candidates': (),
                    'evidence': to_dict(memory.evidence) if memory.evidence else None,
                    'reason': memory.reason or '读数冲突'}
        if memory.settled:
            candidates = ()
            if memory.pending_count:
                candidates = ({'value': memory.pending_value,
                               'agreement': memory.pending_count,
                               'required': policy.confirm_reads},)
            return {'status': 'CONFIRMED',
                    'value': memory.value, 'candidates': candidates,
                    'evidence': to_dict(memory.evidence) if memory.evidence else None}
        if memory.pending_count:
            return {'status': 'CANDIDATE', 'value': None,
                    'candidates': ({'value': memory.pending_value,
                                    'agreement': memory.pending_count,
                                    'required': policy.confirm_reads},),
                    'evidence': to_dict(_span(memory.pending_first, memory.pending_last))}
        return {'status': 'UNKNOWN', 'value': None, 'candidates': (), 'evidence': None}

    def _snapshot(self, frame, visible_cards):
        slots = {}
        for seat in self.players:
            facts = {name: self._field_fact(seat, name, self.memory[seat][name], policy)
                     for name, policy in _POLICIES.items()}
            slots[seat] = PlayerSlot.from_facts(seat, facts)
        context = {name: self._context_fact(memory, _CONTEXT_POLICY)
                   for name, memory in self.context.items()}
        blocking, critical, gaps, pending = [], [], [], []
        for seat in self.players:
            slot = slots[seat]
            blocking.extend(f'{seat}.{name}' for name in slot.blocking_fields)
            names = SELF_SIMULATION_FIELDS if seat == self.own_seat else CRITICAL_FIELDS
            for name in names:
                fact = slot.fields[name]
                if fact.status != 'CONFIRMED':
                    gaps.append(f'{seat}.{name}')
                if name in CRITICAL_FIELDS and fact.status != 'CONFIRMED':
                    critical.append(f'{seat}.{name}')
                if fact.candidates:
                    pending.append(f'{seat}.{name} 待确认 {len(fact.candidates)}')
        for name, fact in context.items():
            if fact['status'] != 'CONFIRMED':
                gaps.append(name)
            if fact['candidates']:
                pending.append(f'{name} 待确认')
        faces = list(visible_cards)
        for seat in self.players:
            for name in ('hand', 'equipment', 'judge_zone'):
                memory = self.memory[seat][name]
                if memory.settled and memory.status != 'CONFLICT':
                    faces.extend(memory.value)
        snapshot = StableSnapshot(session_id=self.session_id, revision=self.revision,
                                  frame_id=frame.frame_id, frame_index=self.frame_index,
                                  own_seat=self.own_seat,
                                  ruleset_version=self.ruleset_version,
                                  slots=slots, context=context,
                                  blocking_fields=tuple(blocking),
                                  critical_gaps=tuple(critical),
                                  simulation_gaps=tuple(gaps),
                                  pending=tuple(pending),
                                  card_constraints=self.budget.summarize(faces))
        return snapshot
