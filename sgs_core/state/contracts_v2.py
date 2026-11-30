"""规范化契约（钢板骨架）：Event / WorldState / Command / Verification。

设计原则：
* 世界状态显式化（可序列化、可对比、可校验）——识别只提交观察，不直接决定行为；
* 事件流有 seq/ack/状态（PROPOSED→CONFIRMED/UNKNOWN），影子引擎/决策层只消费已确认事件；
* 动作是 Command（意图），执行必须回传 Verification（闭环证据）。
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Mapping

SCHEMA = 'sgs-canonical/1'


def _digest(payload: Any) -> str:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


# ---------------------------------------------------------------- Event
EVENT_STATUS = ('PROPOSED', 'CONFIRMED', 'AMENDED', 'UNKNOWN')


@dataclass
class Event:
    seq: int
    kind: str
    at: float = field(default_factory=time.time)
    seat: int | None = None
    target_seats: tuple = ()
    card: dict | None = None
    skill: str | None = None
    evidence: dict = field(default_factory=dict)
    confidence: float = 1.0
    status: str = 'PROPOSED'
    source: str = 'RECOGNITION'

    def to_dict(self) -> dict:
        row = asdict(self)
        row['target_seats'] = list(self.target_seats)
        row['schema'] = SCHEMA
        return row

    @classmethod
    def from_dict(cls, row: Mapping) -> 'Event':
        data = dict(row or {})
        data.pop('schema', None)
        data['target_seats'] = tuple(data.get('target_seats') or ())
        return cls(**{k: data[k] for k in (
            'seq', 'kind', 'at', 'seat', 'target_seats', 'card', 'skill',
            'evidence', 'confidence', 'status', 'source') if k in data})

    def validate(self) -> list[str]:
        errors = []
        if self.kind not in EVENT_KINDS:
            errors.append(f'unknown event kind: {self.kind}')
        if self.status not in EVENT_STATUS:
            errors.append(f'bad status: {self.status}')
        if self.seat is not None and not 1 <= int(self.seat) <= 8:
            errors.append(f'bad seat: {self.seat}')
        if not 0.0 <= float(self.confidence) <= 1.0:
            errors.append('confidence out of range')
        return errors


EVENT_KINDS = {
    'turn_start', 'turn_end', 'phase', 'draw', 'use_card', 'respond',
    'skill', 'judge', 'damage', 'heal', 'discard', 'equip', 'lose_hand',
    'gain_hand', 'death', 'game_start', 'game_end', 'other',
}


# ---------------------------------------------------------------- WorldState
@dataclass
class WorldState:
    seq: int = 0
    at: float = field(default_factory=time.time)
    stage: str | None = None
    phase: str | None = None
    current_seat: int | None = None
    own_seat: int | None = None
    players: dict = field(default_factory=dict)   # seat -> {hp,max_hp,hand_count,equipment,alive,general}
    hand: list = field(default_factory=list)      # [{name,suit,rank,center,status,selected,playable}]
    hand_complete: bool = False
    hand_count_badge: int | None = None
    controls: list = field(default_factory=list)  # [{label_zh,center,enabled}]
    requested_response: list = field(default_factory=list)
    selectable_targets: list = field(default_factory=list)
    selected_targets: list = field(default_factory=list)
    anomalies: list = field(default_factory=list)
    version: int = 1

    def to_dict(self) -> dict:
        row = asdict(self)
        row['schema'] = SCHEMA
        return row

    @classmethod
    def from_dict(cls, row: Mapping) -> 'WorldState':
        data = dict(row or {})
        data.pop('schema', None)
        fields = {k: data[k] for k in (
            'seq', 'at', 'stage', 'phase', 'current_seat', 'own_seat', 'players',
            'hand', 'hand_complete', 'hand_count_badge', 'controls',
            'requested_response', 'selectable_targets', 'selected_targets',
            'anomalies', 'version') if k in data}
        return cls(**fields)

    def digest(self) -> str:
        payload = self.to_dict()
        payload.pop('at', None)
        payload.pop('seq', None)
        return _digest(payload)

    def diff(self, other: 'WorldState') -> list[str]:
        changes = []
        for key in ('stage', 'phase', 'current_seat', 'own_seat', 'hand_complete',
                    'hand_count_badge'):
            if getattr(self, key) != getattr(other, key):
                changes.append(f'{key}: {getattr(self, key)} -> {getattr(other, key)}')
        if len(self.hand) != len(other.hand):
            changes.append(f'hand_count: {len(self.hand)} -> {len(other.hand)}')
        if self.players != other.players:
            changed = [seat for seat in set(self.players) | set(other.players)
                       if self.players.get(seat) != other.players.get(seat)]
            if changed:
                changes.append(f'players: {changed}')
        return changes


# ---------------------------------------------------------------- Command
COMMAND_KINDS = {'USE_CARD', 'RESPOND', 'USE_SKILL', 'SKILL_SELECT', 'CONVERT',
                 'DISCARD', 'PICK_CARD', 'CONFIRM', 'CANCEL', 'END_PHASE', 'PASS'}


@dataclass
class Command:
    command_id: str
    kind: str
    source: str = 'SIMPLE'          # SIMPLE / AI / WORLD / MANUAL
    card: dict | None = None
    cards: list = field(default_factory=list)
    targets: list = field(default_factory=list)
    skill: str | None = None
    expected_delta: dict = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        row = asdict(self)
        row['schema'] = SCHEMA
        return row

    def validate(self) -> list[str]:
        errors = []
        if self.kind not in COMMAND_KINDS:
            errors.append(f'unknown command kind: {self.kind}')
        if self.kind in ('USE_CARD', 'RESPOND') and not self.card:
            errors.append('card required')
        if self.kind == 'USE_SKILL' and not self.skill:
            errors.append('skill required')
        return errors


# ---------------------------------------------------------------- Verification
@dataclass
class Verification:
    command_id: str
    ok: bool = False
    reason: str | None = None
    visual_changed: bool | None = None
    hand_delta: int | None = None
    stage_after: str | None = None
    details: dict = field(default_factory=dict)
    at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        row = asdict(self)
        row['schema'] = SCHEMA
        return row
