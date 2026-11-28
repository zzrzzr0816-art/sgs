"""世界模型约束矫正层：a–f 每条规则的反例/正例 + 真实对局数据回放。

所有数据均为离线只读：规则测试用合成快照，回放测试只读 ``对局记录/`` 下的
observations.jsonl（文件不存在时 skip）。
"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from 屏幕桥接.card_flow import CardFlowLedger
from 屏幕桥接.pipeline_contracts import Frame, Observation
from 屏幕桥接.stable_state import StableState
from 屏幕桥接.world_constraints import (CONFLICT, DEGRADE, PASS, card_pool,
                                         check_hand_counts, check_hp,
                                         check_identity, check_pool,
                                         check_turn_phase, check_zones, compact,
                                         evaluate, roster_templates)

ROOT = Path(__file__).resolve().parents[1]
RECORDS = ROOT / '对局记录'
GENERALS = {'P1': '标/名/吕布', 'P2': '标/虎/赵云',
            'P3': '界限/火界/界卧龙诸葛', 'P4': '标/虎/张飞'}


# --------------------------------------------------------------------------- #
# synthetic stable snapshots (duck-typed like pipeline_contracts.StableSnapshot)
# --------------------------------------------------------------------------- #
class _Evidence:
    def __init__(self, frames):
        self.frame_ids = tuple(str(frame) for frame in frames or ())


class _Fact:
    def __init__(self, status, value=None, frames=()):
        self.status = status
        self.value = value
        self.candidates = ()
        self.evidence = _Evidence(frames) if frames else None
        self.reason = None
        self.method = 'SYNTHETIC'


class _Slot:
    def __init__(self, fields):
        self.fields = fields


class _Snapshot:
    def __init__(self, players, context=None, gaps=(), blocking=(),
                 constraints=(), frame_id='f-synth', revision=1,
                 session_id='s-con', ruleset_version='r'):
        self.session_id = session_id
        self.frame_id = frame_id
        self.revision = revision
        self.ruleset_version = ruleset_version
        self.slots = {seat: _Slot(fields) for seat, fields in players.items()}
        self.context = dict(context or {})
        self.critical_gaps = tuple(gaps)
        self.blocking_fields = tuple(blocking)
        self.card_constraints = tuple(constraints)


ALL_FIELDS = ('general', 'faction', 'hp', 'max_hp', 'armor', 'alive',
              'seat_id', 'hand_count', 'hand', 'equipment', 'judge_zone',
              'marks')


def snapshot(players, context=None, **extra):
    """Build a snapshot; missing fields default to UNKNOWN.

    ``players`` maps seat -> {field: (status, value)} or {field: value}
    (a bare value is treated as CONFIRMED).
    """
    rows = {}
    for seat, fields in players.items():
        facts = {}
        for name in ALL_FIELDS:
            row = fields.get(name)
            if row is None:
                facts[name] = _Fact('UNKNOWN')
                continue
            if isinstance(row, tuple):
                status, value = row[0], row[1]
            else:
                status, value = 'CONFIRMED', row
            frames = [f"{extra.get('frame_id', 'f-synth')}:{seat}.{name}"]
            facts[name] = _Fact(status, value, frames)
        rows[seat] = facts
    return _Snapshot(rows, context=context, **extra)


def ctx(name, value, status='CONFIRMED', frame='f-synth'):
    return {'status': status, 'value': value,
            'evidence': {'frame_ids': [f'{frame}:{name}']}}


def fake_flow(entries):
    """Minimal CardFlowLedger-like object for pure rule tests."""
    return SimpleNamespace(entries=entries)


def flow_entry(uid, name, suit, rank, zone='HAND', state='CONFIRMED',
               owner='SELF', seen=1):
    return {'uid': uid, 'name': name, 'suit': suit, 'rank': rank,
            'zone': zone, 'state': state, 'owner': owner, 'seen_frame': seen}


def verdicts(report, rule_id=None, status=None):
    rows = report['verdicts'] if isinstance(report, dict) else report
    return [row for row in rows
            if (rule_id is None or row['rule_id'] == rule_id)
            and (status is None or row['status'] == status)]


def base_players():
    return {'P1': {'hp': 4, 'max_hp': 4, 'hand_count': 4},
            'P2': {'hp': 4, 'max_hp': 4, 'hand_count': 4},
            'P3': {'hp': 4, 'max_hp': 4, 'hand_count': 2},
            'P4': {'hp': 4, 'max_hp': 4, 'hand_count': 4}}


# --------------------------------------------------------------------------- #
# a. card pool conservation — 3 counter-examples
# --------------------------------------------------------------------------- #
def test_pool_face_over_capacity_conflicts():
    capacities, uids, total = card_pool()
    assert total == 160 and len(capacities) == 143
    some_uids = sorted(uids)[:3]
    entries = {uid: flow_entry(uid, '桃', 'heart', 6, zone='HAND')
               for uid in some_uids}
    result = check_pool(snapshot({}), flow=fake_flow(entries))
    conflicts = [row for row in result if row['status'] == CONFLICT]
    assert conflicts and conflicts[0]['rule_id'] == 'A_POOL_CONSERVATION'
    assert '容量' in conflicts[0]['detail']
    assert conflicts[0]['evidence']


def test_pool_face_outside_catalog_conflicts():
    _caps, uids, _total = card_pool()
    uid = sorted(uids)[0]
    entries = {uid: flow_entry(uid, '不存在的牌', 'spade', 1)}
    result = check_pool(snapshot({}), flow=fake_flow(entries))
    assert any(row['status'] == CONFLICT and '不在 160' in row['detail']
               for row in result)


def test_pool_stable_contradiction_row_conflicts():
    snap = snapshot({'P1': {}}, constraints=(
        {'kind': 'FACE_POOL', 'face': {'name': '决斗', 'rank': 1,
                                       'suit': 'diamond'},
         'visible_count': 3, 'capacity': 1, 'status': 'CONTRADICTION'},))
    result = check_pool(snap)
    assert any(row['status'] == CONFLICT for row in result)


def test_pool_world_uid_not_located_conflicts():
    _caps, uids, total = card_pool()
    uid_list = sorted(uids)
    world = SimpleNamespace(cards={uid: object() for uid in uid_list},
                            zones={('DRAW_PILE', None, None): uid_list[:-1],
                                   ('HAND', 'P1', None): []})
    result = check_pool(snapshot({}), world=world)
    assert any(row['status'] == CONFLICT and '未定位' in row['detail']
               for row in result)


def test_pool_real_ledger_passes():
    ledger = CardFlowLedger()
    ledger.observe({'number': 1, 'hand': [
        {'name': '闪', 'suit': 'diamond', 'rank': 11, 'status': 'RECOGNIZED',
         'left': 10, 'top': 620}], 'hand_complete': True,
        'own_hand_count_badge': 1, 'equipped_previews': [], 'board': {}})
    result = check_pool(snapshot({}), flow=ledger)
    assert not [row for row in result if row['status'] == CONFLICT]


# --------------------------------------------------------------------------- #
# b. hp / damage consistency — 3 counter-examples
# --------------------------------------------------------------------------- #
def test_hp_big_unexplained_delta_degrades():
    previous = snapshot(base_players(), frame_id='f1')
    players = base_players()
    players['P1'] = {'hp': 1, 'max_hp': 4, 'hand_count': 4}
    current = snapshot(players, frame_id='f2')
    result = check_hp(current, events=(), previous=previous)
    rows = [row for row in result if row['status'] == DEGRADE]
    assert rows and rows[0]['field'] == 'hp' and rows[0]['seat'] == 'P1'
    assert rows[0]['degraded_to'] == 'CANDIDATE'
    assert rows[0]['hypothesis']['kind'] == 'UNEXPLAINED_HP_DELTA'


def test_hp_over_max_conflicts():
    players = base_players()
    players['P2'] = {'hp': 6, 'max_hp': 4, 'hand_count': 4}
    result = check_hp(snapshot(players))
    assert any(row['status'] == CONFLICT and '越过' in row['detail']
               for row in result)


def test_hp_conflict_fact_blocks_field():
    players = {'P1': {'hp': ('CONFLICT', 2)}}
    result = check_hp(snapshot(players))
    assert any(row['status'] == CONFLICT and row['seat'] == 'P1'
               for row in result)


def test_hp_delta_must_match_rule_event():
    previous = snapshot(base_players(), frame_id='f1')
    players = base_players()
    players['P1'] = {'hp': 3, 'max_hp': 4, 'hand_count': 4}
    current = snapshot(players, frame_id='f2')
    events = (SimpleNamespace(event_type='HP_CHANGE', actor='P1',
                              fields={'hp_delta': 2}),)
    result = check_hp(current, events=events, previous=previous)
    assert any(row['status'] == CONFLICT and '不一致' in row['detail']
               for row in result)


def test_hp_single_step_delta_passes_with_unknown_cause():
    previous = snapshot(base_players(), frame_id='f1')
    players = base_players()
    players['P1'] = {'hp': 3, 'max_hp': 4, 'hand_count': 4}
    current = snapshot(players, frame_id='f2')
    result = check_hp(current, previous=previous)
    assert any(row['status'] == PASS and row['hypothesis']
               and row['hypothesis']['kind'] == 'HP_CAUSE_UNKNOWN'
               for row in result)


# --------------------------------------------------------------------------- #
# c. equipment / judge zone uniqueness — 3 counter-examples
# --------------------------------------------------------------------------- #
def test_two_weapons_in_one_slot_conflict():
    players = {'P1': {'equipment': [
        {'name': '古锭刀', 'slot': 'weapon'},
        {'name': '青釭剑', 'slot': 'weapon'}]}}
    result = check_zones(snapshot(players))
    assert any(row['status'] == CONFLICT and '槽位' in row['detail']
               for row in result)


def test_non_equipment_card_in_equipment_conflicts():
    players = {'P1': {'equipment': [{'name': '杀', 'slot': 'weapon'}]}}
    result = check_zones(snapshot(players))
    assert any(row['status'] == CONFLICT and '不是可装备牌型' in row['detail']
               for row in result)


def test_duplicate_delayed_trick_in_judge_zone_conflicts():
    players = {'P1': {'judge_zone': [{'name': '乐不思蜀'},
                                     {'name': '乐不思蜀'}]}}
    result = check_zones(snapshot(players))
    assert any(row['status'] == CONFLICT and '同名牌' in row['detail']
               for row in result)


def test_non_delayed_card_in_judge_zone_conflicts():
    players = {'P1': {'judge_zone': [{'name': '杀'}]}}
    result = check_zones(snapshot(players))
    assert any(row['status'] == CONFLICT and '不是延时锦囊' in row['detail']
               for row in result)


def test_unknown_judge_badge_degrades_not_guessed():
    players = {'P1': {'judge_zone': [{'name': None, 'unknown': True}]}}
    result = check_zones(snapshot(players))
    rows = [row for row in result if row['status'] == DEGRADE]
    assert rows and rows[0]['field'] == 'judge_zone'
    assert rows[0]['hypothesis']['kind'] == 'UNKNOWN_JUDGE_ITEM'


# --------------------------------------------------------------------------- #
# d. hand count conservation — 3 counter-examples
# --------------------------------------------------------------------------- #
def test_own_hand_more_cards_than_badge_conflicts():
    players = {'P3': {'hand_count': 1, 'hand': [
        {'name': '杀', 'suit': 'spade', 'rank': 7},
        {'name': '闪', 'suit': 'heart', 'rank': 2}]}}
    result = check_hand_counts(snapshot(players), own_seat='P3')
    assert any(row['status'] == CONFLICT and row['field'] == 'hand_count'
               for row in result)


def test_opponent_big_gain_outside_draw_degrades():
    previous = snapshot(base_players(), frame_id='f1')
    players = base_players()
    players['P2'] = {'hp': 4, 'max_hp': 4, 'hand_count': 9}
    current = snapshot(players, context={'turn': ctx('turn', 'P3'),
                                         'phase': ctx('phase', 'PLAY')},
                       frame_id='f2')
    result = check_hand_counts(current, previous=previous, own_seat='P3')
    assert any(row['status'] == DEGRADE and row['seat'] == 'P2'
               for row in result)


def test_opponent_draw_phase_gain_is_explained():
    previous = snapshot(base_players(), frame_id='f1')
    players = base_players()
    players['P2'] = {'hp': 4, 'max_hp': 4, 'hand_count': 6}
    current = snapshot(players, context={'turn': ctx('turn', 'P2'),
                                         'phase': ctx('phase', 'DRAW')},
                       frame_id='f2')
    result = check_hand_counts(current, previous=previous, own_seat='P3')
    assert any(row['status'] == PASS and row['seat'] == 'P2' and '摸牌' in
               row['detail'] for row in result)
    assert not [row for row in result if row['status'] == DEGRADE]


def test_opponent_big_loss_without_discard_phase_degrades():
    previous = snapshot(base_players(), frame_id='f1')
    players = base_players()
    players['P4'] = {'hp': 4, 'max_hp': 4, 'hand_count': 0}
    current = snapshot(players, context={'turn': ctx('turn', 'P3'),
                                         'phase': ctx('phase', 'PLAY')},
                       frame_id='f2')
    result = check_hand_counts(current, previous=previous, own_seat='P3')
    assert any(row['status'] == DEGRADE and row['seat'] == 'P4'
               for row in result)


def test_own_unknown_slots_are_hypothesis_not_known_cards():
    players = {'P3': {'hand_count': 3, 'hand': [
        {'name': '杀', 'suit': 'spade', 'rank': 7}]}}
    result = check_hand_counts(snapshot(players), own_seat='P3')
    rows = [row for row in result if row['hypothesis']
            and row['hypothesis']['kind'] == 'UNKNOWN_CARD_SLOTS']
    assert rows and rows[0]['hypothesis']['count'] == 2


# --------------------------------------------------------------------------- #
# e. turn / phase / actor transitions — 3 counter-examples
# --------------------------------------------------------------------------- #
def turn_snapshot(actor, phase, previous=None):
    return snapshot({'P1': {'hp': 4}, 'P2': {'hp': 4}, 'P3': {'hp': 4},
                     'P4': {'hp': 4}},
                    context={'turn': ctx('turn', actor, frame='f2'),
                             'phase': ctx('phase', phase, frame='f2')},
                    frame_id='f2')


def test_illegal_actor_transition_conflicts():
    previous = turn_snapshot('P1', 'PLAY')
    previous.context['turn'] = ctx('turn', 'P1', frame='f1')
    previous.context['phase'] = ctx('phase', 'PLAY', frame='f1')
    current = turn_snapshot('P3', 'PLAY')
    result = check_turn_phase(current, previous=previous)
    assert any(row['status'] == CONFLICT and '相邻' in row['detail']
               for row in result)


def test_phase_regression_in_same_turn_conflicts():
    previous = turn_snapshot('P2', 'PLAY')
    previous.context['turn'] = ctx('turn', 'P2', frame='f1')
    previous.context['phase'] = ctx('phase', 'PLAY', frame='f1')
    current = turn_snapshot('P2', 'DRAW')
    result = check_turn_phase(current, previous=previous)
    assert any(row['status'] == CONFLICT and '回退' in row['detail']
               for row in result)


def test_phase_skip_without_skill_declaration_degrades():
    previous = turn_snapshot('P2', 'PREPARE')
    previous.context['turn'] = ctx('turn', 'P2', frame='f1')
    previous.context['phase'] = ctx('phase', 'PREPARE', frame='f1')
    current = turn_snapshot('P2', 'FINISH')
    result = check_turn_phase(current, previous=previous)
    assert any(row['status'] == DEGRADE and '阶段跳跃' in row['detail']
               for row in result)


def test_invalid_phase_and_window_conflict():
    current = snapshot({'P1': {}}, context={'phase': ctx('phase', 'FOO'),
                                            'window': ctx('window', 'BAR')})
    result = check_turn_phase(current)
    kinds = {row['field'] for row in result if row['status'] == CONFLICT}
    assert {'phase', 'window'} <= kinds


def test_legal_adjacent_turn_passes():
    previous = turn_snapshot('P1', 'PLAY')
    previous.context['turn'] = ctx('turn', 'P1', frame='f1')
    previous.context['phase'] = ctx('phase', 'PLAY', frame='f1')
    current = turn_snapshot('P4', 'PREPARE')
    result = check_turn_phase(current, previous=previous)
    assert not [row for row in result if row['status'] == CONFLICT]


# --------------------------------------------------------------------------- #
# f. identity exact match + skill explanation — 3 counter-examples
# --------------------------------------------------------------------------- #
def test_unknown_template_conflicts():
    players = {'P1': {'general': '不存在的武将'}}
    result, generals, _allow = check_identity(snapshot(players))
    assert any(row['status'] == CONFLICT and '没有模板' in row['detail']
               for row in result)


def test_identity_change_conflicts_and_blocks_write():
    previous = snapshot({'P1': {'general': '神话/火/庞德'}}, frame_id='f1')
    current = snapshot({'P1': {'general': '标/谋/陆逊'}}, frame_id='f2')
    result, _generals, _allow = check_identity(current, previous=previous)
    assert any(row['status'] == CONFLICT and '身份变化' in row['detail']
               for row in result)
    report = evaluate(current, previous=previous)
    assert 'P1.general' in report['blocked_fields']


def test_world_identity_mismatch_conflicts():
    current = snapshot({'P3': {'general': '界限/火界/界卧龙诸葛'}})
    world = SimpleNamespace(players={
        'P3': SimpleNamespace(character=SimpleNamespace(
            template_id='神话/火/卧龙诸葛'))})
    result, _generals, _allow = check_identity(
        current, world=world, seat_map={'P3': 'P3'})
    assert any(row['status'] == CONFLICT and '不一致' in row['detail']
               for row in result)


def test_same_name_templates_are_exposed_as_hypothesis_only():
    ambiguous = [template for template, root in roster_templates().items()
                 if root == '卧龙诸葛']
    assert len(ambiguous) >= 2
    current = snapshot({'P3': {'general': '神话/火/卧龙诸葛'}})
    result, _generals, _allow = check_identity(current)
    assert any(row['status'] == PASS and row['hypothesis']
               and row['hypothesis']['kind'] == 'IDENTITY_NAME_AMBIGUOUS'
               for row in result)


def test_skill_binding_explains_extra_draw_by_hypothesis():
    current = snapshot({'P1': {'general': '标/谋/周瑜'},
                        'P2': {'hp': 4, 'max_hp': 4, 'hand_count': 4},
                        'P3': {'hp': 4, 'max_hp': 4, 'hand_count': 2},
                        'P4': {'hp': 4, 'max_hp': 4, 'hand_count': 4}})
    report = evaluate(current)
    allowances = report['identity']['allowances']
    assert allowances.get('P1', {}).get('draw_bonus') == 1


def test_card_needs_exposes_skill_material_requirements_as_hypothesis():
    current = snapshot({'P1': {'general': '标/虎/关羽'}})
    report = evaluate(current)
    needs = report['identity']['allowances'].get('P1', {}).get('needs') or {}
    roles = {role for rows in needs.values() for role in rows}
    assert 'CONVERSION_MATERIAL' in roles
    # Decision support only: the screen layer must never demand a material card.
    assert not any(str(row['degraded_to']).startswith('MISSING_MATERIAL')
                   for row in report['verdicts'])


def test_missing_identity_degrades_without_guessing():
    report = evaluate(snapshot({'P1': {'hp': 4}, 'P2': {'hp': 4}}))
    assert any(row['status'] == DEGRADE and row['rule_id'] == 'F_IDENTITY_SKILL'
               for row in report['verdicts'])


# --------------------------------------------------------------------------- #
# entry point / report contract
# --------------------------------------------------------------------------- #
def test_evaluate_report_is_json_serialisable_and_never_writes_world():
    report = evaluate(snapshot(base_players()))
    json.dumps(report, ensure_ascii=False)
    assert report['schema_version'] == 'screen-world-constraints/1.0'
    assert report['status'] in (PASS, DEGRADE, CONFLICT)
    assert all(row['world_write'] is False for row in report['verdicts'])
    assert 'blocked_fields' in report and 'hypotheses' in report
    assert compact(report)['status'] == report['status']


def test_evaluate_survives_malformed_input():
    class Broken:
        snap = SimpleNamespace(slots={'P1': None, 'P2': None, 'P3': None,
                                      'P4': None}, context=None)
    report = evaluate(Broken.snap, flow=SimpleNamespace(entries=1))
    assert report['status'] in (PASS, DEGRADE, CONFLICT)


# --------------------------------------------------------------------------- #
# real-data replay helpers
# --------------------------------------------------------------------------- #
class _ReplayFact:
    def __init__(self, row):
        self.status = row.get('status')
        self.value = row.get('value')
        frames = row.get('evidence') or []
        self.evidence = _Evidence(frames) if frames else None
        self.candidates = ()
        self.reason = row.get('reason')


class _ReplaySlot:
    def __init__(self, fields):
        self.fields = fields


class _ReplaySnapshot:
    def __init__(self, state, frame_number):
        self.session_id = state.get('session_id') or 'replay'
        self.frame_id = str(state.get('frame_id') or frame_number)
        self.revision = state.get('revision') or 0
        self.ruleset_version = state.get('ruleset_version') or 'r'
        self.slots = {seat: _ReplaySlot(
            {name: _ReplayFact(row) for name, row in (row.get('fields') or {}).items()})
            for seat, row in (state.get('players') or {}).items()}
        self.context = state.get('context') or {}
        self.critical_gaps = tuple(state.get('critical_gaps') or ())
        self.blocking_fields = tuple(state.get('blocking_fields') or ())
        self.card_constraints = tuple(state.get('card_constraints') or ())


def replay(run, *, limit=None, stop=None, wire_constraints=True,
           identity_overlay=None):
    """Replay a recorded run's stable snapshots through the world session.

    ``identity_overlay`` maps seat -> template id and simulates the recognition
    repair (task-1) by replacing the general fact and dropping the identity gap;
    it is explicitly labelled as a simulation, never used as real evidence.
    """
    path = RECORDS / run / 'observations.jsonl'
    if not path.exists():
        pytest.skip(f'missing recorded run: {path}')
    from 屏幕桥接.world_session import WorldSession

    session = WorldSession('replay', ruleset_version='r', own_seat='P3')
    previous = None
    reports = []
    for index, line in enumerate(open(path, encoding='utf-8')):
        if limit is not None and index >= limit:
            break
        frame = json.loads(line)
        state = frame.get('stable_state')
        if not state:
            continue
        snap = _ReplaySnapshot(state, frame.get('number'))
        if identity_overlay:
            for seat, template in identity_overlay.items():
                slot = snap.slots.get(seat)
                if slot is None:
                    continue
                slot.fields['general'] = _ReplayFact(
                    {'status': 'CONFIRMED', 'value': template,
                     'evidence': [f'replay:{frame.get("number")}:task1-sim']})
            snap.critical_gaps = tuple(
                gap for gap in snap.critical_gaps
                if not any(gap == f'{seat}.general' for seat in identity_overlay))
        constraints = None
        if wire_constraints:
            from 屏幕桥接.world_constraints import evaluate
            constraints = evaluate(
                snap, events=(), flow=None, world=session.world,
                seat_map=session.seat_map, previous=previous, own_seat='P3',
                turn_order=session.cycle)
        own_seat = frame.get('own_seat')
        session.update(snap, events=(), own_seat=own_seat if own_seat in (1, 2, 3, 4) else None,
                       constraints=constraints)
        report = session.report()
        reports.append({'number': frame.get('number'), 'status': report['status'],
                        'reason': report['reason'], 'report': report,
                        'constraints': constraints})
        previous = snap
        if stop and stop(report, constraints):
            break
    return reports


def replay_available(run):
    return (RECORDS / run / 'observations.jsonl').exists()


# --------------------------------------------------------------------------- #
# real-data replay acceptance
# --------------------------------------------------------------------------- #
def test_replay_181739_leaves_waiting_identity_explicitly():
    """181739: P2/P4 names were never recognized (0 candidate frames).

    The session must stop pretending to be "waiting", state the exact missing
    seats with evidence frames, and still never guess an identity.
    """
    reports = replay(
        '实机识屏_20261127_181739',
        stop=lambda report, _c: report['status'] == 'IDENTITY_UNRESOLVED')
    statuses = [row['status'] for row in reports]
    assert 'WAITING_IDENTITY' in statuses
    assert statuses[-1] == 'IDENTITY_UNRESOLVED', statuses[-5:]
    final = reports[-1]['report']
    assert set(final['missing_generals']) == {'P2', 'P4'}
    assert final['identity_unresolved'] is True
    assert final['identity_evidence'].get('P1')
    assert 'IDENTITY_UNRESOLVED' not in statuses[:-1][-1:]  # entered once, stays
    # The unresolved identity is an explicit blocker, never a guessed action.
    from 屏幕桥接.world_session import WorldSession
    probe = WorldSession('p', ruleset_version='r', own_seat='P3')
    probe.identity_unresolved = True
    probe.identity_evidence = {'P2': ['f1']}
    probe.generals = {'P1': '标/名/吕布'}
    decision = probe.decide(hand_complete=True)
    assert decision['status'] == 'IDENTITY_UNRESOLVED'
    assert decision['missing_generals'] == ['P2']


def test_replay_181739_ready_once_identity_is_repaired_simulation():
    """Simulate the task-1 recognition repair on the same recorded frames.

    The overlay is roster-valid stand-ins for the two never-recognized seats; it
    only proves that world construction/alignment resumes once identity lands.
    """
    overlay = {'P2': '标/虎/赵云', 'P4': '标/虎/张飞'}
    reports = replay('实机识屏_20261127_181739', limit=4200,
                     identity_overlay=overlay,
                     stop=lambda report, _c: report['status'] in
                     ('READY', 'PARTIAL', 'DESYNC'))
    assert reports, 'no in-match frames were replayed'
    final = reports[-1]
    assert final['status'] in ('READY', 'PARTIAL', 'DESYNC'), final['reason']
    assert final['status'] != 'WAITING_IDENTITY'
    assert final['report']['seat_map'], 'world must be constructed'


def test_replay_170536_reaches_ready():
    reports = replay('实机识屏_20261127_170536',
                     stop=lambda report, _c: report['status'] == 'READY')
    assert reports[-1]['status'] == 'READY', reports[-1]['reason']
    assert reports[-1]['report']['identity']
    assert reports[-1]['report']['seat_map']


def _pool_desync(report, constraints):
    if report['status'] != 'DESYNC':
        return False
    if '牌池' in (report.get('reason') or ''):
        return True
    return any(row['rule_id'] == 'A_POOL_CONSERVATION'
               for row in ((constraints or {}).get('conflicts') or ()))


def test_replay_171439_pool_conflict_is_desync_with_evidence():
    reports = replay('实机识屏_20261127_171439', stop=_pool_desync)
    final = reports[-1]
    assert final['status'] == 'DESYNC'
    pool_conflicts = [row for row in (final['constraints'] or {}).get(
        'conflicts', ()) if row['rule_id'] == 'A_POOL_CONSERVATION']
    assert pool_conflicts, '牌池矛盾必须以约束证据上报'
    assert pool_conflicts[0]['evidence'], '牌池矛盾必须带证据帧'
    assert pool_conflicts[0]['world_write'] is False


def test_replay_171948_identity_change_is_desync_with_frames():
    reports = replay('实机识屏_20261127_171948',
                     stop=lambda report, _c: report['status'] == 'DESYNC')
    final = reports[-1]
    assert final['status'] == 'DESYNC'
    identity = [row for row in (final['constraints'] or {}).get(
        'conflicts', ()) if row['rule_id'] == 'F_IDENTITY_SKILL']
    assert identity and identity[0]['evidence']
    mismatches = final['report']['mismatches']
    assert mismatches, 'DESYNC must carry world/screen mismatch evidence'
