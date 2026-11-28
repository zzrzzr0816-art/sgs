"""Turn confirmed snapshot deltas into standard rule events.

A recognition frame is evidence, not an event.  This assembler only emits an
event when a field transitioned from one CONFIRMED value to another CONFIRMED
value and the two readings are backed by evidence frames.  Missed, occluded,
stale or contradictory frames never emit anything, so one noisy frame cannot
advance the rule layer.

Where the visible evidence fixes the standard timing, the event carries a
``rule_event_id`` from ``世界模型.timing.EVENTS``.  Where it does not (for
example "hand count went down" without knowing whether the card was used,
discarded or transferred), the event keeps the observable delta and leaves the
rule timing unset instead of guessing.
"""
from __future__ import annotations

from collections import Counter

from .pipeline_contracts import EvidenceRef, ObservedEvent, to_dict

_EQUIPMENT_ADD = 'AFTER_EQUIP'
_EQUIPMENT_REMOVE = 'BEFORE_EQUIP'
_JUDGE_ADD = 'DELAYED_TRICK_BEGIN'
_JUDGE_REMOVE = 'DELAYED_TRICK_END'
_SCALAR_FIELDS = {
    'hp': ('HP_CHANGED', 'HP_CHANGE', 'hp'),
    'max_hp': ('MAX_HP_CHANGED', 'MAX_HP_CHANGED', 'max_hp'),
    'armor': ('ARMOR_CHANGED', None, 'armor'),
    'faction': ('FACTION_CHANGED', None, 'faction'),
    'general': ('CHARACTER_CHANGED', 'CHARACTER_CHANGED', 'general'),
    'skills': ('SKILLS_CHANGED', None, 'skills'),
    'hand_count': ('HAND_COUNT_CHANGED', None, 'hand_count'),
}


def _identity(name, value):
    if value is None:
        return None
    if name == 'hand':
        return tuple(sorted((card.get('name'), card.get('suit'), card.get('rank'))
                            for card in value))
    if name == 'equipment':
        return tuple(sorted((row.get('slot'), row.get('name'),
                             row.get('suit'), row.get('rank')) for row in value))
    if name == 'judge_zone':
        return tuple(sorted((row.get('name'), row.get('suit'), row.get('rank'))
                            for row in value))
    if name == 'marks':
        return tuple(sorted((str(key), count) for key, count in value.items()))
    if name == 'skills':
        return tuple(sorted(str(item) for item in value))
    return value


def _merge_evidence(first, last):
    if first is None:
        return last
    if last is None:
        return first
    if first.session_id != last.session_id or first.time_domain != last.time_domain:
        return last
    return EvidenceRef(session_id=first.session_id,
                       frame_ids=tuple(dict.fromkeys(first.frame_ids + last.frame_ids)),
                       time_domain=first.time_domain,
                       start_ns=min(first.start_ns, last.start_ns),
                       end_ns=max(first.end_ns, last.end_ns),
                       image_refs=tuple(dict.fromkeys(first.image_refs + last.image_refs)))


def _evidence_from_context(row):
    if not row:
        return None
    try:
        return EvidenceRef(session_id=row['session_id'],
                           frame_ids=tuple(row['frame_ids']),
                           time_domain=row['time_domain'],
                           start_ns=row['start_ns'], end_ns=row['end_ns'],
                           image_refs=tuple(row.get('image_refs') or ()))
    except (KeyError, TypeError, ValueError):
        return None


def _added_removed(name, before, after):
    counter = Counter(_identity(name, before) or ())
    counter.subtract(_identity(name, after) or ())
    removed = list((+counter).elements())
    added = list((-counter).elements())
    return added, removed


class StableEventAssembler:
    """Diff consecutive stable snapshots into confirmed, evidence-bound events."""

    def __init__(self, session_id, own_seat='P3'):
        self.session_id = session_id
        self.own_seat = own_seat
        self.reset()

    def reset(self):
        self._fields = {}
        self._context = {}
        self._sequence = 0

    def assemble(self, snapshot):
        events = []
        for seat, slot in snapshot.slots.items():
            memory = self._fields.setdefault(seat, {})
            for name, fact in slot.fields.items():
                if fact.status != 'CONFIRMED' or fact.value is None:
                    continue
                value = to_dict(fact.value)
                key = _identity(name, value)
                previous = memory.get(name)
                if previous is None:
                    memory[name] = (key, value, fact.evidence)
                    continue
                old_key, old_value, old_evidence = previous
                if old_key == key:
                    memory[name] = (key, value, _merge_evidence(old_evidence, fact.evidence)
                                    or fact.evidence)
                    continue
                if name == 'hand' and seat != self.own_seat:
                    memory[name] = (key, value, fact.evidence)
                    continue
                event = self._delta_event(seat, name, old_value, value,
                                          _merge_evidence(old_evidence, fact.evidence)
                                          or fact.evidence)
                if isinstance(event, (list, tuple)):
                    events.extend(event)
                elif event is not None:
                    events.append(event)
                memory[name] = (key, value, fact.evidence)
        for name, row in snapshot.context.items():
            if not isinstance(row, dict) or row.get('status') != 'CONFIRMED':
                continue
            value = row.get('value')
            if value is None:
                continue
            evidence = _evidence_from_context(row.get('evidence'))
            previous = self._context.get(name)
            if previous is None:
                self._context[name] = (value, evidence)
                continue
            if previous[0] == value:
                self._context[name] = (value, _merge_evidence(previous[1], evidence) or evidence)
                continue
            event = self._context_event(name, previous[0], value,
                                        _merge_evidence(previous[1], evidence) or evidence)
            if event is not None:
                events.append(event)
            self._context[name] = (value, evidence)
        return tuple(events)

    def _new_event(self, **fields):
        self._sequence += 1
        return ObservedEvent(session_id=self.session_id,
                             event_id=f'{self.session_id}:evt:{self._sequence:06d}',
                             status='CONFIRMED', **fields)

    def _delta_event(self, seat, name, before, after, evidence):
        if name in ('equipment', 'judge_zone'):
            added, removed = _added_removed(name, before, after)
            events = []
            if added:
                rule = _EQUIPMENT_ADD if name == 'equipment' else _JUDGE_ADD
                kind = 'EQUIPMENT_ADDED' if name == 'equipment' else 'JUDGMENT_ZONE_ADDED'
                events.append(self._new_event(event_type=kind, rule_event_id=rule,
                                              evidence=evidence, actor=seat,
                                              fields={'added': added}))
            if removed:
                rule = _EQUIPMENT_REMOVE if name == 'equipment' else _JUDGE_REMOVE
                kind = 'EQUIPMENT_REMOVED' if name == 'equipment' else 'JUDGMENT_ZONE_REMOVED'
                events.append(self._new_event(event_type=kind, rule_event_id=rule,
                                              evidence=evidence, actor=seat,
                                              fields={'removed': removed}))
            return events[0] if len(events) == 1 else events
        if name == 'marks':
            added, removed = _added_removed(name, before, after)
            return self._new_event(event_type='MARKS_CHANGED', rule_event_id='COUNTER_CHANGED',
                                   evidence=evidence, actor=seat,
                                   fields={'before': before, 'after': after,
                                           'added': added, 'removed': removed})
        if name == 'alive':
            if after is False:
                return self._new_event(event_type='DEATH_CONFIRM',
                                       rule_event_id='DEATH_CONFIRM',
                                       evidence=evidence, actor=seat,
                                       fields={'before': before, 'after': after})
            return self._new_event(event_type='ALIVE_CHANGED', evidence=evidence,
                                   actor=seat, fields={'before': before, 'after': after})
        if name == 'hand':
            added, removed = _added_removed(name, before, after)
            return self._new_event(event_type='HAND_CHANGED', evidence=evidence, actor=seat,
                                   fields={'added': added, 'removed': removed})
        spec = _SCALAR_FIELDS.get(name)
        if spec is None:
            return self._new_event(event_type=f'{name.upper()}_CHANGED', evidence=evidence,
                                   actor=seat, fields={'before': before, 'after': after})
        kind, rule, prefix = spec
        fields = {f'{prefix}_before': before, f'{prefix}_after': after}
        # Explicit delta keeps downstream consistency checks (world constraints
        # rule b/d) from re-deriving the change and from guessing a cause.
        if isinstance(before, int) and isinstance(after, int):
            fields[f'{prefix}_delta'] = after - before
        if name == 'hp':
            fields['cause'] = 'UNKNOWN'
        return self._new_event(event_type=kind, rule_event_id=rule, evidence=evidence,
                               actor=seat, fields=fields)

    def _context_event(self, name, before, after, evidence):
        if evidence is None:
            return None
        if name == 'turn':
            return self._new_event(event_type='TURN_START', rule_event_id='TURN_START',
                                   evidence=evidence, actor=after,
                                   fields={'before': before, 'after': after})
        if name == 'phase':
            return self._new_event(event_type='PHASE_START', rule_event_id='PHASE_START',
                                   evidence=evidence,
                                   fields={'phase': after, 'before': before})
        if name == 'window':
            return self._new_event(event_type='RESPONSE_WINDOW_OPEN',
                                   rule_event_id='RESPONSE_WINDOW_OPEN',
                                   evidence=evidence, fields={'before': before, 'after': after})
        return None


def events_as_dicts(events):
    return [to_dict(event) for event in events]
