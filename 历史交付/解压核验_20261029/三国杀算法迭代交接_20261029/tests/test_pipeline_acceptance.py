"""Real local scheduler to synthetic UI execution; no physical input."""
from dataclasses import replace
from tests.test_action_executor import Harness


def test_committed_scheduler_to_complete_dry_run():
    h = Harness()
    assert h.start().status == 'PREPARED'
    for _ in range(5):
        assert h.send().status == 'WAITING_CONFIRMATION'
        result = h.confirm()
    assert result.status == 'SIMULATED'
    assert all(step['receipt']['simulated'] for step in result.steps)


def test_superseded_or_cancelled_scheduler_task_stops_before_next_input():
    for mode in ['supersede', 'cancel', 'invalidate']:
        h = Harness(); h.start(); h.send(); h.confirm()
        if mode == 'supersede':
            h.scheduler.begin(h.context, h.deadline)
        elif mode == 'cancel':
            h.scheduler.cancel()
        else:
            h.scheduler.invalidate(replace(h.context, state=replace(h.context.state, revision=2)))
        assert h.send().reason == 'TASK_INVALIDATED'
        assert len(h.backend.receipts) == 1


def test_execution_uses_final_deadline_not_planning_reserve_cutoff():
    h = Harness(); h.start()
    h.clock.now = h.deadline.planning_deadline_ns + 1
    for _ in range(5):
        assert h.send().status == 'WAITING_CONFIRMATION'
        result = h.confirm()
    assert result.status == 'SIMULATED'


def test_same_action_id_label_with_changed_contents_invalidates():
    h = Harness(); h.start()
    current = replace(h.context, legal_actions=({'type': 'USE', 'actor': 'P1',
        'materials': ['replacement'], 'targets': ['P2']},))
    assert h.executor.advance(current, h.frame(), lease=h.lease).reason == 'DECISION_BINDINGS_CHANGED'
    assert not h.backend.receipts


def test_actual_gameworld_action_without_ui_adapter_is_rejected():
    from decision_engine.offline_play_cases import base, give
    world = base(); give(world, '杀')
    h = Harness()
    h.context = replace(h.context, legal_actions=tuple(world.legal_actions('P1')))
    h.token = h.scheduler.begin(h.context, h.deadline)
    h.decision = h.scheduler.evaluate(h.token, lambda a, t: int(a['type'] == 'USE_CARD'))
    assert h.scheduler.commit(h.token, h.decision, h.context)
    selected = next(a for a in h.context.legal_actions
                    if a['type'] == 'USE_CARD')
    assert selected['parameters']
    assert h.start(ui_mapping=None).reason == 'EXPLICIT_ACTION_UI_MAPPING_REQUIRED'
    assert not h.backend.receipts
