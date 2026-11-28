"""Four explicit players, per-field provenance, immutable historical snapshots."""
from sgs_core.common.object_tracker import FrameGate, PLAYER_FIELDS
from sgs_core.common.pipeline_contracts import ObservedState, to_dict


def fact(value=None, status='UNKNOWN', source=None):
    return {'status': status, 'value': value, 'source': source}


class ObservedStateBuilder:
    def __init__(self, *, ruleset_version, players=('P1', 'P2', 'P3', 'P4')):
        if len(players) != 4 or len(set(players)) != 4:
            raise ValueError('four_unique_player_slots_required')
        self.gate = FrameGate(players)
        self.ruleset_version = ruleset_version
        self.players = {p: {k: fact() for k in sorted(PLAYER_FIELDS)} for p in players}
        self.context = {k: fact() for k in ('turn', 'phase', 'window')}
        self.revision = 0
        self.latest = None

    def update(self, frame, observations, *, events=(), card_constraints=()):
        observations, events = tuple(observations), tuple(events)
        self.gate.check(frame, observations)
        event_ids = set()
        for event in events:
            if (event.session_id != frame.session_id or event.evidence.time_domain != frame.time_domain
                    or event.evidence.end_ns != frame.time_ns or event.evidence.frame_ids[-1] != frame.frame_id):
                raise ValueError('state_event_alignment_mismatch')
            if event.event_id in event_ids:
                raise ValueError('duplicate_state_event')
            event_ids.add(event.event_id)
        players, context = to_dict(self.players), to_dict(self.context)
        # Every carried observation becomes stale until this frame refreshes it.
        for field in [v for p in players.values() for v in p.values()] + list(context.values()):
            if field['status'] != 'UNKNOWN':
                field['status'] = 'STALE'
        seen = set()
        for obs in observations:
            f = obs.visible_fields
            target = None
            if obs.object_type == 'PLAYER':
                target, values = players[f['player_id']], f['fields']
                prefix = f['player_id']
            elif obs.object_type == 'CONTEXT':
                target, values, prefix = context, f, 'context'
            else:
                continue
            for key, value in values.items():
                if (prefix, key) in seen:
                    raise ValueError('conflicting_field_observations')
                seen.add((prefix, key))
                status = 'STALE' if obs.occluded else obs.status
                if value is None:
                    status = 'UNKNOWN'
                target[key] = fact(to_dict(value), status, {'frame_id': frame.frame_id,
                    'observation_id': obs.observation_id, 'time_domain': frame.time_domain, 'time_ns': frame.time_ns})
        result = ObservedState(session_id=frame.session_id, revision=self.revision + 1,
            frame_id=frame.frame_id, players=players, ruleset_version=self.ruleset_version,
            turn=context['turn'], phase=context['phase'], window=context['window'],
            card_constraints=card_constraints, source_event_ids=tuple(e.event_id for e in events))
        self.players, self.context = players, context
        self.revision += 1
        self.latest = result
        self.gate.commit(frame, observations)
        return result
