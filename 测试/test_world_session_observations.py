"""WorldSession 观测接入：阶段/指向线/模糊手牌/数量对账。"""
from types import SimpleNamespace

from sgs_core.state.world_session import WorldSession


def _session():
    session = WorldSession('s1', 'ruleset', own_seat='P3')
    session.own_seat_number = 3
    session.seat_map = {'SELF': 'P3', 'RIGHT': 'P2',
                        'TOP': 'P4', 'LEFT': 'P1'}
    return session


def _frame(**updates):
    frame = {
        'situation': {'timing': {'round': 1, 'current_turn_player': 'P3',
                                 'current_phase': 'PLAY'}},
        'board': {
            'SELF': {'hand_count': 5},
            'LEFT': {'hand_count': 2},
            'TOP': {'hand_count': 3},
            'RIGHT': {'hand_count': 4},
        },
        'target_hints': [{'target_seats': [3], 'fact_id': 'hint1',
                          'confidence': 0.6}],
    }
    frame.update(updates)
    return frame


def test_turn_and_phase_facts_recorded_with_evidence():
    session = _session()
    session.observe_frame(_frame())
    facts = {(fact.kind, fact.actor_seat) for fact in session.observations.facts}
    assert ('turn_start', 3) in facts
    assert ('phase_start', 3) in facts
    phase_fact = next(fact for fact in session.observations.facts
                      if fact.kind == 'phase_start')
    assert phase_fact.card == {'phase': 'PLAY'}
    assert phase_fact.evidence and phase_fact.evidence[0].source


def test_target_hint_is_fuzzy_and_keeps_evidence():
    session = _session()
    session.observe_frame(_frame())
    hints = [fact for fact in session.observations.facts
             if fact.kind == 'target_hint']
    assert len(hints) == 1
    assert hints[0].target_seats == (3,)
    assert hints[0].status == 'FUZZY'


def test_opponent_hand_counts_become_fuzzy_and_consume_on_decrease():
    session = _session()
    session.observe_frame(_frame())
    # TOP(P4)=3, RIGHT(P2)=4, LEFT(P1)=2 → 共 9 张模糊手牌
    cards = [card for card in session.observations.fuzzy.values()
             if card.zone == 'HAND' and card.count > 0]
    assert len(cards) == 9
    assert all(card.candidate_names() == [] for card in cards)
    frame = _frame()
    frame['board']['TOP'] = {'hand_count': 1}
    session.observe_frame(frame)
    top = session.observations.fuzzy_in(1, 'HAND')
    assert sum(card.count for card in top) == 1


def test_zone_and_deck_count_reconciliation():
    session = _session()
    session.world = SimpleNamespace(
        zones={('DRAW_PILE', None, None): list(range(40))}, commands=[])
    frame = _frame(zone_counts={'DISCARD_PILE': {'engine': 3, 'screen': 5}},
                   deck_count=38)
    session.observe_frame(frame)
    zones = {issue['zone']: issue
             for issue in session.observations.reconcile_issues}
    assert zones['DISCARD_PILE']['status'] == 'RECONCILE_PENDING'
    assert zones['DISCARD_PILE']['delta'] == 2
    summary = session.report()['observations']
    assert summary['deck_delta'] == 0
    assert len(session.world.zones[('DRAW_PILE', None, None)]) == 40
    # 屏幕牌堆减少 8 张：校准引擎张数，多出的进偏移池，不产生待对账。
    session.observe_frame(_frame(deck_count=30))
    summary = session.report()['observations']
    assert summary['deck_delta'] == 0
    assert len(session.world.zones[('DRAW_PILE', None, None)]) == 32
    assert len(session.world.zones[('DRAW_OFFSET', None, None)]) == 8


def test_report_exposes_observation_summary():
    session = _session()
    session.observe_frame(_frame())
    report = session.report()
    assert 'observations' in report
    summary = report['observations']
    assert summary['facts'] >= 2
    assert summary['unknown_hand_cards'] == 9


class _FakeWorld:
    def __init__(self, counts):
        self.counts = counts
        self.zones = {}

    def cards_in(self, pid, zone):
        return list(range(self.counts.get(pid, 0)))


def test_hand_counts_reconcile_against_engine_hands():
    session = _session()
    session.world = _FakeWorld({'P1': 1, 'P2': 3, 'P3': 4, 'P4': 5})
    frame = _frame(hand=[{'name': '杀'}, {'name': '闪'}, {'name': '桃'}],
                   hand_complete=True)
    session.observe_frame(frame)
    issues = {issue['zone']: issue
              for issue in session.observations.reconcile_issues}
    assert issues['HAND1']['delta'] == 1   # LEFT P1: screen 2, engine 1
    assert issues['HAND4']['delta'] == -2  # TOP P4: screen 3, engine 5
    assert issues['HAND_SELF']['delta'] == -1  # 屏 3 vs 引擎 4

def test_seat_numbers_set_turn_cycle_immediately():
    session = _session()
    session.cycle = None
    ok = session.apply_seat_numbers(
        {'SELF': 2, 'RIGHT': 3, 'TOP': 4, 'LEFT': 1})
    assert ok is True
    assert session.own_seat_number == 2
    # cycle 存画面槽位（SCREEN_PLAYERS 固定映射）：SELF=P3,RIGHT=P4,TOP=P1,LEFT=P2
    assert session.cycle == ['P3', 'P4', 'P1', 'P2']


def test_seat_numbers_reject_incomplete_or_duplicate():
    session = _session()
    session.cycle = ['SELF', 'RIGHT', 'TOP', 'LEFT']
    assert session.apply_seat_numbers(
        {'SELF': 2, 'RIGHT': 2, 'TOP': 4, 'LEFT': 1}) is False
    assert session.cycle == ['SELF', 'RIGHT', 'TOP', 'LEFT']

def test_public_log_skill_banner_and_rescue_prompt_facts():
    session = _session()
    frame = _frame()
    frame['situation']['settled_actions'] = [
        {'card': '杀', 'actor': 'LEFT', 'target': 'TOP', 'sequence': 1}]
    frame['situation']['skill_events'] = [
        {'event': 'SKILL_USE', 'skill': '武圣', 'actor': 'RIGHT',
         'status': 'CONFIRMED', 'sequence': 2}]
    frame['skill_banner'] = {'role': 'SELF', 'skills': [{'name': '马术'}]}
    frame['prompt'] = '吕布生命危急，需要1个桃'
    frame['board']['LEFT']['general_name'] = '吕布'
    session.observe_frame(frame)
    facts = session.observations.facts
    use = next(fact for fact in facts if fact.kind == 'use_card')
    assert use.actor_seat == 2 and use.target_seats == (1,)
    assert use.card == {'name': '杀'} and use.status == 'CONFIRMED'
    skills = [fact.skill for fact in facts if fact.kind == 'skill']
    assert '武圣' in skills and '马术' in skills
    rescue = [fact for fact in facts if fact.kind == 'respond']
    assert rescue and rescue[0].target_seats == (2,)
    summary = session.report()['observations']
    assert summary['use_facts'] == 1 and summary['skill_facts'] >= 2
    assert summary['targeted_facts'] >= 1

def test_seat_numbers_fill_single_missing_role():
    session = _session()
    session.own_seat_number = 1
    session.cycle = None
    ok = session.apply_seat_numbers(
        {'SELF': 1, 'TOP': 3, 'LEFT': 4})
    assert ok is True
    assert session.cycle == ['P3', 'P4', 'P1', 'P2']
    assert session.own_seat_number == 1

def test_target_hint_links_to_settled_use_fact():
    session = _session()
    frame = _frame()
    frame['situation']['settled_actions'] = [
        {'card': '杀', 'actor': 'LEFT', 'target': None, 'sequence': 1}]
    frame['target_hints'] = [{'target_seats': [4], 'confidence': 0.6,
                              'fact_id': 'hint-1'}]
    session.observe_frame(frame)
    use = next(fact for fact in session.observations.facts
               if fact.kind == 'use_card')
    assert use.actor_seat == 2
    assert use.target_seats == (4,)
    summary = session.report()['observations']
    assert summary['targeted_facts'] >= 1
