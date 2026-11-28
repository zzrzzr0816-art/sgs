"""Cooperative local work; caller may run evaluate() on its own worker thread.

No implicit worker pools or provider dependencies. Invalidation prevents commit,
but cannot forcibly interrupt arbitrary Python/native scorers. All legal roots
are retained; partial root scoring never selects a partial-ranking winner.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from contextlib import contextmanager, nullcontext
import hashlib
import json
import math
from threading import Event, RLock, get_ident
import time
from typing import Mapping
from uuid import uuid4

from screen_bridge.pipeline_contracts import Decision, ObservedState, freeze, to_dict
from .deadline import DeadlineExpired, WindowDeadline


def content_digest(value):
    data = json.dumps(to_dict(freeze(value)), ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf8')
    return hashlib.sha256(data).hexdigest()


def action_id(action):
    if not isinstance(action, Mapping) or not action:
        raise ValueError('legal action must be a nonempty structured mapping')
    return 'sha256:' + content_digest(action)


@dataclass(frozen=True, slots=True, kw_only=True)
class PlanningContext:
    state: ObservedState
    actor: str
    window_id: str
    planner_version: str
    legal_actions: tuple[Mapping, ...]
    conditions: Mapping
    invalidation_keys: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.state, ObservedState):
            raise ValueError('ObservedState required')
        for value in (self.actor, self.window_id, self.planner_version):
            if not isinstance(value, str) or not value.strip():
                raise ValueError('actor/window/planner version required')
        if self.actor not in self.state.players:
            raise ValueError('actor not in state')
        actions = tuple(freeze(a) for a in self.legal_actions)
        ids = tuple(action_id(a) for a in actions)
        if len(ids) != len(set(ids)):
            raise ValueError('duplicate full-content legal action')
        if any(a.get('actor', self.actor) != self.actor for a in actions):
            raise ValueError('action actor mismatch')
        if not isinstance(self.conditions, Mapping):
            raise ValueError('structured conditions required')
        keys = tuple(self.invalidation_keys)
        if any(not isinstance(k, str) or not k for k in keys):
            raise ValueError('invalid invalidation key')
        object.__setattr__(self, 'legal_actions', actions)
        object.__setattr__(self, 'conditions', freeze(self.conditions))
        object.__setattr__(self, 'invalidation_keys', keys)
        conditions_hold(self.state, self.conditions)  # Validate the predicate schema now.

    @property
    def legal_action_ids(self):
        return tuple(action_id(a) for a in self.legal_actions)

    @property
    def fingerprint(self):
        return content_digest({'state': to_dict(self.state), 'actor': self.actor,
            'window_id': self.window_id, 'planner_version': self.planner_version,
            'legal_action_ids': sorted(self.legal_action_ids),
            'conditions': self.conditions, 'invalidation_keys': self.invalidation_keys})


class WorkCancelled(RuntimeError):
    pass


def conditions_hold(state: ObservedState, conditions):
    """Small factual gate: conjunction of exact EQ/IN predicates on state paths.

    Missing fields fail closed. No free text or skill-rule interpretation.
    Empty mapping is the explicit unconditional case.
    """
    if not conditions:
        return True
    if set(conditions) != {'all'} or not isinstance(conditions['all'], (list, tuple)):
        raise ValueError('conditions must be {all: [EQ/IN predicates]}')
    snapshot = to_dict(state)
    passed = True
    for predicate in conditions['all']:
        if (not isinstance(predicate, Mapping) or set(predicate) != {'op', 'path', 'value'}
                or predicate['op'] not in {'EQ', 'IN'}
                or not isinstance(predicate['path'], (list, tuple)) or not predicate['path']):
            raise ValueError('invalid factual condition')
        if predicate['op'] == 'IN' and not isinstance(predicate['value'], (list, tuple)):
            raise ValueError('IN requires a list')
        value, found = snapshot, True
        for part in predicate['path']:
            # A visible-field wrapper can retain an old/candidate value. Only
            # its status can be inspected until that value is confirmed.
            if (isinstance(value, Mapping) and 'status' in value
                    and value['status'] != 'CONFIRMED' and part != 'status'):
                found = False
                break
            if isinstance(value, Mapping) and isinstance(part, str) and part in value:
                value = value[part]
            elif isinstance(value, (list, tuple)) and type(part) is int and 0 <= part < len(value):
                value = value[part]
            else:
                found = False
                break
        if isinstance(value, Mapping) and 'status' in value and value['status'] != 'CONFIRMED':
            found = False
        expected = to_dict(predicate['value'])
        passed = passed and found and (value == expected if predicate['op'] == 'EQ' else value in expected)
    return passed


class WorkToken:
    def __init__(self, context, deadline, generation, clock):
        self.context, self.deadline, self.generation = context, deadline, generation
        self._clock = clock
        self._cancelled = Event()
        self.cancel_reason = None
        self._result = None
        self._started = False

    def cancel(self, reason='CANCELLED'):
        self.cancel_reason = reason
        self._cancelled.set()

    def check(self):
        if self._cancelled.is_set():
            raise WorkCancelled(self.cancel_reason)
        if not conditions_hold(self.context.state, self.context.conditions):
            raise WorkCancelled('PRECONDITION_FAILED')
        self.deadline.check(self._clock())


def _score(value):
    values = value if isinstance(value, tuple) else (value,)
    if not values or any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
        raise ValueError('scorer must return finite numeric scalar or tuple')
    return tuple(values)


@dataclass(frozen=True, slots=True, kw_only=True)
class RefreshReceipt:
    receipt_id: str
    logical_plan_id: str
    previous_decision_id: str
    decision_id: str
    previous_generation: int
    generation: int
    proof_id: str
    previous_binding_id: str
    current_binding_id: str
    context_digest: str
    first_seen_ns: int
    deadline_ns: int
    execution_reserve_ns: int
    valid_until_ns: int


@dataclass(frozen=True, slots=True)
class RefreshedDecision:
    token: WorkToken
    decision: Decision
    receipt: RefreshReceipt


class ExecutionAuthorityError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ExecutionPermit:
    decision: Decision
    _validate: object

    def check(self):
        """Recheck immediately before the single bounded backend send call."""
        self._validate()


class PrecomputeScheduler:
    """One current task; begin supersedes, invalidate compares full bindings.

    Current contexts must be reconstructed from the caller's latest structured
    state and GameWorld.legal_actions; old snapshots cannot verify themselves.
    conditions are factual structured premises, not an alternative rules engine.
    """
    def __init__(self, clock=time.monotonic_ns):
        self._clock = clock
        self._lock = RLock()
        self._generation = 0
        self._active = None
        self._committed = None
        self._window_origins = {}
        self._refresh_records = {}

    def begin(self, context: PlanningContext, deadline: WindowDeadline):
        # Deadline origin cannot be extended by starting a replacement task.
        key = (context.state.session_id, context.window_id)
        with self._lock:
            origin = self._window_origins.get(key)
            anchor = (deadline.first_seen_ns, deadline.deadline_ns, deadline.execution_reserve_ns)
            if origin is not None and origin != anchor:
                raise ValueError('same window cannot reset its deadline')
            deadline.check(self._clock())
            self._window_origins[key] = anchor
            if self._active is not None:
                self._active.cancel('SUPERSEDED')
            self._generation += 1
            self._committed = None
            token = WorkToken(context, deadline, self._generation, self._clock)
            self._active = token
            return token

    def invalidate(self, current: PlanningContext):
        with self._lock:
            if self._active is not None and self._active.context.fingerprint != current.fingerprint:
                self._active.cancel('BINDINGS_CHANGED')
                self._committed = None
                return True
            return False

    def cancel(self, reason='CANCELLED'):
        with self._lock:
            if self._active is not None:
                self._active.cancel(reason)
            self._committed = None

    def evaluate(self, token: WorkToken, scorer=None):
        """scorer(detached_action, token) must check token during expensive work.

        Returns an auditable Decision, even when interrupted; only commit() can
        publish. No scorer => no scores and no invented strategic preference.
        """
        with self._lock:
            if self._active is not token or token._started:
                raise ValueError('task is not current or has already started')
            token._started = True
        context = token.context
        ids = context.legal_action_ids
        rows, reason, width = [], None, None
        try:
            token.check()
            if scorer is None:
                reason = 'SCORER_REQUIRED'
            else:
                for aid, action in zip(ids, context.legal_actions):
                    token.check()
                    value = _score(scorer(to_dict(action), token))
                    token.check()  # Late/noncooperative results do not count.
                    if width is not None and len(value) != width:
                        raise ValueError('incomparable scorer tuple lengths')
                    width = len(value)
                    rows.append({'action_id': aid, 'score': value})
        except (WorkCancelled, DeadlineExpired) as exc:
            reason = str(exc)
        except Exception as exc:
            reason = 'SCORER_ERROR:' + type(exc).__name__
        complete = len(rows) == len(ids) and reason is None
        selected = max(rows, key=lambda r: r['score'])['action_id'] if complete and rows else None
        coverage = {'schema_version': 'local-root-coverage/1.0',
            'candidate_scope': 'ALL_SUPPLIED_LEGAL_ACTIONS', 'candidate_count': len(ids),
            'evaluated_ids': [r['action_id'] for r in rows],
            'unevaluated_ids': list(ids[len(rows):]), 'rankings': rows,
            'stop_reason': reason or ('NO_LEGAL_ACTIONS' if not ids else 'ALL_ROOTS_EVALUATED'),
            'root_complete': complete, 'strict_search_complete': False,
            'global_optimum_proven': False, 'search_depth': None, 'scenario_count': None,
            'evaluation_method': 'CALLER_LOCAL_SCORER' if scorer is not None else 'NONE',
            'model_api_calls': 0, 'task_generation': token.generation,
            'context_digest': context.fingerprint,
            'planning_deadline_monotonic_ns': token.deadline.planning_deadline_ns}
        result = Decision(session_id=context.state.session_id,
            decision_id=f'local:{token.generation}:{context.fingerprint}',
            state_revision=context.state.revision, ruleset_version=context.state.ruleset_version,
            planner_version=context.planner_version, actor=context.actor, window_id=context.window_id,
            legal_action_ids=ids, selected_action_id=selected, evaluated_count=len(rows),
            root_complete=complete, window_first_seen_monotonic_ns=token.deadline.first_seen_ns,
            deadline_monotonic_ns=token.deadline.deadline_ns, conditions=context.conditions,
            invalidation_keys=context.invalidation_keys, coverage=coverage)
        with self._lock:
            token._result = result
        return result

    def commit(self, token: WorkToken, decision: Decision, current: PlanningContext):
        """Recheck all bindings and reserve before publishing; return bool."""
        with self._lock:
            if self._active is not token or token.generation != self._generation:
                return False
            if token.context.fingerprint != current.fingerprint:
                token.cancel('BINDINGS_CHANGED')
                self._committed = None
                return False
            try:
                token.check()
            except (WorkCancelled, DeadlineExpired):
                self._committed = None
                return False
            if (decision is not token._result or decision.selected_action_id is None
                    or not decision.root_complete or not decision.is_current(
                        session_id=current.state.session_id, state_revision=current.state.revision,
                        ruleset_version=current.state.ruleset_version, window_id=current.window_id,
                        legal_action_ids=current.legal_action_ids, now_monotonic_ns=self._clock())):
                return False
            # Fingerprinting and condition checks consume time too.
            try:
                token.check()
            except (WorkCancelled, DeadlineExpired):
                self._committed = None
                return False
            self._committed = decision
            return True

    def current_decision(self, current: PlanningContext):
        """No unchecked cached action access; revalidate on every read."""
        with self._lock:
            if self._active is None or self._committed is None:
                return None
            decision = self._committed
            return decision if self.commit(self._active, decision, current) else None

    @staticmethod
    def _binding_matches(context, binding):
        projection = binding.projection
        return (binding.readiness == 'READY' and not binding.blockers
            and content_digest(to_dict(context.state)) == binding.raw_state_digest == content_digest(to_dict(binding.state))
            and content_digest(to_dict(binding.frame)) == binding.raw_frame_digest
            and binding.state.frame_id == binding.frame.frame_id
            and binding.state.session_id == binding.frame.session_id
            and binding.observation_revision == context.state.revision
            and projection['actor'] == context.actor
            and projection['window_instance_id'] == context.window_id
            and projection['planner_version'] == context.planner_version
            and projection['ruleset_version'] == context.state.ruleset_version
            and projection['legal_actions_digest'] == content_digest(
                sorted(content_digest(a) for a in context.legal_actions)))

    def _verify_receipt_locked(self, receipt, current, decision=None, successor=None):
        record = self._refresh_records.get(getattr(receipt, 'receipt_id', None))
        if record is None or record['receipt'] is not receipt:
            return False
        token, bound_decision = record['token'], record['decision']
        if (self._active is not token or self._generation != receipt.generation
                or self._committed is not bound_decision or token._result is not bound_decision
                or token._cancelled.is_set() or decision is not None and decision is not bound_decision
                or current.fingerprint != receipt.context_digest
                or token.context.fingerprint != receipt.context_digest
                or not self._binding_matches(current, record['current'])
                or not conditions_hold(current.state, current.conditions)):
            return False
        now = self._clock()
        if not receipt.first_seen_ns <= now < min(receipt.deadline_ns, receipt.valid_until_ns):
            return False
        token.deadline.check(now, planning=False)
        if successor is not None:
            # During a chain refresh, the new adjacent binding is now latest;
            # the registered prior receipt still must be active and unexpired.
            return (record['adapter'].latest is successor
                and successor.previous_binding_id == record['current'].binding_id
                and record['adapter']._proofs.get(record['proof'].proof_id) is record['proof']
                and record['proof'].validated_at_ns <= now < record['proof'].valid_until_ns)
        return record['adapter'].verify_refresh(record['proof'], record['previous'], record['current'],
            now_ns=now, scheduler_generation=receipt.previous_generation,
            logical_plan_id=receipt.logical_plan_id, deadline_first_seen_ns=receipt.first_seen_ns,
            deadline_ns=receipt.deadline_ns)

    def refresh_evidence(self, token, decision, current, *, adapter, proof,
                         previous_binding, current_binding):
        """CAS an already committed complete decision to fresh equivalent facts.

        Returns RefreshedDecision or None. The real semantic adapter lock is held
        across proof validation and scheduler publication (scheduler -> adapter
        lock order); no caller-supplied boolean verifier is accepted. No scoring,
        deadline extension, old-object mutation, or implicit revision relaxation.
        """
        from screen_bridge.semantic_state import SemanticStateAdapter, RefreshProof, SemanticBinding
        if (type(adapter) is not SemanticStateAdapter or not isinstance(proof, RefreshProof)
                or not isinstance(previous_binding, SemanticBinding)
                or not isinstance(current_binding, SemanticBinding)
                or not isinstance(current, PlanningContext)):
            return None
        with self._lock, adapter._lock:
            if (self._active is not token or token.generation != self._generation
                    or self._committed is not decision or token._result is not decision
                    or token._cancelled.is_set() or not decision.root_complete
                    or decision.selected_action_id is None
                    or decision.evaluated_count != len(token.context.legal_actions)
                    or decision.coverage.get('task_generation') != token.generation
                    or decision.coverage.get('context_digest') != token.context.fingerprint
                    or set(decision.coverage.get('evaluated_ids', ())) != set(decision.legal_action_ids)
                    or decision.coverage.get('unevaluated_ids')):
                return None
            old = token.context
            if (old.actor != current.actor or old.window_id != current.window_id
                    or old.state.session_id != current.state.session_id
                    or old.state.ruleset_version != current.state.ruleset_version
                    or old.planner_version != current.planner_version
                    or set(old.legal_action_ids) != set(current.legal_action_ids)
                    or set(decision.legal_action_ids) != set(current.legal_action_ids)
                    or old.conditions != current.conditions or old.invalidation_keys != current.invalidation_keys
                    or not conditions_hold(old.state, old.conditions)
                    or not conditions_hold(current.state, current.conditions)
                    or not self._binding_matches(old, previous_binding)
                    or not self._binding_matches(current, current_binding)):
                return None
            deadline = token.deadline
            key = (old.state.session_id, old.window_id)
            if (self._window_origins.get(key) != (deadline.first_seen_ns, deadline.deadline_ns,
                                                deadline.execution_reserve_ns)
                    or decision.window_first_seen_monotonic_ns != deadline.first_seen_ns
                    or decision.deadline_monotonic_ns != deadline.deadline_ns):
                return None
            logical = decision.coverage.get('logical_plan_id', decision.decision_id)
            # A refreshed lineage cannot be revived after its receipt expires,
            # nor switched to another adapter/previous binding with equal data.
            previous_receipt_id = decision.coverage.get('refresh_receipt_id')
            if previous_receipt_id is not None:
                prior = self._refresh_records.get(previous_receipt_id)
                if (prior is None or prior['adapter'] is not adapter
                        or prior['current'] is not previous_binding
                        or not self._verify_receipt_locked(prior['receipt'], old, decision, current_binding)):
                    return None
            now = self._clock()
            if not adapter.verify_refresh(proof, previous_binding, current_binding, now_ns=now,
                    scheduler_generation=token.generation, logical_plan_id=logical,
                    deadline_first_seen_ns=deadline.first_seen_ns, deadline_ns=deadline.deadline_ns):
                return None
            generation = self._generation + 1
            receipt_id = 'receipt:' + uuid4().hex
            new_id = f'refresh:{generation}:{current.fingerprint}'
            receipt = RefreshReceipt(receipt_id=receipt_id, logical_plan_id=logical,
                previous_decision_id=decision.decision_id, decision_id=new_id,
                previous_generation=token.generation, generation=generation, proof_id=proof.proof_id,
                previous_binding_id=previous_binding.binding_id, current_binding_id=current_binding.binding_id,
                context_digest=current.fingerprint, first_seen_ns=deadline.first_seen_ns,
                deadline_ns=deadline.deadline_ns, execution_reserve_ns=deadline.execution_reserve_ns,
                valid_until_ns=proof.valid_until_ns)
            coverage = to_dict(decision.coverage)
            lineage = list(coverage.get('refresh_lineage', ()))
            lineage.append({'proof_id': proof.proof_id, 'previous_binding_id': previous_binding.binding_id,
                'current_binding_id': current_binding.binding_id,
                'previous_raw_revision': old.state.revision, 'current_raw_revision': current.state.revision,
                'previous_raw_digest': previous_binding.raw_state_digest,
                'current_raw_digest': current_binding.raw_state_digest,
                'semantic_digest': current_binding.semantic_digest,
                'previous_generation': token.generation, 'generation': generation})
            coverage.update(task_generation=generation, context_digest=current.fingerprint,
                logical_plan_id=logical, refresh_lineage=lineage, refresh_receipt_id=receipt_id)
            refreshed = replace(decision, decision_id=new_id, state_revision=current.state.revision,
                                coverage=coverage)
            new_token = WorkToken(current, deadline, generation, self._clock)
            new_token._result, new_token._started = refreshed, True
            # Recheck after hashing/building; a proof can expire while preparing.
            now = self._clock()
            if (self._active is not token or self._committed is not decision or token._cancelled.is_set()
                    or not adapter.verify_refresh(proof, previous_binding, current_binding, now_ns=now,
                        scheduler_generation=token.generation, logical_plan_id=logical,
                        deadline_first_seen_ns=deadline.first_seen_ns, deadline_ns=deadline.deadline_ns)):
                return None
            token.cancel('EVIDENCE_REFRESHED')
            self._generation, self._active, self._committed = generation, new_token, refreshed
            self._refresh_records[receipt_id] = {'receipt': receipt, 'token': new_token,
                'decision': refreshed, 'adapter': adapter, 'proof': proof,
                'previous': previous_binding, 'current': current_binding}
            return RefreshedDecision(new_token, refreshed, receipt)

    def verify_refresh_receipt(self, receipt, *, current, decision=None):
        """Instance-registered receipt gate for execution, using final deadline.

        A copied/serialized receipt is insufficient: identity, active generation,
        latest semantic binding, raw context and proof age are rechecked each time.
        Does not grant permission to send input or assert effect confirmation.
        """
        with self._lock:
            record = self._refresh_records.get(getattr(receipt, 'receipt_id', None))
            if record is None or not isinstance(current, PlanningContext):
                return False
            with record['adapter']._lock:
                try:
                    return self._verify_receipt_locked(receipt, current, decision)
                except (ValueError, DeadlineExpired):
                    return False

    def decision_for_execution(self, receipt, *, current):
        with self._lock:
            return self._committed if self.verify_refresh_receipt(receipt, current=current) else None

    @contextmanager
    def execution_authority(self, token, decision, *, current, receipt=None):
        """Hold scheduler -> semantic-adapter locks through one backend send.

        Yields ExecutionPermit. Call permit.check() immediately before send;
        don't await, call back into state/planner code, or reuse/transfer permits.
        Failure raises ExecutionAuthorityError. Expiry is rechecked on normal
        exit: if send already occurred that exception does NOT undo the input.
        Backend exceptions propagate unchanged and always release both locks.
        This orders cooperating in-process calls, not OS/game-global events.
        Normal scoring/start/commit budgets remain untouched.
        """
        with self._lock:
            record = self._refresh_records.get(getattr(receipt, 'receipt_id', None))
            if receipt is not None and (record is None or record['receipt'] is not receipt):
                raise ExecutionAuthorityError('UNREGISTERED_REFRESH_RECEIPT')
            adapter_guard = record['adapter']._lock if record is not None else nullcontext()
            with adapter_guard:
                owner, live = get_ident(), True

                def validate():
                    if not live or get_ident() != owner:
                        raise ExecutionAuthorityError('PERMIT_OUTSIDE_SEND_BOUNDARY')
                    if (not isinstance(current, PlanningContext)
                            or self._active is not token or token.generation != self._generation
                            or token._cancelled.is_set() or self._committed is not decision
                            or token._result is not decision or decision.selected_action_id is None
                            or not decision.root_complete
                            or decision.evaluated_count != len(current.legal_actions)
                            or token.context.fingerprint != current.fingerprint
                            or decision.coverage.get('context_digest') != current.fingerprint
                            or decision.coverage.get('task_generation') != token.generation
                            or set(decision.legal_action_ids) != set(current.legal_action_ids)
                            or decision.actor != current.actor or decision.window_id != current.window_id
                            or decision.planner_version != current.planner_version
                            or not conditions_hold(current.state, current.conditions)):
                        raise ExecutionAuthorityError('CURRENT_COMMITTED_DECISION_REQUIRED')
                    deadline = token.deadline
                    anchor = (deadline.first_seen_ns, deadline.deadline_ns, deadline.execution_reserve_ns)
                    if (self._window_origins.get((current.state.session_id,current.window_id)) != anchor
                            or decision.deadline_monotonic_ns != deadline.deadline_ns
                            or decision.window_first_seen_monotonic_ns != deadline.first_seen_ns):
                        raise ExecutionAuthorityError('ORIGINAL_DEADLINE_MISMATCH')
                    try:
                        if receipt is None:
                            if decision.coverage.get('refresh_receipt_id') is not None:
                                raise ExecutionAuthorityError('REFRESH_RECEIPT_REQUIRED')
                            if not decision.is_current(session_id=current.state.session_id,
                                    state_revision=current.state.revision,
                                    ruleset_version=current.state.ruleset_version, window_id=current.window_id,
                                    legal_action_ids=current.legal_action_ids, now_monotonic_ns=self._clock()):
                                raise ExecutionAuthorityError('STALE_DECISION_OR_FINAL_DEADLINE')
                        elif not self._verify_receipt_locked(receipt,current,decision):
                            raise ExecutionAuthorityError('REFRESH_RECEIPT_NOT_CURRENT')
                        deadline.check(self._clock(),planning=False)
                    except (DeadlineExpired, ValueError) as exc:
                        raise ExecutionAuthorityError('SEND_DEADLINE_OR_BINDING_REJECTED') from exc

                try:
                    validate()
                    yield ExecutionPermit(decision,validate)
                    validate()
                finally:
                    live = False
