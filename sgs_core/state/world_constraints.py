"""World-model constraints that correct screen recognition instead of trusting it.

This module is a *pure* evaluation layer.  It never fills a value, never mutates
the stable snapshot, the clue ledger or the formal GameWorld.  For every rule it
returns one verdict:

* ``PASS``     — the observation is consistent with the world model;
* ``DEGRADE``  — the observation cannot be verified; the field must fall back to
  ``UNKNOWN``/``CANDIDATE`` (blocked for world writes and decisions), the reason
  and the evidence frames are reported;
* ``CONFLICT`` — the observation contradicts the world model (card pool, bounds,
  identity, turn order); the field is blocked and the caller must report DESYNC.

Derived values (skill allowances, ambiguous identity candidates, unexplained
deltas) only ever go to ``hypotheses``: they are explicitly unknown and are
never fed into ``legal_actions``.

The public entry point is :func:`evaluate`::

    report = evaluate(stable_snapshot, events=events, flow=card_flow,
                      world=world_session.world, seat_map=world_session.seat_map,
                      previous=previous_snapshot, own_seat='P3',
                      turn_order=world_session.cycle)

and the six rule functions (``check_pool``, ``check_hp``, ``check_zones``,
``check_hand_counts``, ``check_turn_phase``, ``check_identity``) are reusable on
their own.  All functions are offline: they only read repository data files
(``卡牌数据/golden_2v2.json``, ``武将建模/运行角色索引.json``,
``世界模型/card_models.py``) and the objects passed in.
"""
from __future__ import annotations
from sgs_core.paths import PROJECT_ROOT  # noqa: E402

import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

ROOT = PROJECT_ROOT
CATALOG = ROOT / '卡牌数据' / 'golden_2v2.json'
ROSTER = ROOT / '武将建模' / '运行角色索引.json'

SCHEMA = 'screen-world-constraints/1.0'
PASS = 'PASS'
DEGRADE = 'DEGRADE'
CONFLICT = 'CONFLICT'
_STATUS_ORDER = {PASS: 0, DEGRADE: 1, CONFLICT: 2}

# Screen seat role -> stable-state player slot (same table as
# 屏幕桥接/turn_context.SCREEN_PLAYERS; duplicated here to stay dependency-free).
SCREEN_ROLE_PID = {'TOP': 'P1', 'LEFT': 'P2', 'SELF': 'P3', 'RIGHT': 'P4'}
PLAYER_SLOTS = ('P1', 'P2', 'P3', 'P4')
EQUIP_CATEGORIES = ('武器', '防具', '坐骑（-1）', '坐骑（+1）')
CATEGORY_SLOT = {'武器': 'weapon', '防具': 'armor',
                 '坐骑（-1）': 'offensive_mount', '坐骑（+1）': 'defensive_mount'}
PHASES = ('PREPARE', 'JUDGE', 'DRAW', 'PLAY', 'DISCARD', 'FINISH')
WINDOWS = frozenset({'PHASE_ACTIVE_WINDOW', 'DYING_RESPONSE'})
# A concealed/delayed skill may skip PLAY or DRAW; without the judgment result
# the skip is only suspicious, never a contradiction.
SKIPPABLE_PHASES = frozenset({'DRAW', 'PLAY'})
RULE_A = 'A_POOL_CONSERVATION'
RULE_B = 'B_HP_CONSISTENCY'
RULE_C = 'C_ZONE_UNIQUENESS'
RULE_D = 'D_HAND_CONSERVATION'
RULE_E = 'E_TURN_PHASE_ORDER'
RULE_F = 'F_IDENTITY_SKILL'


# --------------------------------------------------------------------------- #
# data files (offline, read-only)
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def card_pool():
    """``(face -> capacity, uid set, total)`` from the golden 2v2 catalog."""
    try:
        data = json.loads(CATALOG.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}, frozenset(), None
    capacities = Counter()
    uids = set()
    for copy in data.get('copies') or ():
        face = (copy.get('printed_name'), copy.get('printed_suit'),
                copy.get('printed_rank'))
        if not face[0]:
            continue
        capacities[face] += 1
        uids.add(copy.get('catalog_copy_id'))
    return dict(capacities), frozenset(uids), data.get('total_cards')


@lru_cache(maxsize=1)
def roster_templates():
    """``{template_id: display_root}``; empty when the roster is unavailable."""
    try:
        data = json.loads(ROSTER.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    result = {}
    for row in data.get('characters') or ():
        template = row.get('template_id')
        if not template:
            continue
        result[template] = name_root(template)
    return result


def _template_name(template):
    return str(template).split('/')[-1].strip()


def name_root(template):
    """Character name without the 标/界/神/谋/华/虎/名/主/火/风... prefix.

    ``神话/火/卧龙诸葛`` and ``界限/火界/界卧龙诸葛`` share the root
    ``卧龙诸葛``; that is exactly the 界/标 confusion this layer must expose.
    """
    name = _template_name(template)
    for prefix in ('界限', '界', '神话', '神', '谋', '标', '华', '虎', '名',
                   '主', '火', '风', '林', '山', '阴', '雷', 'sp', 'SP'):
        if name.startswith(prefix) and len(name) > len(prefix):
            name = name[len(prefix):]
            break
    return name


@lru_cache(maxsize=1)
def ambiguous_identities():
    """``root -> [template...]`` for roots that map to several templates."""
    groups = {}
    for template, root in roster_templates().items():
        groups.setdefault(root, []).append(template)
    return {root: sorted(templates) for root, templates in groups.items()
            if len(templates) > 1}


@lru_cache(maxsize=1)
def _card_rule(name):
    try:
        from 世界模型.card_models import rule_for
        return rule_for(name)
    except (KeyError, ValueError, TypeError, ImportError):
        return None


# --------------------------------------------------------------------------- #
# duck-typed accessors: stable snapshot / flow / world
# --------------------------------------------------------------------------- #
def _attr(obj, name, default=None):
    return getattr(obj, name, default)


def _fact(slot, name):
    fields = _attr(slot, 'fields') or {}
    try:
        return fields.get(name)
    except AttributeError:
        return None


def _is_confirmed(fact):
    return fact is not None and getattr(fact, 'status', None) == 'CONFIRMED'


def _fact_value(slot, name):
    fact = _fact(slot, name)
    return fact.value if _is_confirmed(fact) else None


def _fact_frames(slot, name):
    fact = _fact(slot, name)
    evidence = _attr(fact, 'evidence', None) if fact is not None else None
    frames = getattr(evidence, 'frame_ids', None)
    if not frames and isinstance(evidence, dict):
        frames = evidence.get('frame_ids')
    return [str(value) for value in (frames or ())]


def _slot(snapshot, seat):
    slots = _attr(snapshot, 'slots', None) or {}
    try:
        return slots.get(seat)
    except AttributeError:
        return None


def _context(snapshot, name):
    context = _attr(snapshot, 'context', None) or {}
    try:
        row = context.get(name) or {}
    except AttributeError:
        return None, None
    if isinstance(row, dict):
        return row.get('status'), row.get('value')
    return _attr(row, 'status'), _attr(row, 'value')


def _context_frames(snapshot, name):
    context = _attr(snapshot, 'context', None) or {}
    try:
        row = context.get(name) or {}
    except AttributeError:
        return []
    evidence = row.get('evidence') if isinstance(row, dict) else getattr(row, 'evidence', None)
    frames = getattr(evidence, 'frame_ids', None)
    if not frames and isinstance(evidence, dict):
        frames = evidence.get('frame_ids')
    return [str(value) for value in (frames or ())]


def _snapshot_frames(snapshot):
    frame = _attr(snapshot, 'frame_id', None)
    return [str(frame)] if frame else []


def _seat_evidence(snapshot, seat, name):
    frames = _fact_frames(_slot(snapshot, seat), name)
    return frames or _snapshot_frames(snapshot)


def _verdict(rule_id, status, subject, *, seat=None, field=None, evidence=(),
             detail='', degraded_to=None, hypothesis=None):
    return {'rule_id': rule_id, 'status': status, 'subject': subject,
            'seat': seat, 'field': field,
            'evidence': [str(value) for value in evidence],
            'detail': str(detail or ''),
            'degraded_to': degraded_to,
            'world_write': False,
            'hypothesis': hypothesis}


def _flow_entries(flow):
    entries = _attr(flow, 'entries', None)
    if isinstance(entries, dict):
        return entries.values()
    return entries or ()


def _flow_face(entry):
    return (entry.get('name'), entry.get('suit'), entry.get('rank'))


def _flow_state(entry):
    return str(entry.get('state') or 'UNKNOWN').upper()


def _flow_zone(entry):
    return str(entry.get('zone') or 'UNKNOWN').upper()


def _flow_frames(snapshot, entry):
    frame = _attr(snapshot, 'frame_id', None)
    seen = entry.get('seen_frame')
    if frame and seen is not None:
        return [f'{frame}#{seen}']
    return _snapshot_frames(snapshot)


def _seat_for_owner(owner):
    """Accept either a screen role or an already-normalised P slot."""
    if owner in PLAYER_SLOTS:
        return owner
    return SCREEN_ROLE_PID.get(owner)


# --------------------------------------------------------------------------- #
# a. card pool conservation
# --------------------------------------------------------------------------- #
def check_pool(snapshot, flow=None, world=None):
    capacities, pool_uids, total = card_pool()
    verdicts = []
    if not capacities:
        return [_verdict(RULE_A, DEGRADE, 'card_pool', detail='卡牌目录不可用，无法校验牌池',
                         degraded_to='UNKNOWN')]
    bound = Counter()
    evidence = {}
    for entry in _flow_entries(flow):
        uid = entry.get('uid')
        if uid not in pool_uids:
            # virtual / unknown slots occupy no physical copy
            continue
        if _flow_zone(entry) == 'DRAW' or _flow_state(entry) == 'DECK':
            continue
        if _flow_state(entry) == 'PENDING' or _flow_zone(entry) == 'PENDING':
            # Destination unknown: the card is explicitly not counted as placed
            # (it stays in the world PROCESSING pile for conservation only).
            continue
        face = _flow_face(entry)
        if not face[0]:
            continue
        bound[face] += 1
        evidence.setdefault(face, []).extend(_flow_frames(snapshot, entry))
    for face, count in sorted(bound.items()):
        capacity = capacities.get(face, 0)
        frames = tuple(dict.fromkeys(evidence.get(face) or ()))
        if capacity == 0:
            verdicts.append(_verdict(
                RULE_A, CONFLICT, f'face:{face}', evidence=frames,
                detail=f'牌面 {face} 不在 160 张牌池内',
                degraded_to='UNKNOWN'))
        elif count > capacity:
            verdicts.append(_verdict(
                RULE_A, CONFLICT, f'face:{face}', evidence=frames,
                detail=f'牌面 {face} 已绑定 {count} 张 > 牌池容量 {capacity}',
                degraded_to='UNKNOWN'))
    for row in _attr(snapshot, 'card_constraints', None) or ():
        if isinstance(row, dict) and row.get('status') == 'CONTRADICTION':
            verdicts.append(_verdict(
                RULE_A, CONFLICT, f"face:{row.get('face')}",
                evidence=_snapshot_frames(snapshot),
                detail=f"稳定层牌池矛盾：{row.get('face')}",
                degraded_to='UNKNOWN'))
    if world is not None:
        cards = _attr(world, 'cards', None)
        zones = _attr(world, 'zones', None)
        if isinstance(cards, dict) and isinstance(zones, dict):
            located = [uid for uids in zones.values() for uid in uids]
            if len(located) != len(set(located)):
                verdicts.append(_verdict(
                    RULE_A, CONFLICT, 'world_zones',
                    evidence=_snapshot_frames(snapshot),
                    detail='同一实体牌 uid 出现在多个区域', degraded_to='UNKNOWN'))
            elif set(located) != set(cards):
                missing = sorted(set(cards) - set(located))[:6]
                verdicts.append(_verdict(
                    RULE_A, CONFLICT, 'world_zones',
                    evidence=_snapshot_frames(snapshot),
                    detail=f'实体牌未定位（示例 {missing}）', degraded_to='UNKNOWN'))
            elif total is not None and len(cards) != total:
                verdicts.append(_verdict(
                    RULE_A, CONFLICT, 'world_size',
                    evidence=_snapshot_frames(snapshot),
                    detail=f'世界牌数 {len(cards)} != 牌池 {total}', degraded_to='UNKNOWN'))
    return verdicts


# --------------------------------------------------------------------------- #
# b. hp / damage consistency
# --------------------------------------------------------------------------- #
_DAMAGE_EVENT_TYPES = frozenset({
    'DAMAGE', 'HP_CHANGE', 'LOSE_HP', 'RECOVER', 'HEAL', 'HP_LOST', 'HP_RECOVER'})
_MAX_UNEXPLAINED_HP = 2


def _hp_change_events(events):
    rows = []
    for event in events or ():
        event_type = str(_attr(event, 'event_type', '') or '').upper()
        fields = _attr(event, 'fields', None) or {}
        if event_type not in _DAMAGE_EVENT_TYPES:
            continue
        actor = _attr(event, 'actor', None)
        amount = fields.get('amount')
        if amount is None:
            amount = fields.get('hp_delta')
        if amount is None:
            before = fields.get('hp_before')
            after = fields.get('hp_after')
            if isinstance(before, int) and isinstance(after, int):
                amount = after - before
        if isinstance(amount, int):
            rows.append((actor, amount, _attr(event, 'evidence', None)))
    return rows


def check_hp(snapshot, events=(), previous=None):
    verdicts = []
    explained = _hp_change_events(events)
    for seat in PLAYER_SLOTS:
        slot = _slot(snapshot, seat)
        if slot is None:
            continue
        hp_fact = _fact(slot, 'hp')
        if hp_fact is not None and getattr(hp_fact, 'status', None) == 'CONFLICT':
            verdicts.append(_verdict(RULE_B, CONFLICT, f'{seat}.hp',
                                     seat=seat, field='hp',
                                     evidence=_seat_evidence(snapshot, seat, 'hp'),
                                     detail='稳定层读数冲突', degraded_to='UNKNOWN'))
            continue
        hp = _fact_value(slot, 'hp')
        maximum = _fact_value(slot, 'max_hp')
        if hp is None:
            continue
        frames = _seat_evidence(snapshot, seat, 'hp')
        if maximum is not None and (hp < 0 or hp > maximum):
            verdicts.append(_verdict(
                RULE_B, CONFLICT, f'{seat}.hp', seat=seat, field='hp',
                evidence=frames, detail=f'体力 {hp} 越过 [0,{maximum}]',
                degraded_to='UNKNOWN'))
            continue
        previous_hp = _fact_value(_slot(previous, seat) if previous is not None else None,
                                  'hp')
        if previous_hp is None:
            continue
        delta = hp - previous_hp
        if delta == 0:
            continue
        matching = [amount for actor, amount, _ in explained
                    if actor in (None, seat)]
        if matching:
            if delta not in matching:
                verdicts.append(_verdict(
                    RULE_B, CONFLICT, f'{seat}.hp', seat=seat, field='hp',
                    evidence=frames,
                    detail=f'体力变化 {delta} 与规则事件 {matching} 不一致',
                    degraded_to='UNKNOWN'))
            continue
        if abs(delta) > _MAX_UNEXPLAINED_HP:
            verdicts.append(_verdict(
                RULE_B, DEGRADE, f'{seat}.hp', seat=seat, field='hp',
                evidence=frames,
                detail=f'单次体力变化 {delta} 无伤害/回复事件解释，降为待确认',
                degraded_to='CANDIDATE',
                hypothesis={'kind': 'UNEXPLAINED_HP_DELTA', 'delta': delta,
                            'cause': 'UNKNOWN'}))
        else:
            verdicts.append(_verdict(
                RULE_B, PASS, f'{seat}.hp', seat=seat, field='hp',
                evidence=frames, detail=f'体力变化 {delta} 幅度合理，原因未明',
                hypothesis={'kind': 'HP_CAUSE_UNKNOWN', 'delta': delta}))
    return verdicts


# --------------------------------------------------------------------------- #
# c. equipment / judge zone uniqueness and legal card types
# --------------------------------------------------------------------------- #
def check_zones(snapshot, world=None, seat_map=None):
    verdicts = []
    for seat in PLAYER_SLOTS:
        slot = _slot(snapshot, seat)
        if slot is None:
            continue
        equipment = _fact_value(slot, 'equipment')
        if isinstance(equipment, (list, tuple)):
            slots = Counter()
            for row in equipment:
                if not isinstance(row, dict) or not row.get('name'):
                    continue
                rule = _card_rule(row['name'])
                category = (rule or {}).get('category')
                if category not in EQUIP_CATEGORIES:
                    verdicts.append(_verdict(
                        RULE_C, CONFLICT, f'{seat}.equipment', seat=seat,
                        field='equipment',
                        evidence=_seat_evidence(snapshot, seat, 'equipment'),
                        detail=f"{row['name']} 不是可装备牌型",
                        degraded_to='UNKNOWN'))
                    continue
                slot_name = row.get('slot') or CATEGORY_SLOT.get(category)
                if not slot_name:
                    verdicts.append(_verdict(
                        RULE_C, DEGRADE, f'{seat}.equipment', seat=seat,
                        field='equipment',
                        evidence=_seat_evidence(snapshot, seat, 'equipment'),
                        detail=f"{row['name']} 装备槽未知", degraded_to='CANDIDATE',
                        hypothesis={'kind': 'EQUIPMENT_SLOT_UNKNOWN'}))
                    continue
                slots[slot_name] += 1
            for slot_name, count in slots.items():
                if count > 1:
                    verdicts.append(_verdict(
                        RULE_C, CONFLICT, f'{seat}.equipment', seat=seat,
                        field='equipment',
                        evidence=_seat_evidence(snapshot, seat, 'equipment'),
                        detail=f'槽位 {slot_name} 同时装备 {count} 张',
                        degraded_to='UNKNOWN'))
        judge = _fact_value(slot, 'judge_zone')
        if isinstance(judge, (list, tuple)):
            names = Counter(row.get('name') for row in judge
                            if isinstance(row, dict) and row.get('name'))
            for name, count in names.items():
                rule = _card_rule(name) or {}
                delayed = bool(rule.get('delayed')) or any(
                    effect.get('to') == 'TARGET_JUDGE'
                    for effect in rule.get('effects') or ())
                if not delayed:
                    verdicts.append(_verdict(
                        RULE_C, CONFLICT, f'{seat}.judge_zone', seat=seat,
                        field='judge_zone',
                        evidence=_seat_evidence(snapshot, seat, 'judge_zone'),
                        detail=f'{name} 不是延时锦囊', degraded_to='UNKNOWN'))
                if count > 1:
                    verdicts.append(_verdict(
                        RULE_C, CONFLICT, f'{seat}.judge_zone', seat=seat,
                        field='judge_zone',
                        evidence=_seat_evidence(snapshot, seat, 'judge_zone'),
                        detail=f'判定区同名牌 {name} 出现 {count} 次',
                        degraded_to='UNKNOWN'))
            for row in judge:
                if isinstance(row, dict) and not row.get('name'):
                    verdicts.append(_verdict(
                        RULE_C, DEGRADE, f'{seat}.judge_zone', seat=seat,
                        field='judge_zone',
                        evidence=_seat_evidence(snapshot, seat, 'judge_zone'),
                        detail='判定区存在未识别条目', degraded_to='CANDIDATE',
                        hypothesis={'kind': 'UNKNOWN_JUDGE_ITEM'}))
    equipment_slots = None
    if world is not None:
        equipment_slots = {}
        for pid, player in (_attr(world, 'players', None) or {}).items():
            slots = _attr(player, 'equipment_slots', None)
            if isinstance(slots, dict):
                equipment_slots[pid] = slots
    if equipment_slots:
        for pid, slots in equipment_slots.items():
            if not isinstance(slots, dict):
                continue
            if len(set(slots.values())) != len(slots):
                verdicts.append(_verdict(
                    RULE_C, CONFLICT, f'world.{pid}.equipment_slots',
                    evidence=_snapshot_frames(snapshot),
                    detail='世界装备槽复用了同一实体牌', degraded_to='UNKNOWN'))
            for slot_name, uid in slots.items():
                if slot_name not in CATEGORY_SLOT.values():
                    verdicts.append(_verdict(
                        RULE_C, DEGRADE, f'world.{pid}.equipment_slots',
                        evidence=_snapshot_frames(snapshot),
                        detail=f'未知装备槽 {slot_name}', degraded_to='CANDIDATE',
                        hypothesis={'kind': 'EQUIPMENT_SLOT_UNKNOWN'}))
    return verdicts


# --------------------------------------------------------------------------- #
# d. hand count conservation
# --------------------------------------------------------------------------- #
_MAX_UNEXPLAINED_HAND = 2


def _own_flow(flow, own_seat):
    if flow is None:
        return []
    rows = []
    own_pid = SCREEN_ROLE_PID.get('SELF', 'P3')
    for entry in _flow_entries(flow):
        owner = _seat_for_owner(entry.get('owner'))
        if owner in (own_seat, own_pid, 'SELF') and _flow_zone(entry) == 'HAND':
            rows.append(entry)
    return rows


def check_hand_counts(snapshot, flow=None, previous=None, own_seat='P3',
                      allowances=None):
    allowances = allowances or {}
    verdicts = []
    own_slot = _slot(snapshot, own_seat)
    if own_slot is not None:
        hand = _fact_value(own_slot, 'hand')
        count = _fact_value(own_slot, 'hand_count')
        frames = _seat_evidence(snapshot, own_seat, 'hand_count')
        if isinstance(hand, (list, tuple)) and isinstance(count, int):
            if len(hand) > count:
                verdicts.append(_verdict(
                    RULE_D, CONFLICT, f'{own_seat}.hand_count', seat=own_seat,
                    field='hand_count', evidence=frames,
                    detail=f'已确认手牌 {len(hand)} 张 > 标记张数 {count}',
                    degraded_to='UNKNOWN'))
            elif len(hand) < count:
                verdicts.append(_verdict(
                    RULE_D, PASS, f'{own_seat}.hand_count', seat=own_seat,
                    field='hand_count', evidence=frames,
                    detail=f'仍有 {count - len(hand)} 张无牌面手牌（不当作已知）',
                    hypothesis={'kind': 'UNKNOWN_CARD_SLOTS',
                                'count': count - len(hand)}))
        rows = _own_flow(flow, own_seat)
        if rows and isinstance(count, int):
            known = [entry for entry in rows if _flow_state(entry) in ('CONFIRMED', 'RETAINED')]
            pending = [entry for entry in rows if _flow_state(entry) == 'PENDING']
            if len(known) > count:
                verdicts.append(_verdict(
                    RULE_D, CONFLICT, f'{own_seat}.hand_count', seat=own_seat,
                    field='hand_count', evidence=frames,
                    detail=f'台账已知手牌 {len(known)} 张 > 标记张数 {count}',
                    degraded_to='UNKNOWN'))
            if pending:
                verdicts.append(_verdict(
                    RULE_D, PASS, f'{own_seat}.hand', seat=own_seat, field='hand',
                    evidence=frames,
                    detail=f'{len(pending)} 张牌去向待确认（不参与已知手牌）',
                    hypothesis={'kind': 'PENDING_DESTINATION',
                                'count': len(pending)}))
    for seat in PLAYER_SLOTS:
        if seat == own_seat:
            continue
        slot = _slot(snapshot, seat)
        if slot is None:
            continue
        count = _fact_value(slot, 'hand_count')
        if count is None:
            continue
        frames = _seat_evidence(snapshot, seat, 'hand_count')
        previous_count = _fact_value(
            _slot(previous, seat) if previous is not None else None, 'hand_count')
        if previous_count is None:
            verdicts.append(_verdict(
                RULE_D, PASS, f'{seat}.hand_count', seat=seat, field='hand_count',
                evidence=frames, detail='隐藏手牌只保留张数',
                hypothesis={'kind': 'HIDDEN_HAND_COUNT_ONLY'}))
            continue
        delta = count - previous_count
        if delta == 0:
            continue
        ph_status, phase = _context(snapshot, 'phase')
        turn_status, actor = _context(snapshot, 'turn')
        turn_confirmed = turn_status == 'CONFIRMED' and actor == seat
        phase_confirmed = ph_status == 'CONFIRMED' and turn_confirmed
        bonus = int((allowances.get(seat) or {}).get('draw_bonus') or 0)
        if delta > 0:
            draw_limit = 2 + bonus
            if phase_confirmed and phase == 'DRAW':
                if delta > draw_limit:
                    verdicts.append(_verdict(
                        RULE_D, DEGRADE, f'{seat}.hand_count', seat=seat,
                        field='hand_count', evidence=frames,
                        detail=f'摸牌阶段 +{delta} 超过上限 {draw_limit}',
                        degraded_to='CANDIDATE',
                        hypothesis={'kind': 'HAND_DELTA_UNEXPLAINED', 'delta': delta,
                                    'phase': phase, 'limit': draw_limit}))
                else:
                    verdicts.append(_verdict(
                        RULE_D, PASS, f'{seat}.hand_count', seat=seat,
                        field='hand_count', evidence=frames,
                        detail=f'摸牌阶段 +{delta} 由摸牌解释'))
            elif delta <= _MAX_UNEXPLAINED_HAND:
                verdicts.append(_verdict(
                    RULE_D, PASS, f'{seat}.hand_count', seat=seat,
                    field='hand_count', evidence=frames,
                    detail=f'手牌 +{delta} 未直接观察来源',
                    hypothesis={'kind': 'HAND_GAIN_UNOBSERVED', 'delta': delta}))
            else:
                verdicts.append(_verdict(
                    RULE_D, DEGRADE, f'{seat}.hand_count', seat=seat,
                    field='hand_count', evidence=frames,
                    detail=f'手牌 +{delta} 无摸牌/技能证据',
                    degraded_to='CANDIDATE',
                    hypothesis={'kind': 'HAND_DELTA_UNEXPLAINED', 'delta': delta}))
        else:
            if phase_confirmed and phase == 'DISCARD':
                verdicts.append(_verdict(
                    RULE_D, PASS, f'{seat}.hand_count', seat=seat,
                    field='hand_count', evidence=frames,
                    detail=f'弃牌阶段 {delta} 张由弃牌解释'))
            elif -delta <= _MAX_UNEXPLAINED_HAND:
                verdicts.append(_verdict(
                    RULE_D, PASS, f'{seat}.hand_count', seat=seat,
                    field='hand_count', evidence=frames,
                    detail=f'手牌 {delta} 未直接观察用途',
                    hypothesis={'kind': 'HAND_USE_UNOBSERVED', 'delta': delta}))
            else:
                verdicts.append(_verdict(
                    RULE_D, DEGRADE, f'{seat}.hand_count', seat=seat,
                    field='hand_count', evidence=frames,
                    detail=f'手牌 {delta} 无用牌/弃牌证据',
                    degraded_to='CANDIDATE',
                    hypothesis={'kind': 'HAND_DELTA_UNEXPLAINED', 'delta': delta}))
    return verdicts


# --------------------------------------------------------------------------- #
# e. turn / phase / actor legal transitions
# --------------------------------------------------------------------------- #
RING = ('P1', 'P4', 'P3', 'P2')


def _adjacent_in_ring(previous, current, turn_order=None):
    order = tuple(turn_order or ())
    if len(order) == 4 and set(order) == set(PLAYER_SLOTS):
        index = order.index(previous)
        return order[(index + 1) % 4] == current
    if previous in RING and current in RING:
        index = RING.index(previous)
        return RING[(index + 1) % 4] == current or RING[(index - 1) % 4] == current
    return False


def check_turn_phase(snapshot, previous=None, turn_order=None):
    verdicts = []
    for name in ('turn', 'phase', 'window'):
        status, value = _context(snapshot, name)
        if status == 'CONFLICT':
            verdicts.append(_verdict(
                RULE_E, CONFLICT, name, field=name,
                evidence=_context_frames(snapshot, name),
                detail=f'稳定层 {name} 读数冲突', degraded_to='UNKNOWN'))
    turn_status, actor = _context(snapshot, 'turn')
    phase_status, phase = _context(snapshot, 'phase')
    window_status, window = _context(snapshot, 'window')
    if turn_status == 'CONFIRMED' and actor is not None and actor not in PLAYER_SLOTS:
        verdicts.append(_verdict(
            RULE_E, CONFLICT, 'turn', field='turn',
            evidence=_context_frames(snapshot, 'turn'),
            detail=f'行动者 {actor} 不在四个席位内', degraded_to='UNKNOWN'))
    if phase_status == 'CONFIRMED' and phase is not None and phase not in PHASES:
        verdicts.append(_verdict(
            RULE_E, CONFLICT, 'phase', field='phase',
            evidence=_context_frames(snapshot, 'phase'),
            detail=f'阶段 {phase} 不在标准阶段表', degraded_to='UNKNOWN'))
    if window_status == 'CONFIRMED' and window is not None and window not in WINDOWS:
        verdicts.append(_verdict(
            RULE_E, CONFLICT, 'window', field='window',
            evidence=_context_frames(snapshot, 'window'),
            detail=f'窗口 {window} 不在标准窗口表', degraded_to='UNKNOWN'))
    if previous is not None:
        previous_turn_status, previous_actor = _context(previous, 'turn')
        previous_phase_status, previous_phase = _context(previous, 'phase')
        turn_changed = (turn_status == 'CONFIRMED'
                        and previous_turn_status == 'CONFIRMED'
                        and actor != previous_actor)
        if turn_changed and previous_actor in PLAYER_SLOTS and actor in PLAYER_SLOTS:
            if not _adjacent_in_ring(previous_actor, actor, turn_order):
                verdicts.append(_verdict(
                    RULE_E, CONFLICT, 'turn', field='turn',
                    evidence=_context_frames(snapshot, 'turn'),
                    detail=f'行动者 {previous_actor}→{actor} 不是合法相邻转移',
                    degraded_to='UNKNOWN'))
        same_turn = (turn_status == 'CONFIRMED'
                     and previous_turn_status == 'CONFIRMED'
                     and actor == previous_actor and not turn_changed)
        if same_turn and phase_status == 'CONFIRMED' and previous_phase_status == 'CONFIRMED':
            if phase in PHASES and previous_phase in PHASES:
                old_index = PHASES.index(previous_phase)
                new_index = PHASES.index(phase)
                frames = _context_frames(snapshot, 'phase')
                if new_index < old_index:
                    verdicts.append(_verdict(
                        RULE_E, CONFLICT, 'phase', field='phase', evidence=frames,
                        detail=f'同一回合阶段回退 {previous_phase}→{phase}',
                        degraded_to='UNKNOWN'))
                elif new_index - old_index > 1:
                    skipped = PHASES[old_index + 1:new_index]
                    if set(skipped) <= SKIPPABLE_PHASES:
                        verdicts.append(_verdict(
                            RULE_E, DEGRADE, 'phase', field='phase', evidence=frames,
                            detail=f'跳过 {skipped}（可能为延时锦囊/技能），缺少判定证据',
                            degraded_to='CANDIDATE',
                            hypothesis={'kind': 'PHASE_SKIP_UNVERIFIED',
                                        'skipped': list(skipped)}))
                    else:
                        verdicts.append(_verdict(
                            RULE_E, DEGRADE, 'phase', field='phase', evidence=frames,
                            detail=f'阶段跳跃 {previous_phase}→{phase} 缺少技能声明',
                            degraded_to='CANDIDATE',
                            hypothesis={'kind': 'PHASE_SKIP_UNEXPLAINED',
                                        'skipped': list(skipped)}))
    return verdicts


# --------------------------------------------------------------------------- #
# f. identity exact match + skill-derived allowances
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=16)
def _skill_needs_cached(generals_items):
    """``{seat: {skill_id: [card-need role...]}}`` from Skill IR + card_needs.

    Decision-support data only: it explains which materials / responses /
    judgment support / equipment synergy a skill needs, and is reported as a
    hypothesis.  The screen layer never turns it into a required card.
    """
    try:
        from 世界模型.runtime_compiler import load_character
        from 世界模型.card_needs import compile_needs
    except ImportError:
        return {}
    model_root = ROOT / '武将建模'
    result = {}
    for seat, template in generals_items:
        try:
            character = load_character(model_root, template, True, False)
            compiled = compile_needs(character.get('skills') or ())
        except (OSError, KeyError, ValueError, TypeError, ImportError):
            continue
        summary = {}
        for skill_id, needs in (compiled or {}).items():
            roles = sorted({row.get('role') for row in needs.get('requirements') or ()
                            if row.get('role')})
            if roles:
                summary[skill_id] = roles
        if summary:
            result[seat] = summary
    return result


def skill_needs(generals):
    """Public helper: Skill IR + ``card_needs`` requirements per confirmed seat."""
    return _skill_needs_cached(tuple(sorted((generals or {}).items())))


def _skill_allowances(generals):
    """Rule-derived allowances from the reviewed skill bindings (hypotheses)."""
    allowances = {}
    try:
        from sgs_core.common.skill_view import SkillView
    except ImportError:
        return allowances
    try:
        view = SkillView({seat: template for seat, template in generals.items()
                          if template})
    except (KeyError, TypeError, ValueError):
        return allowances
    for seat in generals:
        row = {}
        if view.has(seat, 'YINGZI'):
            row['draw_bonus'] = 1
        if view.has(seat, 'HUOSHOU'):
            row['damage_source_owner'] = seat
        if view.has(seat, 'JUXIANG'):
            row['receives_nanman'] = seat
        if row:
            allowances[seat] = row
    needs = skill_needs(generals)
    for seat, summary in needs.items():
        allowances.setdefault(seat, {})['needs'] = summary
    return allowances


def check_identity(snapshot, world=None, seat_map=None, previous=None):
    verdicts = []
    roster = roster_templates()
    ambiguous = ambiguous_identities()
    generals = {}
    for seat in PLAYER_SLOTS:
        slot = _slot(snapshot, seat)
        if slot is None:
            continue
        fact = _fact(slot, 'general')
        if fact is not None and getattr(fact, 'status', None) == 'CONFLICT':
            verdicts.append(_verdict(
                RULE_F, CONFLICT, f'{seat}.general', seat=seat, field='general',
                evidence=_seat_evidence(snapshot, seat, 'general'),
                detail='武将身份读数冲突', degraded_to='UNKNOWN'))
            continue
        template = _fact_value(slot, 'general')
        if template is None:
            continue
        generals[seat] = template
        frames = _seat_evidence(snapshot, seat, 'general')
        if roster and template not in roster:
            verdicts.append(_verdict(
                RULE_F, CONFLICT, f'{seat}.general', seat=seat, field='general',
                evidence=frames, detail=f'运行角色索引中没有模板 {template}',
                degraded_to='UNKNOWN'))
            continue
        root = name_root(template)
        risky = ambiguous.get(root) or []
        if len(risky) > 1:
            verdicts.append(_verdict(
                RULE_F, PASS, f'{seat}.general', seat=seat, field='general',
                evidence=frames,
                detail=f'{root} 存在同名模板，已按完整 template_id 使用',
                hypothesis={'kind': 'IDENTITY_NAME_AMBIGUOUS',
                            'root': root, 'candidates': risky}))
        previous_template = _fact_value(
            _slot(previous, seat) if previous is not None else None, 'general')
        if previous_template is not None and previous_template != template \
                and name_root(previous_template) == name_root(template) \
                and ('界' in str(template) or '界' in str(previous_template)):
            # 同一基础武将的标准/界变体切换是精确化，不是身份冲突
            verdicts.append(_verdict(
                RULE_F, PASS, f'{seat}.general', seat=seat, field='general',
                evidence=frames,
                detail=f'界将变体细化 {previous_template}→{template}',
                hypothesis={'kind': 'IDENTITY_VARIANT_REFINED',
                            'before': previous_template, 'after': template}))
            continue
        if previous_template is not None and previous_template != template:
            verdicts.append(_verdict(
                RULE_F, CONFLICT, f'{seat}.general', seat=seat, field='general',
                evidence=frames,
                detail=f'武将身份变化 {previous_template}→{template}（本模式为固定 lineup）',
                degraded_to='UNKNOWN',
                hypothesis={'kind': 'IDENTITY_CHANGED',
                            'before': previous_template, 'after': template}))
        if world is not None and isinstance(seat_map, dict):
            pid = seat_map.get(seat)
            players = _attr(world, 'players', None) or {}
            if pid in players:
                actual = _attr(_attr(players[pid], 'character', None), 'template_id', None)
                if actual and actual != template:
                    verdicts.append(_verdict(
                        RULE_F, CONFLICT, f'{seat}.general', seat=seat,
                        field='general', evidence=frames,
                        detail=f'世界武将 {actual} 与画面 {template} 不一致',
                        degraded_to='UNKNOWN'))
    if roster and not generals:
        verdicts.append(_verdict(
            RULE_F, DEGRADE, 'identity', detail='四名武将均未确认，世界无法构造',
            degraded_to='UNKNOWN'))
    return verdicts, generals, _skill_allowances(generals)


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #
def _overall(verdicts):
    status = PASS
    for row in verdicts:
        if _STATUS_ORDER.get(row['status'], 0) > _STATUS_ORDER[status]:
            status = row['status']
    return status


def evaluate(snapshot, events=(), flow=None, world=None, seat_map=None, *,
             previous=None, own_seat='P3', turn_order=None,
             ruleset_version=None):
    """Evaluate all world-model constraints for one stable snapshot.

    Returns a JSON-safe ``screen-world-constraints/1.0`` report.  ``blocked_fields``
    lists ``seat.field`` keys that must be treated as UNKNOWN/CANDIDATE (never
    written to the world, never used by ``legal_actions``); ``conflicts`` marks
    DESYNC-level contradictions.  This function never raises on malformed input:
    a failing rule is reported as ``DEGRADE`` with ``RULE_UNAVAILABLE``.
    """
    snapshot = snapshot
    verdicts = []
    identity_frames = {}
    generals = {}
    allowances = {}
    try:
        verdicts.extend(check_pool(snapshot, flow=flow, world=world))
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        verdicts.append(_verdict(RULE_A, DEGRADE, 'card_pool',
                                 detail=f'规则执行失败：{error}', degraded_to='UNKNOWN'))
    try:
        verdicts.extend(check_hp(snapshot, events=events, previous=previous))
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        verdicts.append(_verdict(RULE_B, DEGRADE, 'hp',
                                 detail=f'规则执行失败：{error}', degraded_to='UNKNOWN'))
    try:
        verdicts.extend(check_zones(snapshot, world=world, seat_map=seat_map))
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        verdicts.append(_verdict(RULE_C, DEGRADE, 'zones',
                                 detail=f'规则执行失败：{error}', degraded_to='UNKNOWN'))
    try:
        identity_verdicts, generals, allowances = check_identity(
            snapshot, world=world, seat_map=seat_map, previous=previous)
        verdicts.extend(identity_verdicts)
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        verdicts.append(_verdict(RULE_F, DEGRADE, 'identity',
                                 detail=f'规则执行失败：{error}', degraded_to='UNKNOWN'))
    try:
        verdicts.extend(check_hand_counts(
            snapshot, flow=flow, previous=previous, own_seat=own_seat,
            allowances=allowances))
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        verdicts.append(_verdict(RULE_D, DEGRADE, 'hand_count',
                                 detail=f'规则执行失败：{error}', degraded_to='UNKNOWN'))
    try:
        verdicts.extend(check_turn_phase(snapshot, previous=previous,
                                        turn_order=turn_order))
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        verdicts.append(_verdict(RULE_E, DEGRADE, 'turn',
                                 detail=f'规则执行失败：{error}', degraded_to='UNKNOWN'))

    status = _overall(verdicts)
    blocked = {}
    hypotheses = []
    for row in verdicts:
        if row['status'] == PASS:
            if row.get('hypothesis'):
                hypotheses.append(dict(row['hypothesis'], rule_id=row['rule_id'],
                                       subject=row['subject']))
            continue
        subject = row['subject']
        field = row.get('field')
        key = subject if field and not subject.endswith(f'.{field}') else subject
        blocked[key] = {'status': row['status'], 'rule_id': row['rule_id'],
                        'degraded_to': row.get('degraded_to') or 'UNKNOWN',
                        'evidence': row['evidence'][:8]}
        if row.get('hypothesis'):
            hypotheses.append(dict(row['hypothesis'], rule_id=row['rule_id'],
                                   subject=subject))
    for seat, template in generals.items():
        identity_frames[seat] = _seat_evidence(snapshot, seat, 'general')
    capacities, pool_uids, total = card_pool()
    return {
        'schema_version': SCHEMA,
        'session_id': _attr(snapshot, 'session_id', None),
        'frame_id': _attr(snapshot, 'frame_id', None),
        'revision': _attr(snapshot, 'revision', None),
        'ruleset_version': ruleset_version or _attr(snapshot, 'ruleset_version', None),
        'own_seat': own_seat,
        'status': status,
        'verdicts': verdicts,
        'conflicts': [row for row in verdicts if row['status'] == CONFLICT],
        'degradations': [row for row in verdicts if row['status'] == DEGRADE],
        'blocked_fields': blocked,
        'hypotheses': hypotheses,
        'identity': {'generals': generals, 'evidence': identity_frames,
                     'allowances': allowances},
        'pool': {'faces': len(capacities), 'copies': total,
                 'uids': len(pool_uids)},
        'counts': {'PASS': sum(1 for row in verdicts if row['status'] == PASS),
                   'DEGRADE': sum(1 for row in verdicts if row['status'] == DEGRADE),
                   'CONFLICT': sum(1 for row in verdicts if row['status'] == CONFLICT)},
    }


def compact(report):
    """Small JSON-safe summary for the per-frame log."""
    if not report:
        return {}
    return {'schema_version': report.get('schema_version'),
            'status': report.get('status'),
            'counts': dict(report.get('counts') or {}),
            'blocked_fields': dict(report.get('blocked_fields') or {}),
            'conflict_rules': sorted({row['rule_id']
                                      for row in report.get('conflicts') or ()}),
            'degrade_rules': sorted({row['rule_id']
                                     for row in report.get('degradations') or ()}),
            'hypotheses': list(report.get('hypotheses') or [])[:12]}
