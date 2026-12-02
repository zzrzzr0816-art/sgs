"""屏幕事实层：证据/模糊牌/数量对账（无识别依赖）。"""
import numpy as np
import pytest

from sgs_core.state.observations import (
    CONFIRMED, FUZZY, RECONCILE_PENDING, ObservationFact, Evidence,
    ObservationLedger, FuzzyCard, EVIDENCE_TARGET_LINE,
    EVIDENCE_PROMPT_TEXT, EVIDENCE_CARD_FACE, EVIDENCE_ZONE_COUNT,
    target_line_observations,
)


def test_fact_requires_evidence_before_confirmation():
    ledger = ObservationLedger()
    fact = ledger.record('use_card', actor_seat=2, target_seats=(4,),
                         status=FUZZY, confidence=0.4)
    assert fact.status == FUZZY
    assert fact.validate() == []
    ledger.record_evidence(fact, Evidence(
        source=EVIDENCE_TARGET_LINE, detail={'from': [200, 420],
                                             'to': [360, 375]},
        confidence=0.8))
    ledger.record_evidence(fact, Evidence(
        source=EVIDENCE_PROMPT_TEXT, detail={'text': '请出1张闪'},
        confidence=0.9))
    assert fact.status == CONFIRMED
    assert len(fact.evidence) == 2
    assert fact.confidence >= 0.9


def test_duplicate_facts_merge_evidence_once():
    ledger = ObservationLedger()
    first = ledger.record('use_card', actor_seat=3, target_seats=(1,),
                          card={'name': '杀'}, status=FUZZY)
    second = ledger.record('use_card', actor_seat=3, target_seats=(1,),
                           card={'name': '杀'}, status=FUZZY)
    assert first is second
    assert len(ledger.facts) == 1


def test_unknown_hand_is_fuzzy_not_guessed():
    ledger = ObservationLedger()
    cards = ledger.declare_unknown_hand(seat=4, count=3)
    assert len(cards) == 3
    assert all(card.status == FUZZY for card in cards)
    assert all(card.candidate_names() == [] for card in cards)
    assert len(ledger.fuzzy_in(4)) == 3


def test_skill_trace_narrows_fuzzy_hand_to_known_card():
    ledger = ObservationLedger()
    ledger.declare_unknown_hand(seat=4, count=2)
    ledger.narrow(4, names=['闪', '桃'], note='技能：弃置一张基本牌')
    narrowed = [card for card in ledger.fuzzy_in(4)
                if card.candidate_names() == ['闪', '桃']]
    assert narrowed, '候选集合应被收窄'
    ledger.narrow(4, names=['闪'], note='公共信息：展示为闪')
    confirmed = [card for card in ledger.fuzzy_in(4)
                 if card.status == CONFIRMED and card.known.get('name') == '闪']
    assert confirmed, '候选唯一时应转为已知'
    trace = ledger.trace(confirmed[0].card_id)
    assert trace['found'] is True
    kinds = [row['kind'] for row in trace['provenance']]
    assert 'NARROW' in kinds and 'CONFIRMED' in kinds


def test_playing_fuzzy_card_consumes_it_and_keeps_trace():
    ledger = ObservationLedger()
    cards = ledger.declare_unknown_hand(seat=2, count=2)
    ledger.consume(2, count=1, note='对手打出：杀')
    remaining = ledger.fuzzy_in(2)
    assert len(remaining) == 1
    assert remaining[0].count == 1
    trace = ledger.trace(remaining[0].card_id)
    assert trace['found']


def test_deck_count_mismatch_goes_to_reconcile_pending():
    ledger = ObservationLedger()
    ok = ledger.reconcile_zone('DISCARD_PILE', engine_count=3,
                               screen_count=3,
                               evidence={'source': EVIDENCE_ZONE_COUNT})
    assert ok['status'] == CONFIRMED
    bad = ledger.reconcile_zone('DISCARD_PILE', engine_count=3,
                                screen_count=5,
                                evidence={'source': EVIDENCE_ZONE_COUNT})
    assert bad['status'] == RECONCILE_PENDING
    assert bad['delta'] == 2
    assert ledger.reconcile_issues == [bad]
    unreadable = ledger.reconcile_zone('DRAW_PILE', engine_count=40,
                                       screen_count=None)
    assert unreadable['status'] == 'UNKNOWN'


def test_serialization_roundtrip_preserves_facts_and_fuzzy():
    ledger = ObservationLedger(session_id='s1')
    ledger.record('phase_start', actor_seat=2,
                  evidence=[Evidence(EVIDENCE_PROMPT_TEXT,
                                     {'phase': 'PLAY'}, 0.9)],
                  status=CONFIRMED)
    ledger.declare_unknown_hand(4, 2)
    data = ledger.to_dict()
    restored = ObservationLedger.from_dict(data)
    assert restored.session_id == 's1'
    assert len(restored.facts) == len(ledger.facts)
    assert set(restored.fuzzy) == set(ledger.fuzzy)
    assert restored.facts[0].status == CONFIRMED
    assert restored.to_dict()['facts'][0]['evidence'][0]['source'] == \
        EVIDENCE_PROMPT_TEXT


def test_target_line_observations_mark_target_seat_only():
    lines = [{'kind': 'LINE', 'from': [214, 430], 'to': [78, 375],
              'length': 150.0, 'confidence': 0.8}]
    anchors = {1: (360, 670), 3: (70, 380),
               2: (218, 180), 4: (360, 380)}
    facts = target_line_observations(lines, anchors)
    assert len(facts) == 1
    assert facts[0].kind == 'target_hint'
    assert facts[0].target_seats == (3,)
    assert facts[0].actor_seat is None, '指向线不能凭空判定使用者'
    assert facts[0].status == FUZZY


def test_link_target_hint_requires_known_actor():
    ledger = ObservationLedger()
    use = ledger.record('use_card', actor_seat=2, card={'name': '杀'},
                        status=CONFIRMED, confidence=0.9)
    hint = ledger.record('target_hint', target_seats=(4,), status=FUZZY,
                         confidence=0.7,
                         evidence=[Evidence(EVIDENCE_TARGET_LINE,
                                            {'from': [214, 430],
                                             'to': [360, 375]}, 0.7)])
    assert ledger.link_target_hint(hint, actor_seat=None) is None
    linked = ledger.link_target_hint(hint, actor_seat=2)
    assert linked is use
    assert use.target_seats == (4,)
    assert hint.status == CONFIRMED
    assert any(evidence.source == EVIDENCE_TARGET_LINE
               for evidence in use.evidence)


def test_link_target_hint_does_not_cross_different_actor():
    ledger = ObservationLedger()
    ledger.record('use_card', actor_seat=2, card={'name': '杀'},
                  status=CONFIRMED)
    hint = ledger.record('target_hint', target_seats=(4,), status=FUZZY)
    assert ledger.link_target_hint(hint, actor_seat=1) is None


def test_record_played_card_narrows_and_consumes_fuzzy_hand():
    ledger = ObservationLedger()
    ledger.declare_unknown_hand(2, 3)
    result = ledger.record_played_card(2, '闪', skill=None)
    assert result['card'] is not None
    assert result['card']['known'].get('name') == '闪'
    assert result['card']['status'] == CONFIRMED
    kinds = [row['kind'] for row in result['trace']['provenance']]
    assert 'PLAYED' in kinds and 'CONSUMED' in kinds
    remaining = ledger.fuzzy_in(2)
    assert sum(card.count for card in remaining) == 2
    use_fact = ledger.recent_use_fact(actor_seat=2)
    assert use_fact is not None and use_fact.card == {'name': '闪'}


def test_record_played_card_without_face_consumes_unknown():
    ledger = ObservationLedger()
    ledger.declare_unknown_hand(4, 2)
    result = ledger.record_played_card(4, None)
    assert result['card'] is not None
    assert sum(card.count for card in ledger.fuzzy_in(4)) == 1

def test_link_target_to_fact_merges_evidence_and_targets():
    ledger = ObservationLedger()
    use = ledger.record('use_card', actor_seat=2, card={'name': '杀'},
                        status=FUZZY, confidence=0.5)
    hint = ledger.record('target_hint', target_seats=(4,), status=FUZZY,
                         confidence=0.7,
                         evidence=[Evidence(EVIDENCE_TARGET_LINE,
                                            {'from': [214, 430],
                                             'to': [360, 375]}, 0.7)])
    linked = ledger.link_target_to_fact(hint, use)
    assert linked is use
    assert use.target_seats == (4,)
    assert use.status == CONFIRMED
    assert hint.status == CONFIRMED
    assert any(evidence.source == EVIDENCE_TARGET_LINE
               for evidence in use.evidence)
