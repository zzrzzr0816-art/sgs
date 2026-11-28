from dataclasses import replace
from threading import Barrier, Thread, Event
import pytest

from decision_engine.deadline import WindowDeadline, DeadlineExpired
from decision_engine.precompute_scheduler import (PlanningContext, PrecomputeScheduler,
                                                  ExecutionAuthorityError)
from screen_bridge.pipeline_contracts import to_dict
from screen_bridge.semantic_state import SemanticStateAdapter
from test_semantic_state import frame, state, event


ACTIONS = ({'actor': 'P3', 'type': 'PASS', 'revision': 7},
           {'actor': 'P3', 'type': 'END_PLAY_PHASE', 'revision': 7})


class Scenario:
    def __init__(self, *, committed=True, scorer=lambda a, t: int(a['type'] == 'END_PLAY_PHASE'),
                 max_age=1_000_000_000):
        self.now = frame(1).time_ns
        self.scheduler = PrecomputeScheduler(lambda: self.now)
        self.adapter = SemanticStateAdapter(stream_epoch='synthetic', max_frame_age_ns=max_age)
        self.deadline = WindowDeadline(first_seen_ns=0, deadline_ns=1_000_000_000,
                                       execution_reserve_ns=800_000_000)
        self.previous = self.bind(1)
        self.old = self.context(self.previous)
        self.token = self.scheduler.begin(self.old, self.deadline)
        self.decision = self.scheduler.evaluate(self.token, scorer)
        if committed:
            assert self.scheduler.commit(self.token, self.decision, self.old)

    def bind(self, n, *, mutations=(), events=(), **kw):
        f = frame(n)
        args = dict(actor='P3', window_instance_id='w', planner_version='planner1',
            runtime_capability_digest='cap1', world_revision=7, legal_actions=ACTIONS,
            event_frontier_complete=True, now_ns=f.time_ns, events=events,
            ui_evidence={'highlight': f'ui-{n}'})
        args.update(kw)
        return self.adapter.bind(state(n, mutations=mutations, f=f, events=events), f, **args)

    def context(self, binding, **kw):
        args = dict(state=binding.state, actor='P3', window_id='w', planner_version='planner1',
            legal_actions=ACTIONS, conditions={'all': [{'op': 'EQ',
                'path': ['players', 'P1', 'hp', 'value'], 'value': 4}]},
            invalidation_keys=('players', 'window', 'world'))
        args.update(kw)
        return PlanningContext(**args)

    def proof(self, previous, current, token=None, decision=None):
        token = token or self.token
        decision = decision or self.decision
        return self.adapter.prove_refresh(previous, current, now_ns=self.now,
            scheduler_generation=token.generation,
            logical_plan_id=decision.coverage.get('logical_plan_id', decision.decision_id),
            deadline_first_seen_ns=0, deadline_ns=self.deadline.deadline_ns)

    def next(self, **kw):
        self.now = frame(2).time_ns
        current = self.bind(2, **kw)
        return current, self.context(current), self.proof(self.previous, current)

    def refresh(self, binding, context, proof, **kw):
        args = dict(adapter=self.adapter, proof=proof, previous_binding=self.previous,
                    current_binding=binding)
        args.update(kw)
        return self.scheduler.refresh_evidence(self.token, self.decision, context, **args)


def test_atomic_refresh_in_execution_reserve_preserves_plan_scores_and_old_objects():
    s = Scenario()
    history, decision_before = to_dict(s.old.state), to_dict(s.decision)
    b, current, proof = s.next()
    with pytest.raises(DeadlineExpired):
        s.token.check()
    refreshed = s.refresh(b, current, proof)
    assert refreshed is not None
    assert refreshed.token is not s.token and refreshed.decision is not s.decision
    assert refreshed.token.generation == s.token.generation + 1
    assert refreshed.token.deadline is s.deadline
    assert refreshed.decision.coverage['logical_plan_id'] == s.decision.decision_id
    assert refreshed.decision.coverage['rankings'] == s.decision.coverage['rankings']
    assert refreshed.decision.selected_action_id == s.decision.selected_action_id
    assert refreshed.decision.state_revision == b.state.revision
    assert to_dict(s.old.state) == history and to_dict(s.decision) == decision_before
    assert s.token.context is s.old
    assert not s.decision.is_current(session_id='s', state_revision=2, ruleset_version='rules1',
        window_id='w', legal_action_ids=s.old.legal_action_ids, now_monotonic_ns=s.now)
    assert s.scheduler.verify_refresh_receipt(refreshed.receipt, current=current, decision=refreshed.decision)
    assert s.scheduler.decision_for_execution(refreshed.receipt, current=current) is refreshed.decision
    assert not s.scheduler.commit(s.token, s.decision, current)
    # The normal commit path is still bounded by the earlier planning deadline.
    assert not s.scheduler.commit(refreshed.token, refreshed.decision, current)
    assert not s.scheduler.verify_refresh_receipt(refreshed.receipt, current=current)


@pytest.mark.parametrize('path,value', [
    (('players','P1','hp','value'),3), (('players','P3','hand_count','value'),0),
    (('players','P1','skill_state','value'),{'remaining':0}),
    (('players','P1','disabled_skills','value'),['skill.a']),
    (('players','P1','hp','status'),'UNKNOWN'), (('players','P1','hp','status'),'STALE'),
    (('players','P1','hp','source','frame_id'),'f1'),
    (('card_constraints',0,'face_candidates'),[{'name':'闪'}]),
    (('ruleset_version',),'rules2'),
])
def test_changed_game_facts_status_sources_and_raw_context_refuse(path, value):
    s = Scenario(); b, current, proof = s.next(mutations=[(path,value)])
    assert s.refresh(b, current, proof) is None
    assert not s.token._cancelled.is_set()  # Failed refresh has no scheduler mutation.


@pytest.mark.parametrize('kw', [dict(world_revision=8), dict(runtime_capability_digest='cap2'),
    dict(event_frontier_complete=False),
    dict(legal_actions=[{'actor':'P3','type':'PASS','revision':7,'changed':True}])])
def test_world_capability_frontier_and_full_root_changes_refuse(kw):
    s = Scenario(); b, current, proof = s.next(**kw)
    assert s.refresh(b, current, proof) is None


def test_new_event_with_same_final_values_refuses_refresh():
    s = Scenario(); b, current, proof = s.next(events=(event(2),))
    assert b.state.players['P1']['hp']['value'] == s.old.state.players['P1']['hp']['value']
    assert s.refresh(b, current, proof) is None


@pytest.mark.parametrize('field,value', [('planner_version','p2'), ('window_id','other'),
    ('invalidation_keys',('new',)), ('conditions',{}),
    ('legal_actions',({'actor':'P3','type':'PASS','revision':7,'changed':1},))])
def test_new_context_cannot_hide_binding_or_condition_differences(field, value):
    s = Scenario(); b, current, proof = s.next()
    assert s.refresh(b, replace(current, **{field:value}), proof) is None
    assert s.refresh(b, replace(current, state=replace(b.state, frame_id='forged')), proof) is None


def test_old_context_must_match_previous_raw_binding_exactly():
    s = Scenario(); b, current, proof = s.next()
    other = replace(s.previous, raw_state_digest='fake')
    assert s.refresh(b, current, proof, previous_binding=other) is None
    assert s.refresh(b, current, replace(proof)) is None
    class BooleanVerifier:
        def verify_refresh(self, *args, **kwargs): return True
    assert s.refresh(b, current, proof, adapter=BooleanVerifier()) is None


@pytest.mark.parametrize('mode', ['uncommitted', 'incomplete', 'cancelled', 'superseded', 'timed_out'])
def test_no_reviving_uncommitted_incomplete_cancelled_or_timed_out_results(mode):
    s = Scenario(committed=mode not in ('uncommitted','incomplete'),
                 scorer=None if mode == 'incomplete' else lambda a,t: 1)
    b, current, proof = s.next()
    if mode == 'cancelled': s.scheduler.cancel()
    elif mode == 'superseded':
        s.now = 100_000_000
        s.scheduler.begin(s.old, s.deadline)
        s.now = 200_000_000
    elif mode == 'timed_out':
        assert s.scheduler.current_decision(s.old) is None
    assert s.refresh(b, current, proof) is None


def test_proof_and_receipt_expire_and_copies_or_other_instances_refuse():
    s = Scenario(max_age=50_000_000); b, current, proof = s.next()
    refreshed = s.refresh(b, current, proof)
    assert refreshed is not None
    assert not s.scheduler.verify_refresh_receipt(replace(refreshed.receipt), current=current)
    assert not PrecomputeScheduler(lambda:s.now).verify_refresh_receipt(refreshed.receipt, current=current)
    s.now = proof.valid_until_ns
    assert not s.scheduler.verify_refresh_receipt(refreshed.receipt, current=current)
    assert s.scheduler.decision_for_execution(refreshed.receipt, current=current) is None
    s2 = Scenario(max_age=50_000_000); b2, c2, p2 = s2.next(); s2.now = p2.valid_until_ns
    assert s2.refresh(b2,c2,p2) is None


def test_final_deadline_is_never_extended_and_new_scoring_stays_bounded():
    s = Scenario(); b, current, proof = s.next()
    r = s.refresh(b,current,proof)
    assert r.receipt.first_seen_ns == 0 and r.receipt.deadline_ns == 1_000_000_000
    with pytest.raises(DeadlineExpired): s.scheduler.begin(current,s.deadline)
    s.now = 1_000_000_000
    assert not s.scheduler.verify_refresh_receipt(r.receipt,current=current)


def test_cancel_or_new_generation_invalidates_registered_receipt():
    for mode in ('cancel','new_generation'):
        s = Scenario(); b, current, proof = s.next(); r = s.refresh(b,current,proof)
        if mode == 'cancel': s.scheduler.cancel()
        else:
            s.now = 100_000_000
            s.scheduler.begin(current,s.deadline)
            s.now = 200_000_000
        assert not s.scheduler.verify_refresh_receipt(r.receipt,current=current)


def test_two_competing_refreshes_only_one_can_publish():
    s = Scenario(); b, current, proof = s.next()
    barrier, results = Barrier(3), []
    def work():
        barrier.wait(timeout=2)
        results.append(s.refresh(b,current,proof))
    threads = [Thread(target=work) for _ in range(2)]
    for thread in threads: thread.start()
    barrier.wait(timeout=2)
    for thread in threads: thread.join(timeout=2); assert not thread.is_alive()
    assert len([r for r in results if r is not None]) == 1
    assert not s.scheduler.commit(s.token,s.decision,s.old)


def test_chained_refresh_has_new_receipt_same_plan_and_rejects_old_receipt():
    s = Scenario(); b, current, proof = s.next(); first = s.refresh(b,current,proof)
    s.now = frame(3).time_ns
    c = s.bind(3)
    p = s.proof(b,c,first.token,first.decision)
    second = s.scheduler.refresh_evidence(first.token,first.decision,s.context(c),
        adapter=s.adapter,proof=p,previous_binding=b,current_binding=c)
    assert second is not None
    assert len(second.decision.coverage['refresh_lineage']) == 2
    assert second.receipt.logical_plan_id == first.receipt.logical_plan_id
    assert not s.scheduler.verify_refresh_receipt(first.receipt,current=current)
    assert s.scheduler.verify_refresh_receipt(second.receipt,current=s.context(c))


def test_newer_binding_and_expired_old_receipt_do_not_resurrect_lineage():
    s = Scenario(max_age=50_000_000); b, current, proof = s.next(); r = s.refresh(b,current,proof)
    s.now = frame(3).time_ns
    c = s.bind(3); p = s.proof(b,c,r.token,r.decision)
    assert not s.scheduler.verify_refresh_receipt(r.receipt,current=current)
    assert s.scheduler.refresh_evidence(r.token,r.decision,s.context(c),adapter=s.adapter,
        proof=p,previous_binding=b,current_binding=c) is None


@pytest.mark.parametrize('operation',['cancel','bind'])
def test_send_authority_holds_lock_until_single_send_returns(operation):
    s = Scenario(); b,current,proof = s.next(); r = s.refresh(b,current,proof)
    entered, attempted, send_done, mutation_done = Event(),Event(),Event(),Event()
    results, errors = [],[]
    def sender():
        try:
            with s.scheduler.execution_authority(r.token,r.decision,current=current,receipt=r.receipt) as permit:
                permit.check()
                entered.set()
                assert attempted.wait(2)
                assert not mutation_done.wait(.02)
                results.append('SEND')  # A dry-run backend call's bounded body.
                send_done.set()
        except BaseException as exc: errors.append(exc)
    def mutator():
        assert entered.wait(2)
        attempted.set()
        if operation == 'cancel': s.scheduler.cancel()
        else: s.bind(3)
        assert send_done.is_set()
        mutation_done.set()
    threads = [Thread(target=sender),Thread(target=mutator)]
    for t in threads: t.start()
    for t in threads: t.join(3); assert not t.is_alive()
    assert not errors and results == ['SEND'] and mutation_done.is_set()
    assert not s.scheduler.verify_refresh_receipt(r.receipt,current=current)


def test_normal_committed_send_can_use_reserve_but_new_planning_still_cannot():
    s = Scenario(); s.now = 250_000_000
    with s.scheduler.execution_authority(s.token,s.decision,current=s.old) as permit:
        permit.check()
    with pytest.raises(ExecutionAuthorityError): permit.check()
    with pytest.raises(DeadlineExpired): s.scheduler.begin(s.old,s.deadline)
    s.now = 1_000_000_000
    with pytest.raises(ExecutionAuthorityError):
        with s.scheduler.execution_authority(s.token,s.decision,current=s.old): pass


def test_guard_refuses_missing_receipt_stale_context_or_cancelled_generation():
    s = Scenario(); b,current,proof = s.next(); r = s.refresh(b,current,proof)
    for token,decision,ctx,receipt in ((r.token,r.decision,current,None),
            (r.token,r.decision,s.old,r.receipt),(s.token,s.decision,s.old,None)):
        with pytest.raises(ExecutionAuthorityError):
            with s.scheduler.execution_authority(token,decision,current=ctx,receipt=receipt): pass
    s.scheduler.cancel()
    with pytest.raises(ExecutionAuthorityError):
        with s.scheduler.execution_authority(r.token,r.decision,current=current,receipt=r.receipt): pass


def test_guard_expiry_detected_before_send_or_after_side_effect_and_locks_released():
    s = Scenario(); b,current,proof = s.next(); r = s.refresh(b,current,proof)
    with pytest.raises(ExecutionAuthorityError):
        with s.scheduler.execution_authority(r.token,r.decision,current=current,receipt=r.receipt) as permit:
            s.now = 1_000_000_000
            permit.check()  # No send occurred.
    s2 = Scenario(); b,c,p = s2.next(); r2 = s2.refresh(b,c,p); sent = []
    with pytest.raises(ExecutionAuthorityError):
        with s2.scheduler.execution_authority(r2.token,r2.decision,current=c,receipt=r2.receipt):
            sent.append('SEND')
            s2.now = 1_000_000_000  # Exit reports expiry; it cannot undo a send.
    assert sent == ['SEND']
    done = Event()
    t = Thread(target=lambda:(s2.scheduler.cancel(),done.set())); t.start(); t.join(2)
    assert done.is_set()


def test_backend_exception_is_propagated_and_permit_cannot_escape_guard():
    s = Scenario(); escaped = []
    with pytest.raises(OSError,match='backend fixture'):
        with s.scheduler.execution_authority(s.token,s.decision,current=s.old) as permit:
            escaped.append(permit)
            raise OSError('backend fixture')
    with pytest.raises(ExecutionAuthorityError): escaped[0].check()
    done = Event()
    t = Thread(target=lambda:(s.scheduler.cancel(),done.set())); t.start(); t.join(2)
    assert done.is_set()
