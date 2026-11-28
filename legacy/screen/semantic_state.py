"""Evidence-to-semantics bindings. Does not refresh Decision/token/executor.

All player facts are dependencies; callers cannot hide fields behind a custom
dependency subset. Fresh evidence is verified separately from semantic equality.
World/capability/action inputs must come from a trusted rules adapter, never from
visual defaults. Proofs are local adapter-instance capabilities, not signatures.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from functools import wraps
import hashlib
import json
from threading import RLock

from sgs_core.common.object_tracker import PLAYER_FIELDS
from sgs_core.common.pipeline_contracts import (Frame, ObservedState, ObservedEvent, MAX_ACTION_NS,
                                 freeze, to_dict)

VERSION = 'semantic-binding/1.0'


def digest(value):
    return hashlib.sha256(json.dumps(to_dict(freeze(to_dict(value))), sort_keys=True,
        ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def _int(value):
    return type(value) is int and value >= 0


def _text(value):
    return isinstance(value, str) and bool(value.strip())


class SemanticStateError(ValueError):
    """Structural failure: no input state, event frontier or history was changed."""


def _locked(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return call


def _changed(a, b, path=()):
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        result = []
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                result.append('.'.join((*path, key)))
            else:
                result.extend(_changed(a[key], b[key], (*path, key)))
        return result
    return [] if digest(a) == digest(b) else ['.'.join(path)]


@dataclass(frozen=True, slots=True, kw_only=True)
class SemanticBinding:
    binding_id: str
    stream_epoch: str
    previous_binding_id: str | None
    state: ObservedState
    frame: Frame
    raw_state_digest: str
    raw_frame_digest: str
    observation_revision: int
    semantic_revision: int
    semantic_digest: str
    projection: Mapping
    dependency_paths: tuple[str, ...]
    causal_epoch: int
    event_frontier_digest: str
    readiness: str
    blockers: tuple[str, ...]
    ui_evidence: Mapping
    created_at_ns: int
    adapter_version: str = VERSION

    def __post_init__(self):
        object.__setattr__(self, 'projection', freeze(self.projection))
        object.__setattr__(self, 'ui_evidence', freeze(self.ui_evidence))


@dataclass(frozen=True, slots=True, kw_only=True)
class RefreshProof:
    proof_id: str
    previous_binding_id: str
    current_binding_id: str
    previous_observation_revision: int
    current_observation_revision: int
    previous_raw_digest: str
    current_raw_digest: str
    semantic_digest: str
    scheduler_generation: int
    logical_plan_id: str
    deadline_first_seen_ns: int
    deadline_ns: int
    validated_at_ns: int
    valid_until_ns: int
    verdict: str
    changed_paths: tuple[str, ...]
    blockers: tuple[str, ...]
    schema_version: str = 'semantic-refresh/1.0'

    @property
    def can_refresh(self):
        return self.verdict == 'SAME_GAME_FACTS' and not self.blockers


class SemanticStateAdapter:
    def __init__(self, *, stream_epoch, max_frame_age_ns=1_000_000_000):
        if not _text(stream_epoch) or not _int(max_frame_age_ns) or max_frame_age_ns == 0:
            raise SemanticStateError('INVALID_ADAPTER_CONFIGURATION')
        self.stream_epoch, self.max_frame_age_ns = stream_epoch, max_frame_age_ns
        self.latest = None
        self._bindings, self._proofs, self._events = {}, {}, {}
        self._frame_ids, self._deadline_origins = set(), {}
        self._lock = RLock()

    @_locked
    def bind(self, state, frame, *, actor, window_instance_id, planner_version,
             runtime_capability_digest, world_revision, legal_actions,
             event_frontier_complete, now_ns, events=(), ui_evidence=None):
        if not isinstance(state, ObservedState) or not isinstance(frame, Frame):
            raise SemanticStateError('CONTRACT_OBJECTS_REQUIRED')
        if not _int(now_ns) or type(event_frontier_complete) is not bool:
            raise SemanticStateError('INVALID_TIME_OR_FRONTIER_DECLARATION')
        if (state.session_id, state.frame_id) != (frame.session_id, frame.frame_id):
            raise SemanticStateError('STATE_FRAME_MISMATCH')
        if not all(_text(v) for v in (actor, window_instance_id, planner_version, runtime_capability_digest)):
            raise SemanticStateError('MISSING_CONTEXT_VERSION')
        if actor not in state.players:
            raise SemanticStateError('ACTOR_NOT_IN_STATE')
        previous = self.latest
        if frame.frame_id in self._frame_ids:
            raise SemanticStateError('DUPLICATE_FRAME')
        if frame.dropped_before:
            raise SemanticStateError('FRAME_GAP_REQUIRES_NEW_EPOCH')
        stream = (frame.session_id, frame.source, frame.time_domain, frame.window_id,
                  frame.layout_version, frame.width, frame.height)
        if previous is not None:
            old = previous.frame
            if stream != (old.session_id, old.source, old.time_domain, old.window_id,
                          old.layout_version, old.width, old.height):
                raise SemanticStateError('STREAM_CHANGE_REQUIRES_NEW_EPOCH')
            if state.revision != previous.observation_revision + 1:
                raise SemanticStateError('NONCONTIGUOUS_OBSERVATION_REVISION')
            if frame.time_ns <= old.time_ns:
                raise SemanticStateError('NONINCREASING_FRAME_TIME')
            if now_ns < previous.created_at_ns:
                raise SemanticStateError('BINDING_CLOCK_REVERSED')
        ui_evidence = {} if ui_evidence is None else ui_evidence
        if not isinstance(ui_evidence, Mapping) or set(ui_evidence) - {'selected', 'highlight', 'bbox', 'controls'}:
            raise SemanticStateError('UNSUPPORTED_UI_METADATA')
        ui_evidence = freeze(ui_evidence)
        blockers, dependencies = [], []
        if frame.source not in {'LIVE', 'TEST'} or frame.time_domain != 'MONOTONIC':
            blockers.append('NOT_MONOTONIC_EXECUTION_EVIDENCE')
        if frame.window_id != window_instance_id:
            blockers.append('WINDOW_INSTANCE_MISMATCH')
        if now_ns < frame.time_ns or now_ns - frame.time_ns > self.max_frame_age_ns:
            blockers.append('FRAME_FUTURE_OR_EXPIRED')
        if not _int(world_revision):
            blockers.append('TRUSTED_WORLD_REVISION_REQUIRED')
        if not event_frontier_complete:
            blockers.append('EVENT_FRONTIER_INCOMPLETE')

        def project_fact(field, path):
            dependencies.append(path)
            if not isinstance(field, Mapping) or set(field) - {'status', 'value', 'source'} or not {'status', 'value'} <= set(field):
                blockers.append('INVALID_FACT:' + path)
                return to_dict(field)
            if field['status'] != 'CONFIRMED' or field['value'] is None:
                blockers.append('UNCONFIRMED_FACT:' + path)
            source = field.get('source')
            if (not isinstance(source, Mapping) or source.get('frame_id') != frame.frame_id
                    or source.get('time_domain') != frame.time_domain
                    or type(source.get('time_ns')) is not int or source['time_ns'] != frame.time_ns
                    or not _text(source.get('observation_id'))):
                blockers.append('FACT_NOT_REOBSERVED_THIS_FRAME:' + path)
            elif source.get('annotation_source') in {'MANUAL_VISUAL_REVIEW', 'HUMAN'} or source.get('automatic_recognition') is False:
                blockers.append('MANUAL_REFERENCE_NOT_RUNTIME:' + path)
            if isinstance(source, Mapping) and set(source) - {'frame_id', 'observation_id', 'time_domain',
                    'time_ns', 'method', 'vision_model_version', 'annotation_source', 'automatic_recognition'}:
                blockers.append('UNSUPPORTED_FACT_SOURCE_METADATA:' + path)
            # Only these wrapper source references are excluded, after checking
            # latest-frame evidence. All rule values and statuses stay intact.
            return {'status': field['status'], 'value': to_dict(field['value'])}

        players = {}
        for pid, fields in state.players.items():
            if not isinstance(fields, Mapping):
                raise SemanticStateError('INVALID_PLAYER_FIELDS')
            for missing in sorted(PLAYER_FIELDS - set(fields)):
                blockers.append(f'MISSING_DEPENDENCY:players.{pid}.{missing}')
            players[pid] = {key: project_fact(value, f'players.{pid}.{key}') for key, value in sorted(fields.items())}
        context_facts = {key: project_fact(getattr(state, key), key) for key in ('turn', 'phase', 'window')}
        if context_facts['window'].get('value') != window_instance_id:
            blockers.append('STATE_WINDOW_INSTANCE_MISMATCH')

        constraints = []
        for index, constraint in enumerate(state.card_constraints):
            if not isinstance(constraint, Mapping):
                raise SemanticStateError('INVALID_CARD_CONSTRAINT')
            item = to_dict(constraint)
            kind = item.get('kind')
            if kind == 'VISUAL_TRACK':
                if item.get('status') != 'CONFIRMED' or item.get('last_frame_id') != frame.frame_id:
                    blockers.append(f'TRACK_NOT_CURRENT_CONFIRMED:{index}')
                if item.get('session_id') != frame.session_id or item.get('identity_kind') != 'VISUAL_TRACK':
                    blockers.append(f'TRACK_IDENTITY_MISMATCH:{index}')
                if not _text(item.get('track_id')) or not _text(item.get('region')):
                    blockers.append(f'TRACK_REFERENCE_MISSING:{index}')
                item.pop('last_frame_id', None)
            elif kind == 'FACE_CAPACITY':
                if item.get('status') not in {'CANDIDATE', 'CONFIRMED'}:
                    blockers.append(f'CARD_CAPACITY_UNRESOLVED:{index}')
            else:
                blockers.append(f'UNSUPPORTED_CARD_CONSTRAINT:{index}')
            constraints.append(item)
        # Constraint order is not meaningful; each complete item is retained.
        constraints.sort(key=digest)

        actions = tuple(legal_actions)
        action_digests = []
        for action in actions:
            if not isinstance(action, Mapping) or not action or action.get('actor', actor) != actor:
                raise SemanticStateError('INVALID_LEGAL_ACTION')
            action_digests.append(digest(action))
        if len(action_digests) != len(set(action_digests)):
            raise SemanticStateError('DUPLICATE_LEGAL_ROOT')
        if not actions:
            blockers.append('NO_LEGAL_ROOTS')

        events = tuple(events)
        if any(not isinstance(e, ObservedEvent) for e in events):
            raise SemanticStateError('EVENT_CONTRACT_REQUIRED')
        if tuple(e.event_id for e in events) != tuple(state.source_event_ids):
            raise SemanticStateError('UNACCOUNTED_STATE_EVENTS')
        ledger = dict(self._events)
        causal_epoch = previous.causal_epoch if previous else 0
        for event in events:
            if (event.session_id != frame.session_id or event.evidence.time_domain != frame.time_domain
                    or event.evidence.frame_ids[-1] != frame.frame_id or event.evidence.end_ns != frame.time_ns):
                raise SemanticStateError('EVENT_FRAME_ALIGNMENT_MISMATCH')
            signature = digest(event)
            if event.event_id in ledger:
                if ledger[event.event_id] != signature:
                    raise SemanticStateError('EVENT_ID_CONTENT_CHANGED')
                raise SemanticStateError('DUPLICATE_GAME_EVENT')
            ledger[event.event_id] = signature
            causal_epoch += 1
            if event.status != 'CONFIRMED':
                blockers.append('UNRESOLVED_GAME_EVENT:' + event.event_id)
            if event.fields.get('annotation_source') == 'MANUAL_VISUAL_REVIEW' or event.fields.get('automatic_recognition') is False:
                blockers.append('MANUAL_EVENT_NOT_RUNTIME:' + event.event_id)
        frontier_digest = digest(ledger)
        projection = {'players': players, **context_facts, 'card_constraints': constraints,
            'ruleset_version': state.ruleset_version, 'runtime_capability_digest': runtime_capability_digest,
            'world_revision': world_revision, 'actor': actor, 'window_instance_id': window_instance_id,
            'planner_version': planner_version, 'dependency_schema_version': VERSION,
            'legal_actions_digest': digest(sorted(action_digests)),
            'causal_epoch': causal_epoch, 'event_frontier_digest': frontier_digest}
        semantic_digest = digest(projection)
        semantic_revision = (previous.semantic_revision + (semantic_digest != previous.semantic_digest)) if previous else 1
        raw_digest, frame_digest = digest(state), digest(frame)
        blockers = tuple(sorted(set(blockers)))
        identity = {'stream_epoch': self.stream_epoch, 'previous_binding_id': previous.binding_id if previous else None,
            'raw_state_digest': raw_digest, 'raw_frame_digest': frame_digest,
            'semantic_digest': semantic_digest, 'blockers': blockers, 'ui_evidence': ui_evidence}
        binding = SemanticBinding(binding_id='binding:' + digest(identity), stream_epoch=self.stream_epoch,
            previous_binding_id=identity['previous_binding_id'], state=state, frame=frame,
            raw_state_digest=raw_digest, raw_frame_digest=frame_digest,
            observation_revision=state.revision, semantic_revision=semantic_revision,
            semantic_digest=semantic_digest, projection=projection, dependency_paths=tuple(dependencies),
            causal_epoch=causal_epoch, event_frontier_digest=frontier_digest,
            readiness='BLOCKED' if blockers else 'READY', blockers=blockers,
            ui_evidence=ui_evidence, created_at_ns=now_ns)
        self._bindings[binding.binding_id] = binding
        self._frame_ids.add(frame.frame_id)
        self._events, self.latest = ledger, binding
        return binding

    @_locked
    def prove_refresh(self, previous, current, *, now_ns, scheduler_generation,
                      logical_plan_id, deadline_first_seen_ns, deadline_ns):
        if not isinstance(previous, SemanticBinding) or not isinstance(current, SemanticBinding):
            raise SemanticStateError('BINDING_OBJECTS_REQUIRED')
        if not all(_int(v) for v in (now_ns, scheduler_generation, deadline_first_seen_ns, deadline_ns)) or not _text(logical_plan_id):
            raise SemanticStateError('INVALID_REFRESH_CONTEXT')
        if not (0 < deadline_ns - deadline_first_seen_ns <= MAX_ACTION_NS):
            raise SemanticStateError('INVALID_REFRESH_DEADLINE')
        reasons = []
        if (self._bindings.get(previous.binding_id) is not previous
                or self._bindings.get(current.binding_id) is not current
                or current is not self.latest or current.previous_binding_id != previous.binding_id):
            reasons.append('UNREGISTERED_OR_NONCURRENT_BINDING')
        if previous.readiness != 'READY' or current.readiness != 'READY':
            reasons.extend(('BINDING_NOT_READY', *previous.blockers, *current.blockers))
        if now_ns < current.frame.time_ns or now_ns - current.frame.time_ns > self.max_frame_age_ns:
            reasons.append('CURRENT_FRAME_FUTURE_OR_EXPIRED')
        if now_ns < current.created_at_ns:
            reasons.append('REFRESH_CLOCK_REVERSED')
        if not deadline_first_seen_ns <= previous.frame.time_ns <= current.frame.time_ns <= now_ns < deadline_ns:
            reasons.append('DEADLINE_OR_WINDOW_ORIGIN_VIOLATION')
        key = (current.stream_epoch, current.state.session_id, current.projection['window_instance_id'])
        origin = (deadline_first_seen_ns, deadline_ns)
        if key in self._deadline_origins and self._deadline_origins[key] != origin:
            reasons.append('WINDOW_DEADLINE_RESET')
        changed = tuple(_changed(previous.projection, current.projection))
        verdict = 'BLOCKED' if reasons else 'INVALIDATED' if changed else 'SAME_GAME_FACTS'
        payload = dict(previous_binding_id=previous.binding_id, current_binding_id=current.binding_id,
            previous_observation_revision=previous.observation_revision,
            current_observation_revision=current.observation_revision,
            previous_raw_digest=previous.raw_state_digest, current_raw_digest=current.raw_state_digest,
            semantic_digest=current.semantic_digest, scheduler_generation=scheduler_generation,
            logical_plan_id=logical_plan_id, deadline_first_seen_ns=deadline_first_seen_ns,
            deadline_ns=deadline_ns, validated_at_ns=now_ns,
            valid_until_ns=min(deadline_ns, current.frame.time_ns + self.max_frame_age_ns + 1),
            verdict=verdict, changed_paths=changed, blockers=tuple(sorted(set(reasons))))
        proof = RefreshProof(proof_id='refresh:' + digest(payload), **payload)
        self._proofs[proof.proof_id] = proof
        if proof.can_refresh:
            self._deadline_origins[key] = origin
        return proof

    @_locked
    def verify_refresh(self, proof, previous, current, *, now_ns, scheduler_generation,
                       logical_plan_id, deadline_first_seen_ns, deadline_ns):
        """Recheck immediately before a caller's atomic refresh/send boundary.

        Not a scheduler/executor lock: those owners must still CAS their own
        generation/current-context under lock after consulting this adapter.
        """
        return (isinstance(proof, RefreshProof) and isinstance(previous, SemanticBinding)
            and isinstance(current, SemanticBinding) and self._proofs.get(proof.proof_id) is proof
            and self._bindings.get(previous.binding_id) is previous
            and self._bindings.get(current.binding_id) is current and self.latest is current
            and current.previous_binding_id == previous.binding_id
            and proof.previous_binding_id == previous.binding_id and proof.current_binding_id == current.binding_id
            and proof.can_refresh and _int(now_ns) and proof.validated_at_ns <= now_ns < proof.valid_until_ns
            and type(scheduler_generation) is int and proof.scheduler_generation == scheduler_generation
            and proof.logical_plan_id == logical_plan_id
            and type(deadline_first_seen_ns) is int and proof.deadline_first_seen_ns == deadline_first_seen_ns
            and type(deadline_ns) is int and proof.deadline_ns == deadline_ns)
