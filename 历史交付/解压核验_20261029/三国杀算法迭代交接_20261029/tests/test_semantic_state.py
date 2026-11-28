from copy import deepcopy
from dataclasses import replace
import pytest

from screen_bridge.pipeline_contracts import Frame, ObservedState, ObservedEvent, EvidenceRef, Decision, to_dict
from screen_bridge.object_tracker import PLAYER_FIELDS
from screen_bridge.semantic_state import SemanticStateAdapter, SemanticStateError, digest


def frame(n, **kw):
    return Frame(**(dict(session_id='s', frame_id=f'f{n}', source='TEST',
        capture_monotonic_ns=n * 100_000_000, window_id='w', layout_version='layout',
        image_ref=f'{n}.png', width=100, height=100) | kw))


def state(n, *, mutations=(), events=(), f=None):
    f = f or frame(n)
    def fact(value):
        return dict(status='CONFIRMED', value=value, source=dict(frame_id=f.frame_id,
            observation_id=f'{f.frame_id}:p', time_domain=f.time_domain, time_ns=f.time_ns))
    players = {}
    for i in range(1, 5):
        values = dict(hp=4, max_hp=4, alive=True, general_id='synthetic.installed', team=i % 2,
            seat_id=i, hand_count=1, equipment=[], judge_zone=[], armor=0, marks={}, usage_counter={},
            native_skills=['skill.a'], granted_skills=[], temporary_skills=[], disabled_skills=[])
        assert set(values) == PLAYER_FIELDS
        values['skill_state'] = {'suspended': [], 'remaining': 1}
        players[f'P{i}'] = {k: fact(v) for k, v in values.items()}
    constraints = [dict(kind='VISUAL_TRACK', session_id=f.session_id, track_id='track1',
        region='SELF_HAND', owner='P3', last_frame_id=f.frame_id, status='CONFIRMED',
        face_candidates=[{'name': '杀', 'suit': 'club', 'rank': 8, 'face_status': 'CONFIRMED'}],
        equivalence_group='g1', identity_kind='VISUAL_TRACK')]
    data = dict(session_id=f.session_id, revision=n, frame_id=f.frame_id, players=players,
        ruleset_version='rules1', turn=fact('P3'), phase=fact('PLAY'), window=fact('w'),
        card_constraints=constraints, source_event_ids=[e.event_id for e in events])
    for path, value in mutations:
        parent = data
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = value
    return ObservedState(**data)


def bind(adapter, n, *, mutations=(), f=None, events=(), raw=None, **kw):
    f = f or frame(n)
    raw = raw or state(n, mutations=mutations, f=f, events=events)
    args = dict(actor='P3', window_instance_id='w', planner_version='planner1',
        runtime_capability_digest='cap1', world_revision=7,
        legal_actions=[{'type': 'pass', 'actor': 'P3'}],
        event_frontier_complete=True, now_ns=f.time_ns, events=events)
    return adapter.bind(raw, f, **(args | kw))


def proof(adapter, a, b, **kw):
    return adapter.prove_refresh(a, b, **(dict(now_ns=b.frame.time_ns, scheduler_generation=2,
        logical_plan_id='plan1', deadline_first_seen_ns=0, deadline_ns=1_000_000_000) | kw))


def verify(adapter, p, a, b, **kw):
    return adapter.verify_refresh(p, a, b, **(dict(now_ns=b.frame.time_ns, scheduler_generation=2,
        logical_plan_id='plan1', deadline_first_seen_ns=0, deadline_ns=1_000_000_000) | kw))


def event(n, **kw):
    f = frame(n)
    return ObservedEvent(**(dict(session_id='s', event_id=f'event{n}', event_type='SKILL_ACTIVATE',
        status='CONFIRMED', evidence=EvidenceRef(session_id='s', frame_ids=(f.frame_id,),
        time_domain=f.time_domain, start_ns=f.time_ns, end_ns=f.time_ns), fields={'counter_changed': True}) | kw))


def test_same_reobserved_facts_ui_change_refresh_and_raw_history_immutable():
    adapter = SemanticStateAdapter(stream_epoch='epoch')
    a = bind(adapter, 1)
    history = to_dict(a.state)
    b = bind(adapter, 2, ui_evidence={'highlight': 'track1', 'selected': ['P1'], 'bbox': [1, 1, 9, 9]})
    assert a.semantic_digest == b.semantic_digest
    assert a.raw_state_digest != b.raw_state_digest and a.observation_revision + 1 == b.observation_revision
    assert a.semantic_revision == b.semantic_revision
    assert b.state is adapter.latest.state
    p = proof(adapter, a, b)
    assert p.can_refresh and p.verdict == 'SAME_GAME_FACTS' and verify(adapter, p, a, b)
    assert to_dict(a.state) == history
    with pytest.raises(TypeError):
        b.projection['players']['P1']['hp']['value'] = 99
    assert b.raw_state_digest == digest(b.state)


def test_old_decision_revision_check_is_not_bypassed_or_mutated():
    adapter = SemanticStateAdapter(stream_epoch='epoch')
    a, b = bind(adapter, 1), bind(adapter, 2)
    d = Decision(session_id='s', decision_id='d', state_revision=1, ruleset_version='rules1',
        planner_version='planner1', actor='P3', window_id='w', legal_action_ids=('pass',),
        selected_action_id='pass', evaluated_count=1, root_complete=True,
        window_first_seen_monotonic_ns=0, deadline_monotonic_ns=1_000_000_000, conditions={})
    assert proof(adapter, a, b).can_refresh
    assert not d.is_current(session_id='s', state_revision=b.observation_revision, ruleset_version='rules1',
        window_id='w', legal_action_ids=('pass',), now_monotonic_ns=b.frame.time_ns)
    assert d.state_revision == 1


@pytest.mark.parametrize('path,value', [
    (('players','P1','hp','value'),3), (('players','P3','hand_count','value'),0),
    (('players','P1','general_id','value'),'other.series'),
    (('players','P1','usage_counter','value'),{'skill.a':1}),
    (('players','P1','granted_skills','value'),['new.skill']),
    (('players','P1','disabled_skills','value'),['skill.a']),
    (('players','P1','temporary_skills','value'),['temp.skill']),
    (('players','P1','skill_state','value'),{'suspended':['skill.a'],'remaining':1}),
    (('players','P1','equipment','value'),[{'name':'武器'}]),
    (('players','P1','judge_zone','value'),[{'name':'乐不思蜀'}]),
    (('players','P1','alive','value'),False), (('phase','value'),'FINISH'),
    (('turn','value'),'P1'), (('ruleset_version',),'rules2'),
    (('card_constraints',0,'owner'),'P1'), (('card_constraints',0,'region'),'TABLE'),
    (('card_constraints',0,'track_id'),'track2'), (('card_constraints',0,'equivalence_group'),'g2'),
    (('card_constraints',0,'face_candidates'),[{'name':'闪','suit':'diamond','rank':6}]),
])
def test_game_rule_skill_and_identity_changes_invalidate(path, value):
    adapter = SemanticStateAdapter(stream_epoch='e')
    a = bind(adapter, 1)
    b = bind(adapter, 2, mutations=[(path, value)])
    p = proof(adapter, a, b)
    assert not p.can_refresh and p.verdict == 'INVALIDATED'
    assert p.changed_paths and b.semantic_revision == a.semantic_revision + 1


@pytest.mark.parametrize('kw', [dict(planner_version='p2'), dict(world_revision=8),
    dict(runtime_capability_digest='cap2'), dict(actor='P1',legal_actions=[{'type':'pass','actor':'P1'}]),
    dict(legal_actions=[{'type':'pass','actor':'P3','changed_content':1}]),
    dict(legal_actions=[{'type':'pass','actor':'P3'},{'type':'other','actor':'P3'}])])
def test_context_and_full_legal_root_contents_invalidate(kw):
    adapter = SemanticStateAdapter(stream_epoch='e')
    a, b = bind(adapter, 1), bind(adapter, 2, **kw)
    assert proof(adapter, a, b).verdict == 'INVALIDATED'


@pytest.mark.parametrize('status', ['UNKNOWN','CANDIDATE','STALE'])
def test_unknown_and_old_facts_cannot_be_kept_fresh(status):
    adapter = SemanticStateAdapter(stream_epoch='e')
    a = bind(adapter, 1)
    b = bind(adapter, 2, mutations=[(('players','P1','hp','status'),status)])
    assert b.readiness == 'BLOCKED' and proof(adapter, a, b).verdict == 'BLOCKED'


def test_new_highlight_frame_without_reobserved_dependencies_still_blocks():
    adapter = SemanticStateAdapter(stream_epoch='e')
    a = bind(adapter, 1)
    b = bind(adapter, 2, mutations=[(('players','P1','hp','source'),to_dict(a.state.players['P1']['hp']['source']))],
             ui_evidence={'selected':['track1']})
    assert b.semantic_digest == a.semantic_digest
    assert 'FACT_NOT_REOBSERVED_THIS_FRAME:players.P1.hp' in b.blockers
    assert not proof(adapter, a, b).can_refresh


@pytest.mark.parametrize('changes', [dict(dropped_before=1), dict(layout_version='changed'), dict(window_id='other'),
    dict(session_id='other'), dict(source='LIVE'), dict(capture_monotonic_ns=None,pts_ns=200_000_000)])
def test_stream_window_layout_gap_or_clock_change_requires_new_epoch(changes):
    adapter = SemanticStateAdapter(stream_epoch='e')
    a = bind(adapter, 1)
    with pytest.raises(SemanticStateError):
        bind(adapter, 2, f=frame(2, **changes))
    assert adapter.latest is a


@pytest.mark.parametrize('revision',[0,1,3])
def test_duplicate_regressed_or_skipped_revisions_reject(revision):
    adapter = SemanticStateAdapter(stream_epoch='e')
    a = bind(adapter, 1)
    with pytest.raises(SemanticStateError):
        bind(adapter, 2, raw=replace(state(2),revision=revision))
    assert adapter.latest is a
    with pytest.raises(SemanticStateError):
        bind(adapter, 1)


def test_new_event_changes_frontier_even_when_all_scalar_values_return_same():
    adapter = SemanticStateAdapter(stream_epoch='e')
    a = bind(adapter, 1)
    b = bind(adapter, 2, events=[event(2)])
    assert b.causal_epoch == 1 and b.event_frontier_digest != a.event_frontier_digest
    assert proof(adapter, a, b).verdict == 'INVALIDATED'
    c = bind(adapter, 3)
    assert c.causal_epoch == b.causal_epoch and c.event_frontier_digest == b.event_frontier_digest
    assert proof(adapter, b, c).can_refresh


def test_unaccounted_unresolved_and_manual_game_events_do_not_refresh():
    adapter = SemanticStateAdapter(stream_epoch='e')
    a = bind(adapter, 1)
    with pytest.raises(SemanticStateError,match='UNACCOUNTED'):
        bind(adapter, 2, raw=replace(state(2),source_event_ids=('missing',)))
    b = bind(adapter, 2, events=[event(2,status='CANDIDATE')])
    assert not proof(adapter,a,b).can_refresh
    c = bind(adapter,3,events=[event(3,fields={'annotation_source':'MANUAL_VISUAL_REVIEW'})])
    assert any('MANUAL_EVENT' in s for s in c.blockers)


@pytest.mark.parametrize('kw',[dict(world_revision=None),dict(event_frontier_complete=False),dict(legal_actions=[])])
def test_missing_world_frontier_or_roots_is_blocked(kw):
    adapter = SemanticStateAdapter(stream_epoch='e')
    a,b=bind(adapter,1),bind(adapter,2,**kw)
    assert proof(adapter,a,b).verdict == 'BLOCKED'


def test_video_reference_and_manual_fields_cannot_be_execution_evidence():
    adapter = SemanticStateAdapter(stream_epoch='e')
    f = frame(1,source='VIDEO',capture_monotonic_ns=None,pts_ns=100_000_000)
    label_binding = bind(adapter,1,f=f)
    assert 'NOT_MONOTONIC_EXECUTION_EVIDENCE' in label_binding.blockers
    adapter = SemanticStateAdapter(stream_epoch='other')
    a=bind(adapter,1)
    b=bind(adapter,2,mutations=[(('players','P1','hp','source','annotation_source'),'MANUAL_VISUAL_REVIEW')])
    assert not proof(adapter,a,b).can_refresh


def test_stale_tracks_capacity_contradictions_and_new_missing_skill_fields_block():
    for change in [(('card_constraints',0,'status'),'STALE'),
                   (('card_constraints',0,'last_frame_id'),'f1')]:
        adapter=SemanticStateAdapter(stream_epoch='e');a=bind(adapter,1)
        b=bind(adapter,2,mutations=[change])
        assert not proof(adapter,a,b).can_refresh
    adapter=SemanticStateAdapter(stream_epoch='e');a=bind(adapter,1)
    raw=to_dict(state(2));raw['card_constraints'].append({'kind':'FACE_CAPACITY','status':'CONTRADICTION'})
    b=bind(adapter,2,raw=ObservedState(**raw))
    assert b.readiness == 'BLOCKED'
    raw=to_dict(state(3));del raw['players']['P1']['usage_counter']
    c=bind(adapter,3,raw=ObservedState(**raw))
    assert 'MISSING_DEPENDENCY:players.P1.usage_counter' in c.blockers


def test_legal_root_order_is_immaterial_but_full_contents_are_not():
    roots=[{'type':'a','actor':'P3'},{'type':'b','actor':'P3'}]
    adapter=SemanticStateAdapter(stream_epoch='e')
    a=bind(adapter,1,legal_actions=roots);b=bind(adapter,2,legal_actions=list(reversed(roots)))
    assert proof(adapter,a,b).can_refresh


def test_proof_expires_even_without_new_frame_and_deadline_cannot_extend():
    adapter=SemanticStateAdapter(stream_epoch='e')
    a,b=bind(adapter,1),bind(adapter,2)
    p=proof(adapter,a,b)
    assert not verify(adapter,p,a,b,now_ns=1_000_000_000)
    assert proof(adapter,a,b,now_ns=1_000_000_000).verdict == 'BLOCKED'
    assert not proof(adapter,a,b,deadline_ns=2_000_000_000).can_refresh
    with pytest.raises(SemanticStateError):
        proof(adapter,a,b,deadline_ns=10_000_000_001)
    with pytest.raises(SemanticStateError):
        proof(adapter,a,b,scheduler_generation=True)
    p2=proof(adapter,a,b)
    assert not verify(adapter,p2,a,b,now_ns=b.frame.time_ns-1)


def test_frame_freshness_expiry_blocks_even_with_semantic_digest_unchanged():
    adapter=SemanticStateAdapter(stream_epoch='e',max_frame_age_ns=100)
    a,b=bind(adapter,1),bind(adapter,2)
    p=proof(adapter,a,b)
    assert verify(adapter,p,a,b,now_ns=b.frame.time_ns+100)
    assert not verify(adapter,p,a,b,now_ns=b.frame.time_ns+101)
    assert not proof(adapter,a,b,now_ns=b.frame.time_ns+101).can_refresh


def test_proof_replay_forgery_generation_and_latest_binding_races_fail_closed():
    adapter=SemanticStateAdapter(stream_epoch='e');a,b=bind(adapter,1),bind(adapter,2)
    p=proof(adapter,a,b)
    for kw in [dict(scheduler_generation=3),dict(logical_plan_id='other'),dict(deadline_ns=999_999_999)]:
        assert not verify(adapter,p,a,b,**kw)
    assert not verify(adapter,replace(p,verdict='SAME_GAME_FACTS'),a,b)
    assert not verify(adapter,p,a,replace(b,readiness='READY'))
    bind(adapter,3,mutations=[(('players','P1','hp','value'),3)])
    assert not verify(adapter,p,a,b)
    assert not proof(adapter,a,b).can_refresh


def test_restart_instance_cannot_validate_old_binding_or_proof():
    adapter=SemanticStateAdapter(stream_epoch='e');a,b=bind(adapter,1),bind(adapter,2)
    p=proof(adapter,a,b)
    other=SemanticStateAdapter(stream_epoch='restart')
    assert not verify(other,p,a,b)


def test_unknown_ui_metadata_and_duplicate_action_never_commit_bind():
    adapter=SemanticStateAdapter(stream_epoch='e');a=bind(adapter,1)
    for changes in [dict(ui_evidence={'hp':2}),dict(legal_actions=[{'type':'a'},{'type':'a'}])]:
        with pytest.raises(SemanticStateError):
            bind(adapter,2,**changes)
        assert adapter.latest is a


def test_unrecognized_source_metadata_cannot_hide_semantic_changes():
    adapter=SemanticStateAdapter(stream_epoch='e');a=bind(adapter,1)
    b=bind(adapter,2,mutations=[(('players','P1','hp','source','hidden_rule_payload'),{'paid':True})])
    assert b.readiness == 'BLOCKED' and not proof(adapter,a,b).can_refresh


def test_competing_same_revision_writers_have_only_one_accepted_binding():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    adapter=SemanticStateAdapter(stream_epoch='e');bind(adapter,1)
    barrier=Barrier(2)
    def attempt(value):
        barrier.wait(timeout=2)
        try:
            return bind(adapter,2,mutations=[(('players','P1','hp','value'),value)])
        except SemanticStateError:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(attempt,[3,2]))
    assert sum(r is not None for r in results) == 1
    assert adapter.latest is next(r for r in results if r is not None)


def test_binding_clock_rollback_and_nonbinding_proof_arguments_rejected():
    adapter=SemanticStateAdapter(stream_epoch='e')
    a=bind(adapter,1,now_ns=300_000_000)
    with pytest.raises(SemanticStateError,match='CLOCK_REVERSED'):
        bind(adapter,2,now_ns=200_000_000)
    assert adapter.latest is a
    b=bind(adapter,2,now_ns=300_000_000)
    p=proof(adapter,a,b,now_ns=300_000_000)
    with pytest.raises(SemanticStateError,match='BINDING_OBJECTS_REQUIRED'):
        proof(adapter,None,b)
    assert not verify(adapter,p,None,b)
