"""`ObservationFact.signature()` 的缓存契约测试。

签名必须：同一事实重复计算稳定；`target_seats` 被回填后必须变化（缓存不能过期失效）；
`ObservationLedger.record` 依靠签名合并同一事实，不能因为缓存产生重复条目。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sgs_core.state.observations import ObservationFact, ObservationLedger  # noqa: E402


def _fact(**extra):
    data = {'seq': 1, 'kind': 'use_card', 'actor_seat': 1,
            'card': {'name': '杀', 'suit': 'spade', 'rank': 7},
            'skill': None}
    data.update(extra)
    return ObservationFact(**data)


def test_signature_is_stable():
    fact = _fact()
    assert fact.signature() == fact.signature()
    assert len(fact.signature()) == 16


def test_signature_changes_when_targets_are_backfilled():
    fact = _fact()
    before = fact.signature()
    fact.target_seats = (2,)
    assert fact.signature() != before


def test_ledger_merges_same_signature_facts():
    ledger = ObservationLedger()
    first = ledger.record('use_card', actor_seat=1, card={'name': '杀'})
    second = ledger.record('use_card', actor_seat=1, card={'name': '杀'})
    assert first is second
    assert len(ledger.facts) == 1


def test_ledger_keeps_different_targets_apart():
    ledger = ObservationLedger()
    ledger.record('use_card', actor_seat=1, target_seats=(2,),
                  card={'name': '杀'})
    ledger.record('use_card', actor_seat=1, target_seats=(3,),
                  card={'name': '杀'})
    assert len(ledger.facts) == 2
