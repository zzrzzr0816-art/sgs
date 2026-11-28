"""Synthetic UI evidence and clocks only; never device or recognition evidence."""
from dataclasses import replace
import pytest
from decision_engine.precompute_scheduler import PlanningContext, PrecomputeScheduler
from decision_engine.deadline import WindowDeadline
from screen_bridge.pipeline_contracts import Frame, Observation, ObservedState
from screen_bridge.touch_points import TouchPoint
from screen_bridge.input_backend import DryRunBackend
from screen_bridge.action_executor import ActionExecutor, ExecutionLease, UIActionMapping


class Clock:
    now = 100
    def __call__(self):
        return self.now


class Harness:
    def __init__(self, action=None):
        self.clock = Clock()
        self.scheduler = PrecomputeScheduler(self.clock)
        state = ObservedState(session_id='s', revision=1, frame_id='f0',
            players={f'P{i}': {'hp': {'status': 'CONFIRMED', 'value': 3}} for i in range(1, 5)},
            ruleset_version='r', turn={}, phase={}, window={'id': 'w'})
        self.context = PlanningContext(state=state, actor='P1', window_id='w',
            planner_version='p', legal_actions=(action or dict(type='USE', actor='P1',
                materials=['c1', 'c2'], targets=['P2', 'P3']),),
            conditions={'all': [{'op': 'EQ', 'path': ['players', 'P1', 'hp', 'value'], 'value': 3}]})
        self.deadline = WindowDeadline(first_seen_ns=100, deadline_ns=10_000_000_100,
                                       execution_reserve_ns=1_000_000_000)
        self.token = self.scheduler.begin(self.context, self.deadline)
        self.decision = self.scheduler.evaluate(self.token, lambda a, t: 1)
        assert self.scheduler.commit(self.token, self.decision, self.context)
        self.backend = DryRunBackend(self.clock)
        self.executor = ActionExecutor(self.backend, self.scheduler, clock=self.clock)
        self.lease = ExecutionLease(owner='execution-test', session_id='s', window_id='w',
                                   expires_ns=20_000_000_100)
        self.n = 0
        self.ui_mapping = UIActionMapping(action_id=self.decision.selected_action_id,
            materials=() if action else ('c1', 'c2'), targets=() if action else ('P2', 'P3'),
            confirm_object_id='confirm')

    def frame(self, **changes):
        self.n += 1
        self.clock.now += 10
        args = dict(session_id='s', frame_id=f'f{self.n}', source='TEST',
            layout_version='l', image_ref=f'synthetic:{self.n}', width=100, height=100,
            window_id='w', capture_monotonic_ns=self.clock.now)
        return Frame(**(args | changes))

    def start(self, **changes):
        return self.executor.start(self.decision, self.token, self.context,
            self.frame(), lease=changes.get('lease', self.lease),
            ui_mapping=changes.get('ui_mapping', self.ui_mapping))

    def point(self, frame, **changes):
        obj = self.executor.sequence[self.executor.index][1]
        args = dict(session_id='s', window_id='w', layout_version='l',
            frame_id=frame.frame_id, object_id=obj, bbox=(10, 10, 20, 20), x=15, y=15)
        return TouchPoint(**(args | changes))

    def evidence(self, frame, **changes):
        kind, obj = self.executor.sequence[self.executor.index]
        data = dict(schema='execution-effect/1.0' if kind == 'CONFIRM' else 'execution-ui/1.0',
            decision_id=self.decision.decision_id, action_id=self.decision.selected_action_id,
            execution_id=self.executor.execution_id, step_index=self.executor.index,
            object_id=obj, simulated=True, selected=True, effect_confirmed=True)
        data.update(changes.pop('fields', {}))
        args = dict(session_id='s', frame_id=frame.frame_id, observation_id='o:'+frame.frame_id,
            region='ui', object_type='ACTION_EFFECT' if kind == 'CONFIRM' else 'UI_SELECTION',
            bbox=(10, 10, 20, 20), status='CONFIRMED', method='SYNTHETIC', visible_fields=data)
        return Observation(**(args | changes))

    def send(self, **changes):
        frame = self.frame()
        return self.executor.advance(self.context, frame, lease=self.lease,
                                     point=self.point(frame, **changes))

    def confirm(self, **changes):
        frame = self.frame()
        return self.executor.advance(self.context, frame, lease=self.lease,
                                     evidence=self.evidence(frame, **changes))


def test_complete_materials_targets_confirm_sequence():
    h = Harness()
    assert h.start().status == 'PREPARED'
    for i in range(5):
        assert h.send().status == 'WAITING_CONFIRMATION'
        result = h.confirm()
        assert result.status == ('SIMULATED' if i == 4 else 'PREPARED')
    assert result.dry_run and result.confirmation.time_domain == 'MONOTONIC'
    assert [s['object_id'] for s in result.steps] == ['c1', 'c2', 'P2', 'P3', 'confirm']
    assert all(s['receipt']['simulated'] and s['confirmation'] for s in result.steps)
    assert h.executor.advance(h.context, h.frame(), lease=h.lease) is result
    assert len(h.backend.receipts) == 5
    assert h.start().reason == 'DUPLICATE_ACTION'


@pytest.mark.parametrize('change', [dict(status='UNKNOWN'), dict(status='STALE'),
    dict(status='CANDIDATE'), dict(occluded=True), dict(x=200), dict(x=float('nan')),
    dict(object_id='wrong'), dict(frame_id='old'), dict(layout_version='other')])
def test_invalid_touch_never_sends(change):
    h = Harness(); h.start()
    assert h.send(**change).status == 'REJECTED'
    assert not h.backend.receipts


@pytest.mark.parametrize('changes', [dict(fields={'selected': False}),
    dict(fields={'action_id': 'other'}), dict(fields={'decision_id': 'other'}),
    dict(fields={'step_index': 9}), dict(fields={'object_id': 'other'}),
    dict(fields={'simulated': False}), dict(status='CANDIDATE'), dict(occluded=True)])
def test_unrelated_or_uncertain_selection_stops(changes):
    h = Harness(); h.start(); h.send()
    assert h.confirm(**changes).status == 'REJECTED'
    assert len(h.backend.receipts) == 1


def test_missing_selection_cannot_blindly_send_next_step():
    h = Harness(); h.start(); h.send()
    assert h.send().reason == 'NEW_CONFIRMED_EVIDENCE_REQUIRED'
    assert len(h.backend.receipts) == 1


def test_material_disappearance_is_not_action_effect():
    h = Harness(dict(type='PASS', actor='P1')); h.start(); h.send()
    result = h.confirm(object_type='CARD_LEFT_HAND', fields={'effect_confirmed': False})
    assert result.reason == 'ACTION_EFFECT_REQUIRED'


@pytest.mark.parametrize('change', [dict(window_id='other'), dict(layout_version='other'),
    dict(session_id='other'), dict(capture_monotonic_ns=99),
    dict(capture_monotonic_ns=50_000_000_000),
    dict(source='VIDEO', capture_monotonic_ns=None, pts_ns=100)])
def test_bad_frame_rejected(change):
    h = Harness(); h.start()
    frame = h.frame(**change)
    assert h.executor.advance(h.context, frame, lease=h.lease).status == 'REJECTED'
    assert not h.backend.receipts


def test_stale_frame_rejected():
    h = Harness(); h.start(); frame = h.frame()
    h.clock.now += 1_000_000_001
    assert h.executor.advance(h.context, frame, lease=h.lease).reason == 'STALE_FRAME'


def test_duplicate_and_reversed_frames_rejected():
    for change in ['id', 'time']:
        h = Harness(); h.start(); h.send()
        frame = h.frame(frame_id='f2') if change == 'id' else h.frame(capture_monotonic_ns=100)
        assert h.executor.advance(h.context, frame, lease=h.lease).reason == 'OLD_OR_DUPLICATE_FRAME'


@pytest.mark.parametrize('mode', ['equal_deadline', 'late_deadline', 'late_backend'])
def test_absolute_deadline_includes_backend_and_confirmation(mode):
    h = Harness(); h.start()
    if mode == 'late_backend':
        send = h.backend.send
        def late(**kwargs):
            receipt = send(**kwargs)
            h.clock.now = h.decision.deadline_monotonic_ns
            return receipt
        h.backend.send = late
        result = h.send()
    else:
        h.send()
        h.clock.now = h.decision.deadline_monotonic_ns + (1 if mode == 'late_deadline' else 0)
        frame = h.frame(capture_monotonic_ns=h.clock.now)
        h.clock.now = h.decision.deadline_monotonic_ns + (1 if mode == 'late_deadline' else 0)
        result = h.executor.advance(h.context, frame, lease=h.lease, evidence=h.evidence(frame))
    assert result.status == 'TIMEOUT'


@pytest.mark.parametrize('mode', ['missing', 'failed', 'real', 'wrong', 'exception'])
def test_invalid_receipts_stop(mode):
    h = Harness(); h.start(); send = h.backend.send
    def bad(**kwargs):
        receipt = send(**kwargs)
        if mode == 'exception':
            raise RuntimeError('synthetic backend failure')
        if mode == 'missing':
            return None
        return replace(receipt, **({'accepted': False} if mode == 'failed'
            else {'simulated': False} if mode == 'real' else {'step_index': 99}))
    h.backend.send = bad
    result = h.send()
    assert result.status == 'REJECTED' and len(result.steps) == 1


def test_lease_cancellation_and_expiry():
    h = Harness(); assert h.start(lease=None).status == 'REJECTED'
    h = Harness(); h.start()
    assert h.executor.advance(h.context, h.frame(), lease=replace(h.lease, owner='other')).status == 'REJECTED'
    h = Harness(); h.start(); h.clock.now = h.lease.expires_ns
    assert h.executor.advance(h.context, h.frame(), lease=h.lease).status == 'TIMEOUT'
    h = Harness(); h.start(); assert h.executor.cancel().status == 'CANCELLED'
    h.send(); assert not h.backend.receipts


def test_state_revision_change_is_not_bypassed():
    h = Harness(); h.start(); h.send()
    current = replace(h.context, state=replace(h.context.state, revision=2))
    assert h.executor.advance(current, h.frame(), lease=h.lease).reason == 'DECISION_BINDINGS_CHANGED'


@pytest.mark.parametrize('mode', ['rule', 'actor', 'planner', 'condition', 'unknown', 'invalidation'])
def test_all_context_bindings_rechecked_before_input(mode):
    h = Harness(); h.start()
    if mode == 'rule':
        current = replace(h.context, state=replace(h.context.state, ruleset_version='r2'))
    elif mode == 'actor':
        current = replace(h.context, actor='P2', legal_actions=({'actor': 'P2', 'type': 'PASS'},))
    elif mode == 'planner':
        current = replace(h.context, planner_version='p2')
    elif mode == 'condition':
        current = replace(h.context, conditions={})
    elif mode == 'invalidation':
        current = replace(h.context, invalidation_keys=('new',))
    else:
        players = {p: dict(values) for p, values in h.context.state.players.items()}
        players['P1']['hp'] = {'status': 'UNKNOWN', 'value': 3}
        current = replace(h.context, state=replace(h.context.state, players=players))
    assert h.executor.advance(current, h.frame(), lease=h.lease).reason == 'DECISION_BINDINGS_CHANGED'
    assert not h.backend.receipts


def test_no_uncommitted_or_partial_decision_can_start():
    h = Harness()
    h.token = h.scheduler.begin(h.context, h.deadline)
    h.decision = h.scheduler.evaluate(h.token)
    assert h.start().reason == 'UNCOMMITTED_DECISION'


def test_wrong_start_window_is_rejected_even_with_valid_context():
    h = Harness()
    result = h.executor.start(h.decision, h.token, h.context, h.frame(window_id='other'),
        lease=h.lease, ui_mapping=h.ui_mapping)
    assert result.reason == 'DECISION_FRAME_MISMATCH'


def test_backend_type_is_closed():
    with pytest.raises(ValueError, match='DRY_RUN'):
        ActionExecutor(object(), object())


def test_frame_before_start_or_gap_cannot_drive_input():
    for changes in [dict(capture_monotonic_ns=100), dict(dropped_before=1)]:
        h = Harness(); h.start(); frame = h.frame(**changes)
        assert h.executor.advance(h.context, frame, lease=h.lease).status == 'REJECTED'
        assert not h.backend.receipts


def test_receipt_time_and_post_receipt_frame_must_be_causal():
    h = Harness(); h.start(); h.send()
    frame = h.frame(capture_monotonic_ns=h.executor.pending.acknowledged_ns)
    assert h.executor.advance(h.context, frame, lease=h.lease,
        evidence=h.evidence(frame)).status == 'REJECTED'
    h = Harness(); h.start(); send = h.backend.send
    h.backend.send = lambda **kw: replace(send(**kw), acknowledged_ns=h.clock.now+1)
    assert h.send().reason == 'INPUT_RECEIPT_INVALID'


def test_live_lease_expiry_and_clock_reversal_are_rejected():
    h = Harness(); h.lease = replace(h.lease, expires_ns=115); h.start()
    assert h.send().reason == 'INPUT_LEASE_REQUIRED'
    h = Harness(); h.start(); h.clock.now = 100
    frame = h.frame(capture_monotonic_ns=100); h.clock.now = 100
    assert h.executor.advance(h.context, frame, lease=h.lease).reason == 'CLOCK_REVERSED'


def test_invalid_mapping_rejected():
    for changes in [dict(schema='unknown'), dict(materials='c1'),
                    dict(targets=('P2', 'P2')), dict(confirm_object_id='')]:
        with pytest.raises(ValueError):
            UIActionMapping(**(dict(action_id='a', materials=(), targets=(),
                                    confirm_object_id='confirm') | changes))


def test_unsupported_nested_world_action_refuses_ui_guess():
    h = Harness(dict(type='USE', actor='P1', parameters={'materials': ['c1']}))
    assert h.start(ui_mapping=None).reason == 'EXPLICIT_ACTION_UI_MAPPING_REQUIRED'


def test_mapping_is_required_even_for_empty_confirm_only_action():
    h = Harness(dict(type='PASS', actor='P1'))
    assert h.start(ui_mapping=None).reason == 'EXPLICIT_ACTION_UI_MAPPING_REQUIRED'
    h = Harness()
    assert h.start(ui_mapping=replace(h.ui_mapping, action_id='wrong')).reason == 'EXPLICIT_ACTION_UI_MAPPING_REQUIRED'
