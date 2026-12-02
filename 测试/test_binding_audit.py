"""世界绑定/阶段完整性审计测试。"""
from sgs_core.state.binding_audit import BindingAudit, PHASE_ORDER


def _feed_full_turn(audit, turn, *, skip=None, bound=True):
    for phase in PHASE_ORDER:
        if phase == skip:
            continue
        audit.observe(turn=turn, phase=phase, world_bound=bound,
                      target_hints=1 if phase == 'PLAY' else 0)


def test_bound_ratio_and_complete_turn():
    audit = BindingAudit()
    _feed_full_turn(audit, 1)
    snapshot = audit.snapshot()
    assert snapshot['frames'] == 6
    assert snapshot['bound_ratio'] == 1.0
    assert snapshot['turns']['1']['complete'] is True
    assert snapshot['skipped_phases'] == []


def test_skipped_phase_is_detected():
    audit = BindingAudit()
    audit.observe(turn=1, phase='PREPARE', world_bound=True)
    audit.observe(turn=1, phase='PLAY', world_bound=True)
    snapshot = audit.snapshot()
    assert snapshot['skipped_phases'], 'PREPARE→PLAY 必须记录跳过的 JUDGE/DRAW'
    skipped = snapshot['skipped_phases'][0]
    assert skipped['from'] == 'PREPARE'
    assert skipped['to'] == 'PLAY'
    assert 'JUDGE' in skipped['missing'] and 'DRAW' in skipped['missing']


def test_unknown_phase_keeps_last_turn_without_false_skip():
    audit = BindingAudit()
    audit.observe(turn=2, phase='DRAW', world_bound=True)
    audit.observe(turn=None, phase=None, world_bound=False)
    audit.observe(turn=None, phase='DRAW', world_bound=True)
    assert audit.snapshot()['skipped_phases'] == []


def test_turn_rollover_marks_missing_phases():
    audit = BindingAudit()
    _feed_full_turn(audit, 1)
    _feed_full_turn(audit, 2, skip='JUDGE')
    audit.observe(turn=3, phase='PREPARE', world_bound=True)
    snapshot = audit.snapshot()
    assert snapshot['turns']['2']['complete'] is False
    assert snapshot['turns']['2']['missing'] == ['JUDGE']


def test_target_hints_and_reconcile_counters():
    audit = BindingAudit()
    audit.observe(turn=1, phase='PLAY', world_bound=True, target_hints=2,
                  reconcile_pending=1)
    audit.observe(turn=1, phase='DISCARD', world_bound=False)
    snapshot = audit.snapshot()
    assert snapshot['target_hints'] == 2
    assert snapshot['reconcile_pending'] == 1
    assert snapshot['bound_ratio'] == 0.5


def test_shadow_seen_flag():
    audit = BindingAudit()
    audit.observe(turn=1, phase='PLAY', world_bound=True, shadow=True)
    assert audit.snapshot()['shadow_seen'] is True

def test_actor_transition_splits_turns_and_detects_skips():
    audit = BindingAudit()
    for phase in PHASE_ORDER:
        audit.observe(phase=phase, actor=1, world_bound=True)
    for phase in ('PREPARE', 'JUDGE', 'PLAY'):
        audit.observe(phase=phase, actor=2, world_bound=True)
    snapshot = audit.snapshot()
    assert snapshot['turns_total'] == 2
    assert snapshot['turns']['1']['complete'] is True
    assert snapshot['turns']['2']['complete'] is False
    skipped = snapshot['skipped_phases']
    assert skipped and skipped[0]['from'] == 'JUDGE'
    assert 'DRAW' in skipped[0]['missing']

def test_engine_derived_fast_phases_complete_a_turn():
    audit = BindingAudit()
    audit.observe(actor=1, phase='PLAY',
                  engine_phases=('PREPARE', 'JUDGE', 'DRAW'))
    for phase in ('PLAY', 'DISCARD', 'FINISH'):
        audit.observe(actor=1, phase=phase,
                      engine_phases=('PREPARE', 'JUDGE', 'DRAW'))
    snapshot = audit.snapshot()
    row = snapshot['turns']['1']
    assert row['complete'] is True
    assert row['missing'] == []
    assert row['engine_phases'] == ['PREPARE', 'JUDGE', 'DRAW']

def test_engine_previous_phases_complete_last_turn_on_actor_change():
    audit = BindingAudit()
    audit.observe(actor=1, phase='PLAY',
                  engine_phases=('PREPARE', 'JUDGE', 'DRAW'))
    audit.observe(actor=2, phase='PREPARE',
                  engine_previous=('DISCARD', 'FINISH'))
    snapshot = audit.snapshot()
    assert snapshot['turns']['1']['complete'] is True
    assert snapshot['turns']['1']['missing'] == []
