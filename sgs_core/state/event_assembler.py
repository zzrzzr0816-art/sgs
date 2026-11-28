"""Visual event assembly. HP deltas carry no invented damage causality."""
import json
from sgs_core.common.object_tracker import FrameGate
from sgs_core.common.pipeline_contracts import EvidenceRef, ObservedEvent, to_dict


class EventAssembler:
    def __init__(self, *, players=('P1', 'P2', 'P3', 'P4')):
        self.gate = FrameGate(players)
        self.hp = {}
        self.actions = {}

    def assemble(self, frame, observations):
        observations = tuple(observations)
        self.gate.check(frame, observations)
        # Validate action reuse before modifying any stream state.
        action_rows = {}
        for o in observations:
            if o.object_type == 'ACTION' and o.status == 'CONFIRMED' and not o.occluded:
                aid = o.visible_fields['action_id']
                signature = json.dumps({'fields': to_dict(o.visible_fields), 'status': o.status}, sort_keys=True)
                previous = action_rows.get(aid, self.actions.get(aid))
                if previous is not None and previous != signature:
                    raise ValueError('action_id_changed')
                action_rows[aid] = signature
        if frame.dropped_before:
            self.hp.clear()
        events = []
        evidence = EvidenceRef(session_id=frame.session_id, frame_ids=(frame.frame_id,),
            time_domain=frame.time_domain, start_ns=frame.time_ns, end_ns=frame.time_ns, image_refs=(frame.image_ref,))
        for obs in observations:
            f = obs.visible_fields
            if obs.object_type == 'PLAYER' and 'hp' in f['fields']:
                pid, value = f['player_id'], f['fields']['hp']
                if obs.status != 'CONFIRMED' or obs.occluded or value is None:
                    self.hp.pop(pid, None)
                    continue
                previous = self.hp.get(pid)
                if previous is not None and previous[0] != value:
                    old_value, old_frame = previous
                    span = EvidenceRef(session_id=frame.session_id,
                        frame_ids=(old_frame.frame_id, frame.frame_id), time_domain=frame.time_domain,
                        start_ns=old_frame.time_ns, end_ns=frame.time_ns,
                        image_refs=(old_frame.image_ref, frame.image_ref))
                    events.append(ObservedEvent(session_id=frame.session_id,
                        event_id=f'{frame.session_id}:hp:{obs.observation_id}', event_type='HP_CHANGED',
                        evidence=span, status='CONFIRMED', actor=pid,
                        fields={'hp_before': old_value, 'hp_after': value, 'cause': 'UNKNOWN'}))
                self.hp[pid] = (value, frame)
            elif obs.object_type == 'ACTION':
                # Candidate/occluded detections remain observations. Do not
                # consume the action ID before a confirming observation arrives.
                if obs.status != 'CONFIRMED' or obs.occluded:
                    continue
                aid = f['action_id']
                if aid in self.actions:
                    continue
                self.actions[aid] = action_rows[aid]
                events.append(ObservedEvent(session_id=frame.session_id,
                    event_id=f'{frame.session_id}:action:{aid}', event_type=f['kind'], evidence=evidence,
                    status='CONFIRMED', actor=f.get('actor'),
                    targets=tuple(f.get('targets', ())), materials=f.get('materials', ()),
                    virtual_use=f.get('virtual_use'), parent_event_id=f.get('parent_event_id'),
                    fields={'action_id': aid, 'observation_id': obs.observation_id}))
        # No HP continuity is implied through frames with no confirmed HP read.
        observed = {o.visible_fields['player_id'] for o in observations if o.object_type == 'PLAYER' and 'hp' in o.visible_fields['fields']}
        self.hp = {p: v for p, v in self.hp.items() if p in observed}
        self.gate.commit(frame, observations)
        return tuple(events)
