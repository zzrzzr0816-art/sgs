"""牌流线索台账：跨帧身份、去向消解与转化绑定。"""
from 屏幕桥接.card_flow import CardFlowLedger


def card(name, suit, rank, left=20, top=620, selected=False, status='RECOGNIZED'):
    return {'name': name, 'suit': suit, 'rank': rank, 'status': status,
            'left': left, 'top': top, 'selected': selected}


def frame(number, hand=(), badge=None, complete=False, previews=(), board=None, **extra):
    data = {'number': number, 'hand': list(hand), 'hand_complete': complete,
            'own_hand_count_badge': badge,
            'equipped_previews': list(previews),
            'board': board or {'SELF': {'relationship': 'SELF',
                                        'equipment': [], 'judge_zone': []}}}
    data.update(extra)
    return data


def equipment_board(rows, role='SELF'):
    return {role: {'relationship': role, 'equipment': rows, 'judge_zone': []}}


def test_missed_read_is_retained_not_removed():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('闪', 'diamond', 11, 10), card('杀', 'spade', 7, 60)],
                         badge=2, complete=True))
    ledger.observe(frame(2, [card('闪', 'diamond', 11, 10)], badge=2, complete=False))
    hand = ledger.hand_view()
    assert len(hand) == 2
    states = {row['name']: row['state'] for row in hand}
    assert states['杀'] == 'RETAINED'
    assert not [item for item in ledger.transitions if item['frame'] == 2]


def test_clicked_equipment_is_inferred_then_confirmed():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('诸葛连弩', 'club', 1, 10, selected=True)],
                         badge=1, complete=True))
    ledger.observe(frame(2, [], badge=0, complete=True))
    row = [item for item in ledger.transitions if item['clue'] == 'CLICK_EQUIP'][-1]
    assert (row['to'], row['state']) == ('EQUIPMENT', 'INFERRED')
    ledger.observe(frame(3, [], badge=0, complete=True,
                         board=equipment_board(
                             [{'name': '诸葛连弩', 'suit': 'club', 'rank': 1,
                               'slot': 'weapon'}])))
    held = ledger.compact()['equipment']['SELF']
    assert [(item['name'], item['state']) for item in held] == [('诸葛连弩', 'CONFIRMED')]


def test_slash_target_is_recorded():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('杀', 'spade', 7, 10, selected=True)],
                         badge=1, complete=True))
    ledger.observe(frame(2, [], badge=0, complete=True, selected_targets=['TOP']))
    row = [item for item in ledger.transitions if item['clue'] == 'CARD_TARGET'][-1]
    assert row['to'] == 'DISCARD'
    assert row['target'] == 'TOP'


def test_delayed_trick_goes_to_target_judge_zone():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('乐不思蜀', 'spade', 6, 10, selected=True)],
                         badge=1, complete=True))
    ledger.observe(frame(2, [], badge=0, complete=True, selected_targets=['RIGHT']))
    row = [item for item in ledger.transitions if item['clue'] == 'TARGET_JUDGE'][-1]
    assert row['to'] == 'JUDGE'
    zones = ledger.zones({'RIGHT': 'P2', 'SELF': 'P3'})
    assert row['card']['uid'] in zones[('JUDGE', 'P2', None)]


def test_new_faces_are_bound_from_deck_on_draw():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('闪', 'diamond', 11, 10)], badge=1, complete=True))
    ledger.observe(frame(2, [card('闪', 'diamond', 11, 10), card('桃', 'heart', 3, 60),
                             card('杀', 'spade', 8, 100)], badge=3, complete=True))
    draws = [item for item in ledger.transitions
             if item['clue'] == 'NEW_HAND_FACE' and item['frame'] == 2]
    assert len(draws) == 2
    assert {(item['from'], item['to']) for item in draws} == {('DRAW', 'HAND')}


def test_discard_phase_uses_selected_card():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('闪', 'diamond', 11, 10),
                             card('桃', 'heart', 3, 60, selected=True)],
                         badge=2, complete=True,
                         turn_context={'current_phase': 'DISCARD'}))
    ledger.observe(frame(2, [card('闪', 'diamond', 11, 10)], badge=1, complete=True,
                         turn_context={'current_phase': 'DISCARD'}))
    row = [item for item in ledger.transitions if item['clue'] == 'DISCARD_PHASE'][-1]
    assert row['to'] == 'DISCARD'
    assert row['card']['name'] == '桃'


def test_conversion_material_and_virtual_result():
    ledger = CardFlowLedger()
    prompt = {'material_name': '杀', 'result_name': '火杀', 'source': 'PROMPT'}
    ledger.observe(frame(1, [card('杀', 'spade', 7, 10), card('桃', 'heart', 3, 60)],
                         badge=2, complete=True,
                         conversion_observation=prompt, confirmed_material_uses=0))
    assert ledger.conversions and ledger.conversions[-1]['state'] == 'INFERRED'
    ledger.observe(frame(2, [card('杀', 'spade', 7, 10), card('桃', 'heart', 3, 60)],
                         badge=2, complete=True,
                         conversion_observation=prompt, confirmed_material_uses=1))
    used = [e for e in ledger.entries.values() if e['name'] == '杀' and e['zone'] == 'DISCARD']
    assert used and used[0]['clue'] == 'CONVERSION_MATERIAL'
    virtual = [e for e in ledger.entries.values()
               if e['name'] == '火杀' and e['zone'] == 'PROCESSING']
    assert virtual and virtual[0]['state'] == 'INFERRED'


def test_no_clue_never_returns_card_to_deck():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('闪', 'diamond', 11, 10)], badge=1, complete=True))
    uid = ledger.hand_view()[0]['uid']
    ledger.observe(frame(2, [], badge=0, complete=True))
    assert ledger.entries[uid]['zone'] == 'PENDING'
    zones = ledger.zones({'SELF': 'P3'})
    assert uid in zones[('PROCESSING', None, None)]
    assert uid not in zones.get(('DRAW_PILE', None, None), ())


def test_same_face_copies_keep_their_uid_by_position():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('闪', 'diamond', 11, 10),
                             card('闪', 'diamond', 11, 60)], badge=2, complete=True))
    first = {row['left']: row['uid'] for row in ledger.hand_view()}
    ledger.observe(frame(2, [card('闪', 'diamond', 11, 60),
                             card('闪', 'diamond', 11, 10)], badge=2, complete=True))
    second = {row['left']: row['uid'] for row in ledger.hand_view()}
    assert first[10] == second[10]
    assert first[60] == second[60]
    assert len(set(first.values())) == 2


class _Fact:
    status = 'UNKNOWN'
    value = None
    evidence = None


class _Slot:
    def __init__(self):
        self.fields = {name: _Fact() for name in (
            'general', 'faction', 'hp', 'max_hp', 'armor', 'alive',
            'hand_count', 'hand', 'equipment', 'judge_zone', 'marks')}


class _Snapshot:
    def __init__(self):
        self.slots = {role: _Slot() for role in ('TOP', 'LEFT', 'RIGHT', 'SELF')}
        self.context = {}
        self.card_constraints = []
        self.critical_gaps = []


def test_world_alignment_keeps_unobserved_cards_out_of_the_deck():
    from 屏幕桥接.world_session import WorldSession
    from 世界模型.core import GameWorld

    ledger = CardFlowLedger()
    board = {'SELF': {'relationship': 'SELF', 'judge_zone': [],
                      'equipment': [{'name': '青釭剑', 'suit': 'spade', 'rank': 6,
                                     'slot': 'weapon'}]}}
    ledger.observe(frame(1, [card('闪', 'diamond', 11, 10)], board=board))
    hand_uid = ledger.hand_view()[0]['uid']
    # Next frame the hand and the equipment row are both missed by recognition.
    ledger.observe(frame(2, []))
    assert ledger.entries[hand_uid]['zone'] == 'HAND'

    session = WorldSession('s', ruleset_version='r', own_seat='SELF')
    session.world = GameWorld(['一将/将1/凌统', '一将/将1/吴国太',
                               '一将/将1/张春华', '一将/将1/徐庶'], seed=0)
    session.seat_map = {'TOP': 'P1', 'RIGHT': 'P2', 'SELF': 'P3', 'LEFT': 'P4'}
    snapshot = _Snapshot()
    session._align_flow(snapshot, ledger)

    zones = session.world.zones
    equipped = [uid for (zone, _, _), uids in zones.items()
                if zone == 'EQUIPMENT' for uid in uids]
    deck = zones[('DRAW_PILE', None, None)]
    assert equipped and session.world.cards[equipped[0]].printed_name == '青釭剑'
    assert hand_uid in zones[('HAND', 'P3', None)]
    assert hand_uid not in deck and equipped[0] not in deck


# --------------------------------------------------------------------------- #
# world seat mapping / equivalence group / non-confirmed reporting
# --------------------------------------------------------------------------- #
def test_zones_map_screen_role_owner_to_world_player():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('闪', 'diamond', 11, 10)],
                         badge=1, complete=True))
    zones = ledger.zones({'SELF': 'P3'})
    uid = ledger.hand_view()[0]['uid']
    assert uid in zones[('HAND', 'P3', None)]
    # An owner that the caller's seat map does not translate is skipped, not
    # guessed into another player's zone.
    un_mapped = ledger.zones({'TOP': 'P1'})
    assert not un_mapped


def test_zones_skip_untranslated_equipment_owner():
    ledger = CardFlowLedger()
    board = {'RIGHT': {'relationship': 'ENEMY', 'judge_zone': [],
                       'equipment': [{'name': '青釭剑', 'suit': 'spade',
                                      'rank': 6, 'slot': 'weapon'}]}}
    ledger.observe(frame(1, [], board=board))
    zones = ledger.zones({'SELF': 'P3'})
    assert not any(pid == '' or pid is None for _zone, pid, _special in zones)
    assert not any(zone == 'EQUIPMENT' for zone, _pid, _special in zones)


def test_same_face_copies_share_a_stable_equivalence_group():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('闪', 'diamond', 11, 10),
                             card('闪', 'diamond', 11, 60)],
                         badge=2, complete=True))
    hand = ledger.hand_view()
    groups = {row['equivalence_group'] for row in hand}
    assert groups == {'闪|diamond|11'}
    uids = {row['left']: row['uid'] for row in hand}
    ledger.observe(frame(2, [card('闪', 'diamond', 11, 60),
                             card('闪', 'diamond', 11, 10)],
                         badge=2, complete=True))
    swapped = {row['left']: row['uid'] for row in ledger.hand_view()}
    assert uids == swapped
    assert not [row for row in ledger.hand_view()
                if row['equivalence_group'] != '闪|diamond|11']


def test_nonconfirmed_reports_retained_and_pending_cards():
    ledger = CardFlowLedger()
    ledger.observe(frame(1, [card('闪', 'diamond', 11, 10),
                             card('杀', 'spade', 7, 60)],
                         badge=2, complete=True))
    ledger.observe(frame(2, [card('闪', 'diamond', 11, 10)],
                         badge=2, complete=False))
    retained = [row for row in ledger.nonconfirmed()
                if row['state'] == 'RETAINED']
    assert retained and retained[0]['name'] == '杀'
    # A card that left the hand without a destination clue stays PENDING.
    ledger.observe(frame(3, [], badge=0, complete=True))
    pending = [row for row in ledger.nonconfirmed() if row['state'] == 'PENDING']
    assert pending, '无去向线索的离手牌必须显式 PENDING'
    assert all(row['zone'] == 'PENDING' for row in pending)

