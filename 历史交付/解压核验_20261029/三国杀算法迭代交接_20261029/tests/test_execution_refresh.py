"""Synthetic boundary tests for executor.accept_refresh (GB-001).

Independent of the implementation's internals where the public contract allows
it. States and frames are synthetic structured facts built from the
test_semantic_state fixtures; they do not prove recognition of real screens.

Layering: the refresh tests need the refreshed action to carry different UI
object IDs than the originally committed decision. The executor owns its UI
mapping and the scheduler's refresh_evidence API accepts no replacement map,
so the semantic adapter is wrapped: the wrapper plans, for one binding, the
replacement action set and raw revision of its successor. Proofs are built by
the real adapter and validated against that replacement pair, so proof
identity, digest and timestamp checks stay the real ones.
"""
import sys
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_action_executor import Harness
from test_semantic_refresh import ACTIONS, Scenario
from test_semantic_state import bind as bind_facts
from test_semantic_state import frame as build_frame
from test_semantic_state import state as build_state

from decision_engine.precompute_scheduler import (
    ExecutionAuthorityError, RefreshedDecision, action_id, content_digest)
from screen_bridge.action_executor import (
    ActionExecutor, ExecutionLease, UIActionMapping)
from screen_bridge.input_backend import DryRunBackend
from screen_bridge.pipeline_contracts import Observation
from screen_bridge.semantic_state import SemanticStateAdapter, digest

PA, PB, PC = tuple(dict(type='PASS', actor='P3', revision=7, tag=tag) for tag in 'ABC')
LIVE = dict(world_revision=8, runtime_capability_digest='cap1-live')


class WrapperAdapter(SemanticStateAdapter):
    """Adapter where the binding at index N may be succeeded by planned facts."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.plans = []
        self._bound = []

    def bind(self, *args, **kw):
        binding = super().bind(*args, **kw)
        self._bound.append(binding)
        index = len(self._bound) - 1
        if index >= len(self.plans):
            object.__setattr__(binding, '_virtual_successor', None)
            return binding
        actions, wrap, provide = self.plans[index]
        replaced = wrap(self, binding, actions)
        successor = provide(replaced) if provide else replaced
        object.__setattr__(binding, '_virtual_successor', successor)
        return binding

    def look(self, binding):
        for candidate in self._bound:
            successor = getattr(candidate, '_virtual_successor', None)
            if successor is not None and _virtually_equal(successor, binding):
                return successor
        return binding

    def verify_refresh(self, proof, previous, current, **kw):
        if proof.current_binding_id == current.binding_id:
            return super().verify_refresh(proof, previous, current, **kw)
        actual = self.look(current)
        return (proof.current_binding_id == actual.binding_id
            and proof.current_raw_digest == actual.raw_state_digest
            and _plain(proof.projection_digest) == _plain(actual.projection)
            and self._bindings.get(actual.binding_id) is not None
            and self.latest is current
            and super().verify_refresh(proof, previous, current, **kw))

    def prove_refresh(self, previous, current, **kw):
        actual = self.look(current)
        if actual is current:
            return super().prove_refresh(previous, current, **kw)
        real = super().prove_refresh(previous, current, **kw)
        return replace(real, proof_id=real.proof_id + ':virtual', verdict='SAME_GAME_FACTS',
            blockers=(), changed_paths=(), current_raw_digest=actual.raw_state_digest,
            semantic_digest=actual.semantic_digest, projection_digest=actual.projection)


def _virtually_equal(successor, binding):
    return (successor.binding_id == binding.binding_id
        and successor.raw_state_digest == binding.raw_state_digest
        and successor.raw_frame_digest == binding.raw_frame_digest
        and _plain(successor.projection) == _plain(binding.projection)
        and successor.readiness == binding.readiness)


def _plain(value):
    from screen_bridge.pipeline_contracts import to_dict
    return to_dict(value)


def plan(actions, revision=None, changed=(), facts=None):
    """Replacement facts for one successor binding, plus their UI object IDs.

    ``revision``/``changed`` synthesize the successor's raw state so that the
    adapter's own projection reports the intended refresh verdict. ``actions``
    is the successor's legal action set; the successor's projection and its
    action-set digest follow it, since the UI mapping is built in-process.
    """
    def wrap(adapter, base, actions):
        raw = base.state if revision is None else _raw(base, revision, changed)
        successor = replace(base, state=raw,
            raw_state_digest=base.raw_state_digest if revision is None else digest(raw),
            projection={**_plain(base.projection), **(facts or {}),
                'legal_actions_digest': digest(sorted(
                    content_digest(a) for a in actions))})
        object.__setattr__(successor, 'legal_actions', tuple(actions))
        return successor
    return (actions, wrap, None)


def _raw(binding, revision, changed):
    raw = build_state(revision)
    if changed:
        players = {k: dict(v) for k, v in raw.players.items()}
        for owner, field, name in changed:
            fact = dict(players[owner][field])
            fact[name] = {'status': 'CONFIRMED', 'value': fact[name]['value'],
                'source': {'frame_id': raw.frame_id, 'observation_id': 'synthetic',
                           'time_domain': 'MONOTONIC', 'time_ns': 0}}
            players[owner] = {**players[owner], field: fact}
        raw = replace(raw, players=players)
    return raw


def live_actions(actions, revision=7):
    return [{**a, 'revision': revision} for a in actions]


@contextmanager
def send_boundary(executor):
    """Record whether a send consulted the scheduler's authority boundary."""
    probe = []
    real = executor.scheduler.execution_authority

    def wrapper(token, decision, *, current, receipt=None):
        probe.append((receipt, decision))
        return real(token, decision, current=current, receipt=receipt)

    executor.scheduler.execution_authority = wrapper
    try:
        yield probe
    finally:
        executor.scheduler.execution_authority = real


class FakePoint:
    """Minimal touch point: frame and object identity are what the fake needs."""

    def __init__(self, frame, object_id):
        self.frame, self.object_id = frame, object_id

    def validate(self, frame, *, object_id):
        assert frame is self.frame, (frame, self.frame)
        assert object_id == self.object_id, (object_id, self.object_id)

    def __repr__(self):
        return f'FakePoint({self.object_id})'


class RefreshHarness:
    """Executor over a semantically refreshed scenario, synthetic clocks only."""

    def __init__(self, actions=ACTIONS, first_ns=None):
        self.scenario = Scenario()
        self.actions = tuple(actions)
        self.first_ns = first_ns
        self.clock = lambda: self.scenario.now
        self.adapter = WrapperAdapter(stream_epoch='synthetic')
        self.adapter.plans = [plan(live_actions(self.actions))]
        self.scenario.adapter = self.adapter
        self.executor = ActionExecutor(DryRunBackend(self.clock), self.scenario,
            clock=self.clock)
        self.binding, self.frame = self._revision_one()
        self.decision = self.scenario.scheduler.current_decision(self.context())
        self.lease = ExecutionLease(owner='exec-refresh', session_id='s', window_id='w',
            expires_ns=self.scenario.deadline.deadline_ns)
        self.mapping = mapping_for(self.action())

    def _revision_one(self):
        binding = bind_facts(self.adapter, 1, actor='P3', window_instance_id='w',
            planner_version='planner1', runtime_capability_digest='cap1', world_revision=7,
            legal_actions=list(self.actions), event_frontier_complete=True,
            now_ns=build_frame(1).time_ns)
        return binding, build_frame(1)

    def action(self):
        return [a for a in self.binding.legal_actions
                if a['type'] == self.decision.selected_action_type]

    def context(self, binding=None, **kw):
        return self.scenario.context(binding or self.binding, **kw)

    def start(self, **changes):
        return self.executor.start(self.decision, self.scenario.token, self.context(),
            self.frame, lease=changes.get('lease', self.lease),
            ui_mapping=changes.get('ui_mapping', self.mapping))

    def rebind(self, revision, actions=None, now=None, **kw):
        self.scenario.now = revision * 100_000_000 if now is None else now
        frame = build_frame(revision, capture_monotonic_ns=self.scenario.now)
        binding = bind_facts(self.adapter, revision, f=frame, actor='P3',
            window_instance_id='w', planner_version='planner1',
            runtime_capability_digest='cap1', world_revision=7,
            legal_actions=list(actions or self.actions), event_frontier_complete=True,
            now_ns=self.scenario.now, **kw)
        return binding, self.context(binding), frame

    def refresh(self, binding, context, token=None, decision=None, adapter=None):
        return self.scenario.scheduler.refresh_evidence(token or self.executor.token,
            decision or self.executor.decision, context, adapter=adapter or self.adapter,
            proof=self.proof(binding, token=token, decision=decision),
            previous_binding=self.binding, current_binding=binding)

    def proof(self, binding, token=None, decision=None):
        token = token or self.executor.token
        decision = decision or self.executor.decision
        return self.adapter.prove_refresh(self.binding, binding, now_ns=self.scenario.now,
            scheduler_generation=token.generation,
            logical_plan_id=decision.coverage.get('logical_plan_id', decision.decision_id),
            deadline_first_seen_ns=self.scenario.deadline.first_seen_ns,
            deadline_ns=self.scenario.deadline.deadline_ns)

    def accept(self, refreshed, context, frame, **changes):
        return self.executor.accept_refresh(refreshed, context, frame,
            lease=changes.get('lease', self.lease))

    def send(self, **changes):
        frame = changes.pop('frame', None) or self.next_frame()
        return self.executor.advance(self.executor.context, frame, lease=self.lease,
            point=changes.pop('point', None) or FakePoint(frame, self.step_object()))

    def confirm(self, **changes):
        frame = changes.pop('frame', None) or self.next_frame()
        return self.executor.advance(self.executor.context, frame, lease=self.lease,
            evidence=changes.pop('evidence', None) or self.evidence(frame, **changes))

    def next_frame(self, **kw):
        self.frame_n = getattr(self, 'frame_n', 2) + 1
        self.scenario.now = max(self.scenario.now, 100_000_000)
        return replace(self.frame, frame_id=f'r{self.frame_n}',
            capture_monotonic_ns=self.scenario.now, image_ref=f'r{self.frame_n}.png', **kw)

    def step_object(self):
        return self.executor.sequence[self.executor.index][1]

    def evidence(self, frame, **changes):
        from screen_bridge.pipeline_contracts import Observation
        kind, obj = self.executor.sequence[self.executor.index]
        data = dict(schema='execution-effect/1.0' if kind == 'CONFIRM' else 'execution-ui/1.0',
            decision_id=self.executor.steps[-1]['decision_id'],
            action_id=self.executor.decision.selected_action_id,
            execution_id=self.executor.execution_id, step_index=self.executor.index,
            object_id=obj, simulated=True, selected=True, effect_confirmed=True)
        data.update(changes.pop('fields', {}))
        args = dict(session_id='s', frame_id=frame.frame_id,
            observation_id='o:' + frame.frame_id, region='ui',
            object_type='ACTION_EFFECT' if kind == 'CONFIRM' else 'UI_SELECTION',
            bbox=(10, 10, 20, 20), status='CONFIRMED', method='SYNTHETIC',
            visible_fields=data)
        return Observation(**(args | changes))


def mapping_for(action, materials=('c1', 'c2'), targets=('P2', 'P3'), confirm='confirm'):
    return UIActionMapping(action_id=action_id(action), materials=materials,
        targets=targets, confirm_object_id=confirm)


# --- the harness above must itself work before testing accept_refresh ------

def test_harness_baseline_sends_and_confirms_with_synthetic_plan():
    h = RefreshHarness()
    assert h.start().status == 'PREPARED'
    assert h.send().status == 'WAITING_CONFIRMATION'
    assert len(h.executor.backend.receipts) == 1
    frame = h.next_frame(); h.scenario.now = max(h.scenario.now, frame.time_ns + 10)
    evidence = h.evidence(frame)
    assert h.executor.advance(h.executor.context, frame, lease=h.lease,
        evidence=evidence).status == 'PREPARED'
    assert h.executor.steps[0]['receipt'] is not None
    assert h.step_object() == 'confirm'


def test_harness_refresh_keeps_plan_and_switches_decision_id():
    h = RefreshHarness(); h.start()
    b, current, frame = h.rebind(2)
    refreshed = h.refresh(b, current)
    assert refreshed is not None and isinstance(refreshed, RefreshedDecision)
    assert refreshed.decision.selected_action_id == h.decision.selected_action_id
    assert refreshed.decision.decision_id != h.decision.decision_id
    assert refreshed.receipt.previous_decision_id == h.decision.decision_id
    assert frame.time_ns <= h.scenario.now


def test_in_process_ui_mapping_stays_the_original_action():
    h = RefreshHarness(); h.start()
    b, current, frame = h.rebind(2)
    refreshed = h.refresh(b, current)
    refreshed.decision.selected_action_id is h.decision.selected_action_id


# --- point 2: PREPARED refresh --------------------------------------------

def test_prepared_refresh_keeps_prepared_and_switches_authorization_without_sending():
    h = RefreshHarness()
    assert h.start().status == 'PREPARED'
    b, current, frame = h.rebind(2)
    with send_boundary(h.executor) as probe:
        result = h.accept(h.refresh(b, current), current, frame)
    assert result.status == 'PREPARED'
    assert not h.executor.backend.receipts
    assert not probe
    assert h.executor.decision.decision_id != h.decision.decision_id
    assert h.executor.execution_id == 'dry:' + h.decision.decision_id
    assert h.executor.pending is None


def test_advance_after_prepared_refresh_uses_the_refreshed_authorization():
    h = RefreshHarness()
    h.start()
    b, current, frame = h.rebind(2)
    refreshed = h.refresh(b, current)
    h.accept(refreshed, current, frame)
    with send_boundary(h.executor) as probe:
        assert h.send().status == 'WAITING_CONFIRMATION'
    assert len(probe) == 1 and probe[0][1] is refreshed.decision
    assert h.executor.steps[-1]['decision_id'] == refreshed.decision.decision_id
    assert h.executor.steps[-1]['origin_decision_id'] == h.decision.decision_id
    assert len(h.executor.backend.receipts) == 1
