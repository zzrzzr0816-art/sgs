"""Explicit tick-driven dry-run state machine; no sleeps, capture or OS input.

Local schemas execution-ui/1.0 and execution-effect/1.0 are synthetic adapters,
not a vision recognizer. Callers must supply fresh frames and current contexts.
"""
from dataclasses import dataclass, asdict
import time
from 决策引擎.precompute_scheduler import (action_id, conditions_hold,
    RefreshedDecision, ExecutionAuthorityError)
from sgs_core.common.pipeline_contracts import Execution, EvidenceRef, Observation, to_dict, validate_observation_frame
from .input_backend import DryRunBackend, InputReceipt


@dataclass(frozen=True, kw_only=True)
class ExecutionLease:
    owner: str
    session_id: str
    window_id: str
    expires_ns: int


@dataclass(frozen=True, kw_only=True)
class UIActionMapping:
    """Explicit adapter output, bound to the entire canonical action content.

    These IDs are visual objects, not world card UIDs. Empty tuples are explicit.
    The producer is responsible for semantic mapping; executor never infers it.
    """
    action_id: str
    materials: tuple[str, ...]
    targets: tuple[str, ...]
    confirm_object_id: str
    schema: str = 'execution-ui-map/1.0'

    def __post_init__(self):
        for name in ('materials', 'targets'):
            values = getattr(self, name)
            if not isinstance(values, (tuple, list)):
                raise ValueError('INVALID_UI_MAPPING')
            if any(not isinstance(v, str) or not v for v in values) or len(values) != len(set(values)):
                raise ValueError('INVALID_UI_MAPPING')
            object.__setattr__(self, name, tuple(values))
        if (self.schema != 'execution-ui-map/1.0' or not self.action_id
                or not isinstance(self.confirm_object_id, str) or not self.confirm_object_id):
            raise ValueError('INVALID_UI_MAPPING')


class ActionExecutor:
    def __init__(self, backend, scheduler, *, clock=time.monotonic_ns,
                 max_frame_age_ns=1_000_000_000):
        if type(backend) is not DryRunBackend:
            raise ValueError('DRY_RUN_BACKEND_ONLY')
        if type(max_frame_age_ns) is not int or max_frame_age_ns <= 0:
            raise ValueError('INVALID_FRAME_AGE')
        self.backend, self.scheduler, self.clock = backend, scheduler, clock
        self.max_frame_age_ns = max_frame_age_ns
        self._used = set()
        self._active = False

    def _record(self, status, reason=None, confirmation=None):
        self.result = Execution(session_id=self.decision.session_id,
            execution_id=self.execution_id, decision_id=self.decision.decision_id,
            window_id=self.decision.window_id, frame_id=self.frame.frame_id,
            layout_version=self.frame.layout_version, status=status, dry_run=True,
            steps=tuple(self.steps), confirmation=confirmation, reason=reason)
        if status in {'SIMULATED', 'REJECTED', 'TIMEOUT', 'CANCELLED'}:
            self._active = False
        return self.result

    def _check(self, context, frame, lease):
        now = self.clock()
        d = self.decision
        if now >= d.deadline_monotonic_ns:
            raise TimeoutError('ACTION_DEADLINE')
        if type(now) is not int or now < self._last_now:
            raise ValueError('CLOCK_REVERSED')
        self._last_now = now
        if frame.time_domain != 'MONOTONIC' or frame.source not in {'LIVE', 'TEST'}:
            raise ValueError('MONOTONIC_FRAME_REQUIRED')
        if frame.dropped_before:
            raise ValueError('FRAME_GAP')
        if not d.window_first_seen_monotonic_ns <= frame.time_ns <= now:
            raise ValueError('FUTURE_OR_PREWINDOW_FRAME')
        if now - frame.time_ns > self.max_frame_age_ns:
            raise ValueError('STALE_FRAME')
        if (frame.session_id, frame.window_id, frame.layout_version,
                frame.width, frame.height) != self.binding:
            raise ValueError('FRAME_STREAM_CHANGED')
        if (frame.session_id, frame.window_id) != (d.session_id, d.window_id):
            raise ValueError('DECISION_FRAME_MISMATCH')
        if lease != self.lease or lease.expires_ns <= now:
            raise ValueError('INPUT_LEASE_REQUIRED')
        if (context.fingerprint != self.context.fingerprint
                or not conditions_hold(context.state, d.conditions)
                or not d.is_current(session_id=context.state.session_id,
                    state_revision=context.state.revision,
                    ruleset_version=context.state.ruleset_version,
                    window_id=context.window_id, legal_action_ids=context.legal_action_ids,
                    now_monotonic_ns=now)):
            raise ValueError('DECISION_BINDINGS_CHANGED')
        if (self.token.cancel_reason is not None
                or self.token.generation != d.coverage.get('task_generation')
                or self.token.context.fingerprint != context.fingerprint):
            raise ValueError('TASK_INVALIDATED')
        if (self.refresh_receipt is not None and not self.scheduler.verify_refresh_receipt(
                self.refresh_receipt, current=context, decision=d)):
            raise ValueError('REFRESH_RECEIPT_NOT_CURRENT')

    def start(self, decision, token, context, frame, *, lease, ui_mapping=None):
        if self._active:
            raise ValueError('EXECUTION_ALREADY_ACTIVE')
        self.decision, self.token, self.context, self.frame = decision, token, context, frame
        self.execution_id = 'dry:' + decision.decision_id
        self.steps, self.index, self.pending = [], 0, None
        self.refresh_receipt = None
        self.origin_decision_id = decision.decision_id
        self.refresh_history = []
        self._seen = set()
        self._last_frame_time = frame.time_ns - 1
        self._last_now = decision.window_first_seen_monotonic_ns
        self.binding = (frame.session_id, frame.window_id, frame.layout_version, frame.width, frame.height)
        self.lease = lease
        self._active = True
        try:
            if (not isinstance(lease, ExecutionLease) or not lease.owner
                    or (lease.session_id, lease.window_id) != (decision.session_id, decision.window_id)):
                raise ValueError('INPUT_LEASE_REQUIRED')
            self._check(context, frame, lease)
            key = (decision.session_id, decision.window_id, decision.selected_action_id)
            if key in self._used:
                raise ValueError('DUPLICATE_ACTION')
            if (not self.scheduler.commit(token, decision, context)
                    or self.scheduler.current_decision(context) is not decision):
                raise ValueError('UNCOMMITTED_DECISION')
            if decision.actor != context.actor or decision.planner_version != context.planner_version:
                raise ValueError('ACTOR_OR_PLANNER_CHANGED')
            actions = [a for a in context.legal_actions if action_id(a) == decision.selected_action_id]
            if len(actions) != 1:
                raise ValueError('ACTION_NOT_LEGAL')
            action = actions[0]
            # Explicit object IDs are required; never guesses world UIDs as screen IDs.
            if (not isinstance(ui_mapping, UIActionMapping)
                    or ui_mapping.action_id != action_id(action)):
                raise ValueError('EXPLICIT_ACTION_UI_MAPPING_REQUIRED')
            self.sequence = ([('MATERIAL', v) for v in ui_mapping.materials]
                + [('TARGET', v) for v in ui_mapping.targets]
                + [('CONFIRM', ui_mapping.confirm_object_id)])
            self._used.add(key)
            return self._record('PREPARED')
        except TimeoutError as exc:
            return self._record('TIMEOUT', str(exc))
        except (ValueError, TypeError) as exc:
            return self._record('REJECTED', str(exc))

    def cancel(self):
        return self._record('CANCELLED', 'CANCELLED') if self._active else self.result

    def accept_refresh(self, refreshed, context, frame, *, lease):
        """Advance only the authorization pointer; retain sent-step ownership.

        This tick-driven executor has one caller. Scheduler/adapter publication
        is guarded by the scheduler's public authority boundary, not a copied
        proof or an equality flag. No frame/effect is consumed and no input sent.
        """
        if not self._active:
            return self.result
        try:
            if not isinstance(refreshed, RefreshedDecision):
                raise ValueError('REGISTERED_REFRESH_REQUIRED')
            receipt, decision = refreshed.receipt, refreshed.decision
            old = self.decision
            if (receipt.previous_decision_id != old.decision_id
                    or decision.selected_action_id != old.selected_action_id
                    or (decision.session_id, decision.window_id, decision.actor,
                        decision.ruleset_version, decision.planner_version)
                       != (old.session_id, old.window_id, old.actor,
                           old.ruleset_version, old.planner_version)
                    or receipt.logical_plan_id != old.coverage.get('logical_plan_id', old.decision_id)
                    or (receipt.first_seen_ns, receipt.deadline_ns, receipt.execution_reserve_ns)
                       != (self.token.deadline.first_seen_ns, self.token.deadline.deadline_ns,
                           self.token.deadline.execution_reserve_ns)):
                raise ValueError('REFRESH_PREDECESSOR_OR_PLAN_MISMATCH')
            with self.scheduler.execution_authority(refreshed.token, decision,
                    current=context, receipt=receipt) as permit:
                permit.check()
                self.decision, self.token, self.context = decision, refreshed.token, context
                self.refresh_receipt = receipt
                self._check(context, frame, lease)
                self.frame = frame
                self.refresh_history.append(dict(previous_decision_id=old.decision_id,
                    decision_id=decision.decision_id, receipt_id=receipt.receipt_id))
            return self._record('WAITING_CONFIRMATION' if self.pending is not None else 'PREPARED')
        except TimeoutError as exc:
            return self._record('TIMEOUT', str(exc))
        except Exception as exc:
            status = 'TIMEOUT' if self.clock() >= self.decision.deadline_monotonic_ns else 'REJECTED'
            return self._record(status, str(exc) or type(exc).__name__)

    def advance(self, context, frame, *, lease, point=None, evidence=None):
        if not self._active:
            return self.result
        try:
            self._check(context, frame, lease)
            if frame.frame_id in self._seen or frame.time_ns <= self._last_frame_time:
                raise ValueError('OLD_OR_DUPLICATE_FRAME')
            self._seen.add(frame.frame_id)
            self._last_frame_time = frame.time_ns
            self.frame = frame
            if self.pending is not None:
                receipt = self.pending
                if (not isinstance(evidence, Observation) or evidence.status != 'CONFIRMED'
                        or evidence.occluded or frame.dropped_before
                        or frame.time_ns <= receipt.acknowledged_ns):
                    raise ValueError('NEW_CONFIRMED_EVIDENCE_REQUIRED')
                validate_observation_frame(evidence, frame)
                data = evidence.visible_fields
                kind, obj = self.sequence[self.index]
                expected = dict(schema='execution-effect/1.0' if kind == 'CONFIRM' else 'execution-ui/1.0',
                    decision_id=self.steps[-1]['decision_id'], action_id=self.decision.selected_action_id,
                    execution_id=self.execution_id, step_index=self.index, object_id=obj,
                    simulated=True)
                if (any(data.get(k) != v for k, v in expected.items())
                        or type(data.get('step_index')) is not int
                        or data.get('simulated') is not True):
                    raise ValueError('EVIDENCE_ACTION_MISMATCH')
                if kind == 'CONFIRM':
                    if evidence.object_type != 'ACTION_EFFECT' or data.get('effect_confirmed') is not True:
                        raise ValueError('ACTION_EFFECT_REQUIRED')
                elif evidence.object_type != 'UI_SELECTION' or data.get('selected') is not True:
                    raise ValueError('SELECTION_REQUIRED')
                self.steps[-1]['confirmation'] = to_dict(evidence)
                self.pending = None
                self.index += 1
                self._check(context, frame, lease)
                if self.index == len(self.sequence):
                    ref = EvidenceRef(session_id=frame.session_id, frame_ids=(frame.frame_id,),
                        time_domain='MONOTONIC', start_ns=frame.time_ns, end_ns=frame.time_ns,
                        image_refs=(frame.image_ref,))
                    return self._record('SIMULATED', confirmation=ref)
                return self._record('PREPARED')
            kind, obj = self.sequence[self.index]
            if point is None:
                raise ValueError('TOUCH_REQUIRED')
            point.validate(frame, object_id=obj)
            self._check(context, frame, lease)
            with self.scheduler.execution_authority(self.token, self.decision,
                    current=context, receipt=self.refresh_receipt) as permit:
                permit.check()
                before = self.clock()
                self.steps.append(dict(schema='execution-step/1.0', kind=kind, object_id=obj,
                    point=asdict(point), input_ns=before, receipt=None,
                    decision_id=self.decision.decision_id, origin_decision_id=self.origin_decision_id,
                    task_generation=self.token.generation,
                    refresh_receipt_id=getattr(self.refresh_receipt, 'receipt_id', None)))
                receipt = self.backend.send(execution_id=self.execution_id, step_index=self.index, point=point)
                # A send is irreversible even if the guard's exit check expires.
                self.steps[-1]['receipt'] = asdict(receipt) if isinstance(receipt, InputReceipt) else None
                if (not isinstance(receipt, InputReceipt) or receipt.accepted is not True
                        or receipt.simulated is not True
                        or type(receipt.sent_ns) is not int or type(receipt.acknowledged_ns) is not int
                        or (receipt.execution_id, receipt.step_index, receipt.object_id, receipt.frame_id)
                           != (self.execution_id, self.index, obj, frame.frame_id)
                        or not before <= receipt.sent_ns <= receipt.acknowledged_ns <= self.clock()):
                    raise ValueError('INPUT_RECEIPT_INVALID')
                self.pending = receipt
            self._check(context, frame, lease)
            return self._record('WAITING_CONFIRMATION')
        except TimeoutError as exc:
            return self._record('TIMEOUT', str(exc))
        except ExecutionAuthorityError as exc:
            status = 'TIMEOUT' if self.clock() >= self.decision.deadline_monotonic_ns else 'REJECTED'
            return self._record(status, str(exc))
        except Exception as exc:
            return self._record('REJECTED', str(exc) or type(exc).__name__)
