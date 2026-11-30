"""Reconciler：把识别帧（观察）合入规范化 WorldState，并给出变更与异常。

* 识别只提供“观察”（可能缺失/抖动），这里用确定性规则合并；
* 输出可序列化、可对比、可 checkpoint 的世界状态；
* 异常（手牌数不符/阶段冲突/座位未知）进入 anomalies，供决策层降级。
"""
from __future__ import annotations

from typing import Mapping

from .contracts_v2 import WorldState

ROLE_OFFSET = {'SELF': 0, 'RIGHT': 1, 'TOP': 2, 'LEFT': 3}
ROLE_SEAT_ORDER = ('SELF', 'RIGHT', 'TOP', 'LEFT')


def _role_to_seat(frame: Mapping, role: str, own_seat):
    labels = frame.get('seat_labels') or {}
    seat = (labels.get(role) or {}).get('seat')
    if seat:
        try:
            return int(seat)
        except (TypeError, ValueError):
            pass
    if role == 'SELF' and own_seat:
        return int(own_seat)
    if own_seat and role in ROLE_OFFSET:
        return (int(own_seat) - 1 + ROLE_OFFSET[role]) % 4 + 1
    return None


def _players_from_board(frame: Mapping, own_seat):
    players = {}
    for role, row in (frame.get('board') or {}).items():
        if not isinstance(row, dict):
            continue
        seat = _role_to_seat(frame, role, own_seat)
        if seat is None:
            continue
        equipment = row.get('equipment') or []
        equip_names = []
        for item in equipment if isinstance(equipment, (list, tuple)) else ():
            name = item.get('name') if isinstance(item, dict) else str(item)
            if name:
                equip_names.append(str(name))
        players[int(seat)] = {
            'role': role,
            'hp': row.get('hp'),
            'max_hp': row.get('max_hp'),
            'hand_count': row.get('hand_count'),
            'equipment': equip_names,
            'judge': row.get('judge_zone') or row.get('judge') or [],
            'alive': row.get('alive'),
            'general': row.get('general_name') or row.get('general_id'),
        }
    return players


def _phase_from_frame(frame: Mapping):
    situation = frame.get('situation') or {}
    phase = (situation.get('phase') or {})
    code = phase.get('code') if isinstance(phase, dict) else None
    if code:
        return str(code)
    stage = str(frame.get('stage') or '')
    mapping = {
        'PLAY': 'PLAY', 'DISCARD_SELECTION': 'DISCARD',
        'SELECT_TARGET': 'PLAY', 'SELECT_CARD': 'PLAY', 'PROMPT_PANEL': None,
        'SKILL_PROMPT': None, 'CARD_PICK': None, 'MULLIGAN': None,
    }
    return mapping.get(stage)


def _hand_from_frame(frame: Mapping):
    hand = []
    for card in (frame.get('hand') or ()):
        if not isinstance(card, dict):
            continue
        hand.append({key: card.get(key) for key in (
            'name', 'suit', 'rank', 'center', 'status', 'selected', 'playable')})
    return hand


def _controls_from_frame(frame: Mapping):
    rows = []
    for control in (frame.get('controls') or ()):
        if not isinstance(control, dict):
            continue
        rows.append({'label_zh': control.get('label_zh'),
                     'center': control.get('center'),
                     'enabled': control.get('enabled')})
    return rows


def observe(frame: Mapping, previous: WorldState | None = None) -> WorldState:
    """识别帧 -> 新 WorldState（确定性合并，无副作用）。"""
    frame = frame if isinstance(frame, Mapping) else {}
    own_seat = frame.get('own_seat')
    players = _players_from_board(frame, own_seat)
    hand = _hand_from_frame(frame)
    badge = frame.get('own_hand_count_badge')
    stage = frame.get('stage')
    phase = _phase_from_frame(frame)
    current_seat = None
    situation = frame.get('situation') or {}
    turn = situation.get('turn') if isinstance(situation, dict) else None
    if isinstance(turn, dict):
        current_seat = turn.get('seat')
    if current_seat is None:
        current_seat = frame.get('turn_seat') or frame.get('current_seat')
    state = WorldState(
        seq=(previous.seq if previous else 0),
        stage=stage,
        phase=phase,
        current_seat=current_seat if isinstance(current_seat, int) else None,
        own_seat=own_seat if isinstance(own_seat, int) else None,
        players=players,
        hand=hand,
        hand_complete=bool(frame.get('hand_complete')),
        hand_count_badge=badge if isinstance(badge, int) else None,
        controls=_controls_from_frame(frame),
        requested_response=[str(name) for name in (frame.get('requested_response') or ())],
        selectable_targets=list(frame.get('selectable_targets') or ()),
        selected_targets=list(frame.get('selected_targets') or ()),
        anomalies=list(frame.get('hand_anomalies') or ()),
    )
    # 异常检测（确定性、只报告不修改）
    if state.hand_complete and isinstance(badge, int) and badge != len(hand):
        state.anomalies.append(f'hand_count_mismatch badge={badge} cards={len(hand)}')
    if stage in ('PLAY', 'DISCARD_SELECTION') and phase is None:
        state.anomalies.append('phase_unknown_in_combat')
    if own_seat is None:
        state.anomalies.append('own_seat_unknown')
    if previous is not None:
        state.version = previous.version + 1
    return state


def reconciled(frame: Mapping, previous: WorldState | None = None) -> tuple[WorldState, list[str]]:
    state = observe(frame, previous)
    changes = state.diff(previous) if previous is not None else []
    return state, changes
