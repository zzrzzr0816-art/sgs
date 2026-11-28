"""§14 Belief Builder：Event Stream → belief_state（对手手牌的认知状态机）。

四种认知状态（§14）：
    CONFIRMED_CURRENT : 该牌当前确定仍在手（最近一次「展示/获得」之后，未发生任何可能改变手牌的事件）。
    SEEN_BEFORE       : 曾经见过，但之后该角色发生「可能改变手牌」的事件（摸牌/出牌/弃牌）→ 可能在，也可能不在。
    STALE             : 见过，但已跨越其自身回合（至少经历一次完整回合/多次变更）→ 可信度极低。
    UNKNOWN           : 无任何观测。

严格约束：
    - belief_state 只允许「基于可观察信息的估计」，禁止写入真实手牌（ground_truth）。
    - 从不把 SEEN_BEFORE / STALE 当作确定事实；只登记状态与依据行号。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .event_parser import Event

CONFIRMED = "CONFIRMED_CURRENT"
SEEN = "SEEN_BEFORE"
STALE = "STALE"
UNKNOWN = "UNKNOWN"

# 会「新增已知牌」的事件
_ACQUIRE = {"DRAW", "GAIN_FROM_DISCARD", "REVEAL_HAND"}
# 会「使手牌可能发生变化」的事件（触发降级）
_HAND_CHANGE = {"DRAW", "GAIN_FROM_DISCARD", "USE_CARD", "DISCARD_HAND"}


@dataclass
class BeliefEntry:
    card: dict
    status: str
    last_seen_line: int
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "card": self.card,
            "status": self.status,
            "last_seen_line": self.last_seen_line,
            "reason": self.reason,
        }


def _same(a: dict, b: dict) -> bool:
    return (a.get("name") == b.get("name") and a.get("suit") == b.get("suit")
            and a.get("rank") == b.get("rank"))


class BeliefBuilder:
    """按事件顺序推进「认知状态」；snapshot() 返回某决策点「之前」的 belief_state。"""

    def __init__(self, roster_hint: Optional[List[str]] = None) -> None:
        self.entries: Dict[str, List[BeliefEntry]] = {}
        self.notes: List[str] = []
        for pid in (roster_hint or []):
            self.entries.setdefault(pid, [])

    def _ensure(self, pid: str) -> List[BeliefEntry]:
        return self.entries.setdefault(pid, [])

    def _add(self, pid: str, card: dict, status: str, line_no: int, reason: str) -> None:
        lst = self._ensure(pid)
        for e in lst:
            if _same(e.card, card):
                e.status = status
                e.last_seen_line = line_no
                e.reason = reason
                return
        lst.append(BeliefEntry(card, status, line_no, reason))

    def _downgrade(self, pid: str, line_no: int, reason: str) -> None:
        for e in self._ensure(pid):
            if e.status == CONFIRMED:
                e.status = SEEN
                e.reason = reason
            elif e.status == SEEN:
                e.status = STALE
                e.reason = reason

    def apply(self, ev: Event) -> None:
        t, pl = ev.type, ev.payload
        if t == "TURN_START":
            # 该角色回合开始 → 即将（或已经）摸牌，其手牌认知整体降级
            self._downgrade(pl["player"], ev.line_no, "该角色回合开始，手牌已发生变化")
            return
        if t in _ACQUIRE:
            pid = pl.get("player")
            if not pid:
                return
            cards: List[dict] = []
            if pl.get("card"):
                cards = [pl["card"]]
            else:
                cards = list(pl.get("cards", []))
            revealed = t in ("REVEAL_HAND", "GAIN_FROM_DISCARD") or pl.get("revealed")
            for c in cards:
                self._add(pid, c, CONFIRMED if revealed else SEEN, ev.line_no,
                          {"REVEAL_HAND": "日志展示手牌 → 该时刻确定在手",
                           "GAIN_FROM_DISCARD": "从弃牌堆获得 → 确定在手",
                           "DRAW": "摸牌（明牌公开）→ 确定在手"}.get(t, "观测获得"))
            return
        if t == "DISCARD_HAND":
            pid = pl.get("player")
            if not pid:
                return
            for c in pl.get("cards", []):
                self.entries[pid] = [e for e in self._ensure(pid) if not _same(e.card, c)]
            return
        if t == "USE_CARD":
            pid = pl.get("player")
            if pid:
                # 使用牌可能来自手牌也可能来自装备区/转化；保守起见使认知降级，不删除（禁止猜测来源）
                self._downgrade(pid, ev.line_no, "该角色使用了牌，手牌可能变化（来源未声明）")
            return
        return

    def snapshot(self) -> dict:
        opponents: Dict[str, dict] = {}
        raw: Dict[str, List[dict]] = {}
        for pid, lst in self.entries.items():
            buckets = {CONFIRMED: [], SEEN: [], STALE: []}
            for e in lst:
                if e.status in buckets:
                    buckets[e.status].append(e.card)
            opponents[pid] = {
                "confirmed": buckets[CONFIRMED],
                "seen_before": buckets[SEEN],
                "stale": buckets[STALE],
                "known_count": len(lst),
                "status": "PARTIAL" if lst else "UNKNOWN",
            }
            raw[pid] = [e.to_dict() for e in lst]
        return {
            "opponent_hand_estimate": opponents,
            "entries": raw,
            "notes": list(self.notes),
            "completeness": "PARTIAL_OBSERVABLE_ONLY",
            "source": "belief_builder/0.1（仅基于可观察信息，禁止真实手牌）",
        }
