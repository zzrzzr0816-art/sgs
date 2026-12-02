import pytest

from 屏幕桥接.pipeline_contracts import Frame, Observation, to_dict
from 屏幕桥接.stable_events import StableEventAssembler
from 屏幕桥接.stable_state import StableState
from 屏幕桥接.world_session import WorldSession

GENERALS = {'P1': '一将/将1/凌统', 'P2': '一将/将1/吴国太',
            'P3': '一将/将1/张春华', 'P4': '一将/将1/徐庶'}
OWN_HAND = [{'name': '杀', 'suit': 'spade', 'rank': 7},
            {'name': '闪', 'suit': 'heart', 'rank': 2}]


def frame(n, **changes):
    return Frame(**(dict(session_id='s', frame_id=f'f{n}', source='TEST',
                         pts_ns=n * 1_000_000, layout_version='l',
                         image_ref=f'{n}.png', width=100, height=100) | changes))


def player(n, pid='P1', status='CONFIRMED', occluded=False, tag='', **fields):
    return Observation(session_id='s', frame_id=f'f{n}',
                       observation_id=f'p{n}{pid}{tag}', object_type='PLAYER',
                       region=pid, bbox=(0, 0, 10, 10), status=status,
                       method='SYNTHETIC', occluded=occluded,
                       visible_fields={'player_id': pid, 'fields': fields})


def context(n, **fields):
    return Observation(session_id='s', frame_id=f'f{n}',
                       observation_id=f'c{n}', object_type='CONTEXT',
                       region='TABLE', bbox=(0, 0, 10, 10), status='CONFIRMED',
                       method='SYNTHETIC', visible_fields=fields)


def stable(**changes):
    return StableState(**(dict(session_id='s', ruleset_version='r') | changes))


def full_board(n, turn='P3', phase='PLAY', window='PHASE_ACTIVE_WINDOW', **changes):
    teams = {'P1': 1, 'P2': 0, 'P3': 0, 'P4': 1}
    rows = [player(n, pid=pid, hp=4, max_hp=4, alive=True,
                   general_id=GENERALS[pid], team=teams[pid], seat_id=int(pid[1]),
                   hand_count=len(OWN_HAND) if pid == 'P3' else 4,
                   equipment=[], judge_zone=[], armor=0, marks={})
            for pid in GENERALS]
    rows.append(player(n, pid='P3', hand=OWN_HAND))
    rows.append(context(n, turn=turn, phase=phase, window=window))
    return rows


def match_snapshot(own_seat=3):
    """Feed every frame to both the stable layer and the world session."""
    state = stable()
    session = WorldSession('s', ruleset_version='r')
    # A context change needs two agreeing reads, so each actor is repeated.
    # The screen ring is clockwise SELF -> LEFT -> TOP -> RIGHT.
    order = ['P3', 'P3', 'P2', 'P2', 'P1', 'P1', 'P4', 'P4', 'P3', 'P3']
    snapshot = report = None
    for index, actor in enumerate(order, 1):
        snapshot = state.update(frame(index), full_board(index, turn=actor))
        report = session.update(snapshot, own_seat=own_seat)
    return state, session, snapshot, report


def test_confirmed_change_emits_standard_event_with_cross_frame_evidence():
    state = stable()
    assembler = StableEventAssembler('s')
    assert assembler.assemble(state.update(frame(1), [player(1, hp=4)])) == ()
    assert assembler.assemble(state.update(frame(2), [player(2, hp=4)])) == ()
    assert assembler.assemble(state.update(frame(3), [player(3, hp=3)])) == ()
    events = assembler.assemble(state.update(frame(4), [player(4, hp=3)]))
    assert len(events) == 1
    event = events[0]
    assert event.rule_event_id == 'HP_CHANGE' and event.actor == 'P1'
    assert event.fields['hp_before'] == 4 and event.fields['hp_after'] == 3
    assert event.fields['cause'] == 'UNKNOWN'
    assert {'f3', 'f4'} <= set(event.evidence.frame_ids)
    assert assembler.assemble(state.update(frame(5), [player(5, hp=3)])) == ()


def test_equipment_judgment_and_counter_use_standard_ids():
    state = stable()
    assembler = StableEventAssembler('s')
    assembler.assemble(state.update(frame(1), [player(1, equipment=[], judge_zone=[], marks={})]))
    assembler.assemble(state.update(frame(2), [player(2, equipment=[], judge_zone=[], marks={})]))
    gear = [{'name': '八卦阵', 'slot': '防具'}]
    judge = [{'name': '乐不思蜀', 'suit': 'club', 'rank': 6}]
    assembler.assemble(state.update(frame(3), [player(3, equipment=gear, judge_zone=judge, marks={'忍': 1})]))
    events = assembler.assemble(state.update(frame(4), [player(4, equipment=gear, judge_zone=judge, marks={'忍': 1})]))
    ids = {event.rule_event_id for event in events}
    assert ids == {'AFTER_EQUIP', 'DELAYED_TRICK_BEGIN', 'COUNTER_CHANGED'}


def test_equipment_replacement_returns_flat_standard_events():
    state = stable()
    assembler = StableEventAssembler('s')
    before = [{'name': '八卦阵', 'slot': '防具'}]
    after = [{'name': '仁王盾', 'slot': '防具'}]
    assembler.assemble(state.update(frame(1), [player(1, equipment=before)]))
    assembler.assemble(state.update(frame(2), [player(2, equipment=before)]))
    assembler.assemble(state.update(frame(3), [player(3, equipment=after)]))
    events = assembler.assemble(state.update(frame(4), [player(4, equipment=after)]))
    assert events and all(hasattr(event, 'rule_event_id') for event in events)
    assert {event.rule_event_id for event in events} == {'AFTER_EQUIP', 'BEFORE_EQUIP'}


def test_turn_and_phase_changes_become_standard_timing_events():
    state = stable()
    assembler = StableEventAssembler('s')
    assembler.assemble(state.update(frame(1), [context(1, turn='P3', phase='PLAY')]))
    assembler.assemble(state.update(frame(2), [context(2, turn='P3', phase='PLAY')]))
    assembler.assemble(state.update(frame(3), [context(3, turn='P1', phase='PLAY')]))
    events = assembler.assemble(state.update(frame(4), [context(4, turn='P1', phase='PLAY')]))
    assert [(event.event_type, event.rule_event_id) for event in events] == [('TURN_START', 'TURN_START')]
    assembler.assemble(state.update(frame(5), [context(5, turn='P1', phase='DRAW')]))
    events = assembler.assemble(state.update(frame(6), [context(6, turn='P1', phase='DRAW')]))
    assert [(event.event_type, event.fields['phase']) for event in events] == [('PHASE_START', 'DRAW')]


def test_world_session_waits_for_identity_seat_and_turn_order():
    state = stable()
    session = WorldSession('s', ruleset_version='r')
    snapshot = state.update(frame(1), [player(1, hp=4)])
    report = session.update(snapshot, own_seat=3)
    assert report['status'] == 'WAITING_IDENTITY' and session.world is None
    snapshot = state.update(frame(2), full_board(2))
    report = session.update(snapshot, own_seat=3)
    assert report['status'] == 'WAITING_TURN_ORDER' and session.world is None
    assert session.seen_order == ['P3'] and report['turn_order'] == []


def test_world_session_mirrors_confirmed_facts_and_keeps_hidden_hands_unknown():
    _, session, snapshot, report = match_snapshot()
    assert report['status'] == 'READY', report
    assert report['seat_map'] == {'P3': 'P3', 'P2': 'P4', 'P1': 'P1', 'P4': 'P2'}
    assert session.world.players['P3'].hp == 4
    view = snapshot.slots['P3'].fields['hand'].value
    world_hand = session.world.cards_in('P3', '手牌')
    assert len(world_hand) == len(view)
    assert sorted((session.world.cards[uid].printed_name,
                   session.world.cards[uid].printed_suit,
                   session.world.cards[uid].printed_rank) for uid in world_hand) == sorted(
        (card['name'], card['suit'], card['rank']) for card in view)
    observed = session.world.observe('P3')
    for pid, row in observed['players'].items():
        if pid != 'P3':
            assert 'hand' not in row and row['hand_count'] == 4
    assert session.world.PROFILE['teammate_hand_visibility'] is False
    assert report['unknown_aspects']


def test_world_session_blocks_decision_when_a_field_conflicts_or_is_missing():
    state, session, _, _ = match_snapshot()
    assert session.world is not None
    conflict = state.update(frame(11), full_board(11, tag='a') + [
        player(11, pid='P2', tag='b', hp=1)])
    report = session.update(conflict, own_seat=3)
    assert report['status'] in ('DESYNC', 'PARTIAL')
    decision = session.decide(hand_complete=True)
    assert decision['status'] != 'WORLD_ACTION'
    assert decision['status'] in ('DESYNC', 'UNCONFIRMED_FIELDS', 'WAITING_TURN')
    # Confirm somebody else's turn so the own-turn gate must block too.
    session.update(state.update(frame(12), full_board(12, turn='P1')), own_seat=3)
    snapshot = state.update(frame(13), full_board(13, turn='P1'))
    session.update(snapshot, own_seat=3)
    # 新设计：不是“我的回合”就不决策；没有操作窗口时统一报 WAITING_WINDOW。
    assert session.decide(hand_complete=True)['status'] in ('WAITING_TURN',
                                                           'WAITING_WINDOW')


def test_world_session_blocks_decision_while_a_response_window_is_open():
    state, session, _, _ = match_snapshot()
    assert session.world is not None
    session.update(state.update(frame(11), full_board(11, window='DYING_RESPONSE')), own_seat=3)
    snapshot = state.update(frame(12), full_board(12, window='DYING_RESPONSE'))
    session.update(snapshot, own_seat=3)
    decision = session.decide(hand_complete=True)
    assert decision['status'] == 'WAITING_WINDOW', decision


def test_world_session_decides_only_from_game_world_legal_actions():
    _, session, _, report = match_snapshot()
    assert report['status'] == 'READY', report
    decision = session.decide(hand_complete=True)
    assert decision['status'] == 'WORLD_ACTION', decision
    assert decision['source'] == 'GAME_WORLD_LEGAL_ACTIONS'
    assert decision['canonical_action'] in session.world.legal_actions('P3')
    assert decision['candidate_count'] >= 1
    cached = session.decide(hand_complete=True)
    assert cached is decision
    assert session.decide(hand_complete=False)['status'] == 'HAND_INCOMPLETE'


# --------------------------------------------------------------------------- #
# world_session corrections: seat mapping, retained cards, missing seats,
# constraint refusal, decision cache, explicit identity blocker
# --------------------------------------------------------------------------- #
class _EventEvidence:
    def __init__(self, frames):
        self.frame_ids = tuple(frames)


class _Event:
    def __init__(self, event_type, actor, fields, frames):
        self.rule_event_id = 'HP_CHANGE' if event_type == 'HP_CHANGE' else None
        self.event_type = event_type
        self.actor = actor
        self.fields = fields
        self.evidence = _EventEvidence(frames)


class _ReplayFact:
    def __init__(self, status, value=None, frames=()):
        from types import SimpleNamespace
        self.status = status
        self.value = value
        self.evidence = SimpleNamespace(frame_ids=tuple(frames))
        self.candidates = ()
        self.reason = None


class _ReplaySlot:
    def __init__(self, fields):
        self.fields = fields


def _import_simple_namespace():
    from types import SimpleNamespace
    return SimpleNamespace


def _fake_snapshot(players, *, context=None, frame_id='fake', revision=1):
    """Minimal stable-snapshot stand-in (all fields default UNKNOWN)."""
    from types import SimpleNamespace
    names = ('general', 'faction', 'hp', 'max_hp', 'armor', 'alive', 'seat_id',
             'hand_count', 'hand', 'equipment', 'judge_zone', 'marks')
    slots = {}
    for seat, fields in players.items():
        facts = {}
        for name in names:
            row = fields.get(name)
            if row is None:
                facts[name] = _ReplayFact('UNKNOWN')
            elif isinstance(row, tuple):
                facts[name] = _ReplayFact(row[0], row[1],
                                          [f'{frame_id}:{seat}.{name}'])
            else:
                facts[name] = _ReplayFact('CONFIRMED', row,
                                          [f'{frame_id}:{seat}.{name}'])
        slots[seat] = _ReplaySlot(facts)
    return SimpleNamespace(session_id='s', frame_id=frame_id, revision=revision,
                           ruleset_version='r', slots=slots,
                           context=dict(context or {}), critical_gaps=(),
                           blocking_fields=(), card_constraints=())


def _ctx(name, value, frame='f'):
    return {'status': 'CONFIRMED', 'value': value,
            'evidence': {'frame_ids': [f'{frame}:{name}']}}


def test_flow_owner_roles_are_mapped_to_world_players():
    from 屏幕桥接.card_flow import CardFlowLedger
    _, session, _, _ = match_snapshot()
    assert session.world is not None
    ledger = CardFlowLedger()
    ledger.observe({'number': 1, 'hand': [], 'hand_complete': True,
                    'own_hand_count_badge': 0, 'equipped_previews': [],
                    'board': {'LEFT': {
                        'relationship': 'ENEMY', 'judge_zone': [],
                        'equipment': [{'name': '青釭剑', 'suit': 'spade',
                                       'rank': 6, 'slot': 'weapon'}]}}})
    # A fresh stable layer: equipment must be UNKNOWN so the ledger is the only
    # evidence for the equipment zone (a confirmed empty row would win).
    fresh = stable()
    rows = [player(11, pid=pid, hp=4, max_hp=4, alive=True,
                   general_id=GENERALS[pid],
                   team=1 if pid in ('P2', 'P4') else 0,
                   seat_id=int(pid[1]), hand_count=4, judge_zone=[],
                   armor=0, marks={}) for pid in GENERALS if pid != 'P3']
    rows.append(player(11, pid='P3', hp=4, max_hp=4, alive=True,
                       general_id=GENERALS['P3'], team=0, seat_id=3,
                       hand=OWN_HAND, hand_count=2, judge_zone=[], armor=0,
                       marks={}))
    rows.append(context(11, turn='P3', phase='PLAY'))
    snapshot = fresh.update(frame(11), rows)
    session.update(snapshot, own_seat=3, flow=ledger)
    # LEFT is screen player slot P2, which the observed turn ring maps to world P4.
    world_pid = session.seat_map['P2']
    equipped = [session.world.cards[uid].printed_name
                for uid in session.world.cards_in(world_pid, '装备区的牌')]
    assert '青釭剑' in equipped
    slots = session.world.players[world_pid].equipment_slots
    assert slots.get('weapon') in session.world.zones[('EQUIPMENT', world_pid, None)]


def test_retained_ledger_card_is_not_desync():
    from 屏幕桥接.card_flow import CardFlowLedger
    _, session, _, _ = match_snapshot()
    ledger = CardFlowLedger()
    ledger.observe({'number': 1, 'hand': [
        {'name': '杀', 'suit': 'spade', 'rank': 7, 'status': 'RECOGNIZED',
         'left': 10, 'top': 620},
        {'name': '闪', 'suit': 'heart', 'rank': 2, 'status': 'RECOGNIZED',
         'left': 60, 'top': 620}], 'hand_complete': True,
        'own_hand_count_badge': 2, 'equipped_previews': [], 'board': {}})
    ledger.observe({'number': 2, 'hand': [
        {'name': '杀', 'suit': 'spade', 'rank': 7, 'status': 'RECOGNIZED',
         'left': 10, 'top': 620}], 'hand_complete': False,
        'own_hand_count_badge': 2, 'equipped_previews': [], 'board': {}})
    assert any(entry['state'] == 'RETAINED' for entry in ledger.entries.values())
    fresh = stable()
    rows = [player(12, pid=pid, hp=4, max_hp=4, alive=True,
                   general_id=GENERALS[pid],
                   team=1 if pid in ('P2', 'P4') else 0,
                   seat_id=int(pid[1]), hand_count=4, equipment=[],
                   judge_zone=[], armor=0, marks={}) for pid in GENERALS if pid != 'P3']
    rows.append(player(12, pid='P3', hp=4, max_hp=4, alive=True,
                       general_id=GENERALS['P3'], team=0, seat_id=3,
                       hand=OWN_HAND[:1], hand_count=2, judge_zone=[],
                       armor=0, marks={}))
    rows.append(context(12, turn='P3', phase='PLAY'))
    snapshot = fresh.update(frame(12), rows)
    session.update(snapshot, own_seat=3, flow=ledger)
    report = session.report()
    assert report['status'] != 'DESYNC', report['mismatches']
    assert report['retained'], 'RETAINED 必须在报告里显式出现，而不是 DESYNC'


def test_missing_seat_never_raises_keyerror():
    _, session, _, _ = match_snapshot()
    assert session.world is not None
    partial = _fake_snapshot({'P1': {'general': GENERALS['P1'], 'hp': 4,
                                     'max_hp': 4, 'hand_count': 4}},
                             frame_id='partial')
    report = session.update(partial, own_seat=3)
    assert report['status'] in ('READY', 'PARTIAL', 'DESYNC',
                                'WAITING_SEAT', 'WAITING_TURN_ORDER',
                                'IDENTITY_UNRESOLVED')
    # The absent P2/P4 must not have been invented.
    assert report['status'] != 'READY' or not report['mismatches']


def test_partial_seat_snapshot_reports_waiting_seat_reason():
    from 屏幕桥接.world_session import WorldSession
    session = WorldSession('s', ruleset_version='r')
    first = _fake_snapshot({
        'P1': {'general': GENERALS['P1'], 'hp': 4, 'max_hp': 4,
               'hand_count': 4},
        'P2': {'general': GENERALS['P2'], 'hp': 4, 'max_hp': 4,
               'hand_count': 4}},
        context={'turn': _ctx('turn', 'P1', frame='f1')}, frame_id='f1')
    session.update(first, own_seat=3)
    second = _fake_snapshot({
        'P1': {'general': GENERALS['P1'], 'hp': 4, 'max_hp': 4,
               'hand_count': 4},
        'P2': {'general': GENERALS['P2'], 'hp': 4, 'max_hp': 4,
               'hand_count': 4}},
        context={'turn': _ctx('turn', 'P2', frame='f2')}, frame_id='f2')
    report = session.update(second, own_seat=3)
    assert report['world_revision'] == 0
    assert report['status'] in ('WAITING_SEAT', 'WAITING_TURN_ORDER',
                                'WAITING_IDENTITY')
    assert report['reason'], '等待必须有明确原因'


def test_identity_unresolved_after_patience_with_evidence():
    from 屏幕桥接.world_session import IDENTITY_UNRESOLVED_AFTER, WorldSession
    session = WorldSession('s', ruleset_version='r')
    report = None
    for index in range(IDENTITY_UNRESOLVED_AFTER + 2):
        snap = _fake_snapshot(
            {'P1': {'general': GENERALS['P1'], 'hp': 4, 'max_hp': 4,
                    'hand_count': 4},
             'P2': {'hp': 4}, 'P3': {'hp': 4}, 'P4': {'hp': 4}},
            context={'turn': _ctx('turn', 'P1', frame=f'f{index}')},
            frame_id=f'f{index}', revision=index)
        report = session.update(snap, own_seat=3)
    assert report['status'] == 'IDENTITY_UNRESOLVED'
    assert report['identity_unresolved'] is True
    assert set(report['missing_generals']) == {'P2', 'P3', 'P4'}
    assert report['identity_evidence']['P1']
    decision = session.decide(hand_complete=True)
    assert decision['status'] == 'IDENTITY_UNRESOLVED'


def test_constraint_blocked_field_is_not_written_and_becomes_desync():
    state, session, _, _ = match_snapshot()
    constraints = {'schema_version': 'screen-world-constraints/1.0',
                   'status': 'CONFLICT', 'counts': {'CONFLICT': 1},
                   'blocked_fields': {'P1.hp': {'status': 'CONFLICT',
                                                'rule_id': 'B_HP_CONSISTENCY',
                                                'degraded_to': 'UNKNOWN',
                                                'evidence': ['f21:P1.hp']}},
                   'conflicts': [{'rule_id': 'B_HP_CONSISTENCY',
                                  'subject': 'P1.hp', 'evidence': ['f21:P1.hp']}]}

    def rows_for(hp):
        rows = [player(21, pid=pid, hp=4, max_hp=4, alive=True,
                       general_id=GENERALS[pid],
                       team=1 if pid in ('P2', 'P4') else 0,
                       seat_id=int(pid[1]), hand_count=4, equipment=[],
                       judge_zone=[], armor=0, marks={})
                for pid in GENERALS if pid != 'P1']
        rows.append(player(21, pid='P1', hp=hp, max_hp=4, alive=True,
                           general_id=GENERALS['P1'], team=1, seat_id=1,
                           hand_count=4, equipment=[], judge_zone=[],
                           armor=0, marks={}))
        rows.append(player(21, pid='P3', hand=OWN_HAND, hand_count=2))
        rows.append(context(21, turn='P3', phase='PLAY'))
        return rows

    # Two agreeing reads confirm the new screen HP before reconciliation.
    state.update(frame(20), rows_for(1))
    snapshot = state.update(frame(21), rows_for(1))
    assert snapshot.slots['P1'].fields['hp'].status == 'CONFIRMED'
    report = session.update(snapshot, own_seat=3, constraints=constraints)
    # Blocked write: the world keeps its previous (4) HP, screen says 1 → DESYNC.
    assert session.world.players[session.seat_map['P1']].hp == 4
    assert report['status'] == 'DESYNC'
    assert any(row['field'] == 'P1.hp' for row in report['mismatches'])
    assert report['constraints']['status'] == 'CONFLICT'
    assert session.decide(hand_complete=True)['status'] == 'DESYNC'


def test_decision_cache_key_includes_hand_faces_and_hp():
    _, session, _, _ = match_snapshot()
    decision = session.decide(hand_complete=True)
    assert decision['status'] == 'WORLD_ACTION'
    key = session._decision_key
    assert len(key) == 6
    assert isinstance(key[4], tuple) and key[4]       # sorted hand faces
    assert isinstance(key[5], tuple) and key[5]       # seat/hp pairs


def test_hp_change_event_carries_explicit_delta():
    state = stable()
    assembler = StableEventAssembler('s')
    assembler.assemble(state.update(frame(1), [player(1, pid='P1', hp=4)]))
    assembler.assemble(state.update(frame(2), [player(2, pid='P1', hp=4)]))
    assembler.assemble(state.update(frame(3), [player(3, pid='P1', hp=3)]))
    events = assembler.assemble(state.update(frame(4), [player(4, pid='P1', hp=3)]))
    assert len(events) == 1
    assert events[0].fields['hp_delta'] == -1
    assert events[0].fields['hp_before'] == 4
    assert events[0].fields['hp_after'] == 3
    assert events[0].rule_event_id == 'HP_CHANGE'
    assert events[0].fields['cause'] == 'UNKNOWN'
