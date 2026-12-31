"""Continuous, evidence-bound mirror of a live match in the formal GameWorld.

A recognition snapshot is evidence, not a world.  This session builds the
formal ``GameWorld`` only after the four identities, the own seat number and
the complete turn order are confirmed.  It then mirrors confirmed public facts
plus the physically visible own hand into that world, records the evidence of
every written field, and keeps everything it cannot reconstruct explicit:

* hidden hands keep only their confirmed count; their concrete cards are
  placeholders for ``决策引擎.hand_belief`` sampling, never "known" cards;
* the draw-pile order, skill counters and delayed-trick bookkeeping are listed
  as unknown instead of being guessed;
* a confirmed field that disagrees with the world becomes a DESYNC entry and
  blocks decisions until screen and world agree again.

Decisions are taken only from ``GameWorld.legal_actions``; the screen never
supplies a "suggested action" that could be illegal.
"""
from __future__ import annotations
import os
from collections import Counter
from collections.abc import Mapping
import json
import re

from sgs_core.common.pipeline_contracts import to_dict
from sgs_core.common.skill_view import SkillView
from sgs_core.state.observations import (
    CONFIRMED as FACT_CONFIRMED, FUZZY as FACT_FUZZY,
    EVIDENCE_PHASE_BANNER, EVIDENCE_TURN_BANNER, EVIDENCE_TARGET_LINE,
    EVIDENCE_ZONE_COUNT, Evidence, ObservationFact, ObservationLedger)

PHASES = ('PREPARE', 'JUDGE', 'DRAW', 'PLAY', 'DISCARD', 'FINISH')
PLAYABLE_PHASES = ('PLAY', 'DISCARD')
PLAYER_ZONES = ('HAND', 'EQUIPMENT', 'JUDGE', 'SPECIAL_ZONE')
# Screen seats form a ring (TOP -> RIGHT -> SELF -> LEFT, clockwise); a single
# adjacent turn transition fixes the direction of the real turn order, so a
# complete first round is not needed before the world can be built.
RING = ('P1', 'P4', 'P3', 'P2')
CATEGORY_SLOT = {'武器': 'weapon', '防具': 'armor',
                 '坐骑（-1）': 'offensive_mount', '坐骑（+1）': 'defensive_mount'}
# The clue ledger names owners by screen role, the world session keys seats by
# player slot.  This table is the only translation between the two spaces
# (mirrors 屏幕桥接/turn_context.SCREEN_PLAYERS; duplicated to stay light).
SCREEN_ROLE_PID = {'TOP': 'P1', 'LEFT': 'P2', 'SELF': 'P3', 'RIGHT': 'P4'}
PLAYER_SLOTS = ('P1', 'P2', 'P3', 'P4')
# A missing identity is "still waiting" only for a short while.  After this many
# in-match frames the session must leave WAITING_IDENTITY and state explicitly
# that the identity cannot be resolved from screen evidence, with the evidence
# frames of every seat it does know.
IDENTITY_UNRESOLVED_AFTER = 90
_CONFIRMED = 'CONFIRMED'
_RETAINED_STATES = frozenset({'RETAINED', 'INFERRED'})
_PENDING_STATES = frozenset({'PENDING'})
UNKNOWN_ASPECTS = (
    '隐藏手牌明细：只保留确认张数，具体牌由公开信息与牌池约束采样',
    '牌堆顺序：未知，不当作已知的下一张牌',
    '技能次数、消耗与内部标记：未从画面重建',
    '判定区延迟锦囊条目：只保留可见牌面，不重建结算上下文',
)


def _slot(snapshot, seat):
    """Seat slot lookup that tolerates a missing/partial seat mapping.

    The stable snapshot normally carries all four slots, but a degraded capture
    can hand the session a partial mapping.  A missing seat must never raise
    ``KeyError`` (the historical ``KeyError: 'P2'``): it is treated as unknown.
    """
    slots = getattr(snapshot, 'slots', None) or {}
    try:
        return slots.get(seat)
    except AttributeError:
        return None


def _fact(slot, name):
    if slot is None:
        return None
    fields = getattr(slot, 'fields', None) or {}
    try:
        return fields.get(name)
    except AttributeError:
        return None


def _flow_seat_map(seat_map):
    """Translate the ledger owner space into world player ids.

    Production ``seat_map`` is keyed by stable player slots (``P1..P4``), while
    the clue ledger records owners as screen roles (``TOP/LEFT/...``).  Test and
    legacy callers may already pass a role-keyed map, so both layouts are
    accepted; owners that cannot be translated are skipped by ``zones()``.
    """
    seat_map = seat_map or {}
    mapping = {}
    for role, pid in SCREEN_ROLE_PID.items():
        if pid in seat_map:
            mapping[role] = seat_map[pid]
        elif role in seat_map:
            mapping[role] = seat_map[role]
    return mapping


class WorldSession:
    def __init__(self, session_id, ruleset_version, own_seat='P3'):
        self.session_id = session_id
        self.ruleset_version = ruleset_version
        self.own_seat = own_seat
        self.reset()

    # ---- lifecycle ------------------------------------------------------
    def reset(self):
        self.world = None
        self.seat_map = {}
        self.snapshot = None
        self.flow = None
        self.own_seat_number = None
        self.generals = {}
        self.skill_view = None
        self.seen_order = []
        self.cycle = None
        self.last_actor = None
        self.status = 'WAITING_IDENTITY'
        self.reason = '等待四名武将确认'
        self.revision = 0
        self.signature = None
        self.aligned = []
        self.mismatches = []
        self.unresolved = []
        self.retained = []
        self.pending = []
        self.events_verified = []
        # 手牌提示由 update() 每帧写入；reset() 必须给保守默认值，
        # 否则任何未经 update() 就调用 _mirror_own_hand/_align 的路径会 AttributeError。
        self._hand_complete_hint = False
        self._hand_count_hint = None
        self.identity_evidence = {}
        self.identity_wait_frames = 0
        self.identity_unresolved = False
        self.constraints = None
        self.masked_own_cards = 0
        self.unknown_aspects = list(UNKNOWN_ASPECTS)
        self._decision = None
        self._decision_key = None
        self._build_failure = None
        self.observations = ObservationLedger(session_id=self.session_id)
        self.engine_phase_info = None
        self._engine_phase_actor = None
        self._engine_phase_turn = None
        self.ignored_gaps = []
        self._algorithm_agent = None
        self._rebuilt_generals_key = None
        self._deck_offset = None
        self._last_deck_issue = None
        self._draw_offset_cards = []

    def _seat_number_of_world_player(self, player):
        """世界玩家 id（P1..P4）→ 座位号。

        世界玩家编号即绝对座位号（建图时以 own_seat_number 为基准，
        按确认的回合环推进），所以 P3 就是 3 号位。
        """
        if not player:
            return None
        text = str(player)
        if len(text) >= 2 and text[0] == 'P' and text[1:].isdigit():
            seat = int(text[1:])
            if 1 <= seat <= 8:
                return seat
        return None

    def _seat_of_role(self, role, frame=None):
        """屏幕角色（SELF/LEFT/TOP/RIGHT）→ 座位号；不是已知角色返回 None。

        seat_map 是“世界玩家 → 世界玩家”的内部映射，不含屏幕角色键，所以
        这里用画面座位标签，缺失时按自己座位的相对偏移换算（与 reconciler
        的 ROLE_OFFSET 一致）。
        """
        if not role:
            return None
        labels = (frame or {}).get('seat_labels') if frame else None
        if isinstance(labels, Mapping):
            seat = (labels.get(role) or {}).get('seat')
            try:
                seat = int(seat)
            except (TypeError, ValueError):
                seat = None
            if seat in (1, 2, 3, 4):
                return seat
        offsets = {'SELF': 0, 'RIGHT': 1, 'TOP': 2, 'LEFT': 3}
        own = self.own_seat_number
        if own in (1, 2, 3, 4) and role in offsets:
            return (own - 1 + offsets[role]) % 4 + 1
        return None

    def observe_frame(self, frame):
        """把一帧识别事实汇入观测账本（指向线/阶段/模糊手牌/数量对账）。

        只登记事实，不改世界、不猜牌面：
        * 回合/阶段开始 → turn_start / phase_start 事实（带证据）；
        * target_hints（指向线）→ target_hint 事实（只给目标座位，FUZZY）；
        * 对手 hand_count → 模糊手牌实体（增加/减少即视为获得/打出）；
        * frame['zone_counts'] / frame['deck_count'] → 区域数量对账。
        """
        frame = frame if isinstance(frame, Mapping) else {}
        ledger = self.observations
        situation = frame.get('situation') or {}
        timing = situation.get('timing') or {}
        turn = timing.get('round') or situation.get('round')
        world_player = timing.get('current_turn_player')
        actor_seat = self._seat_number_of_world_player(world_player)
        phase = timing.get('current_phase')
        if phase is None:
            phase_obj = situation.get('phase')
            if isinstance(phase_obj, Mapping):
                phase = phase_obj.get('code')
            elif isinstance(phase_obj, str):
                phase = phase_obj
        if actor_seat is None and situation.get('actor'):
            actor_seat = self._seat_number_of_world_player(
                self.seat_map.get(situation['actor']))
        # situation 未给出时机时，回退到稳定快照的上下文事实（世界绑定后可用）。
        context = getattr(self.snapshot, 'context', None) or {}
        if actor_seat is None:
            turn_fact = context.get('turn') or {}
            value = turn_fact.get('value') if isinstance(turn_fact, Mapping) else None
            if isinstance(value, int):
                actor_seat = value
            elif isinstance(value, str):
                actor_seat = self._seat_number_of_world_player(value)
        if not phase:
            phase_fact = context.get('phase') or {}
            if phase_fact.get('status') == 'CONFIRMED':
                phase = phase_fact.get('value')
        if turn is not None and actor_seat is not None:
            ledger.record(
                'turn_start', actor_seat=actor_seat,
                evidence=[Evidence(EVIDENCE_TURN_BANNER,
                                   {'round': turn, 'player': world_player},
                                   0.8)],
                status=FACT_CONFIRMED, confidence=0.8)
        if phase:
            ledger.record(
                'phase_start', actor_seat=actor_seat,
                card={'phase': str(phase)},
                evidence=[Evidence(EVIDENCE_PHASE_BANNER,
                                   {'phase': phase, 'round': turn,
                                    'player': world_player}, 0.8)],
                status=FACT_CONFIRMED, confidence=0.8)
        head_actor = actor_seat
        # 引擎驱动瞬时阶段：换人行动后，规则上必然经过 PREPARE/JUDGE/DRAW
        # （这些阶段在 2v2 客户端里瞬时结算、无可见横幅）。以引擎规则事实
        # 记录并标记 derived，后续用摸牌数/判定/技能结果交叉确认。
        if head_actor is not None:
            previous_actor = getattr(self, '_engine_phase_actor', None)
            if previous_actor is not None and previous_actor != head_actor:
                # 换人行动 = 上一名角色的回合已结束：规则上其弃牌/结束阶段
                # 一定发生过（弃牌是否发生取决于手牌，但阶段本身必然经过）。
                self.engine_phase_info = {
                    'previous': {'actor': previous_actor,
                                 'phases': ['DISCARD', 'FINISH']}}
            if getattr(self, '_engine_phase_actor', None) != head_actor:
                self._engine_phase_actor = head_actor
                self._engine_phase_turn = turn
                previous_info = {}
                if isinstance(self.engine_phase_info, Mapping):
                    previous_info = dict(self.engine_phase_info)
                self.engine_phase_info = {
                    'actor': head_actor, 'turn': turn,
                    'phases': ['PREPARE', 'JUDGE', 'DRAW'],
                    **({'previous': previous_info['previous']}
                       if previous_info.get('previous') else {})}
                for derived_phase in ('PREPARE', 'JUDGE', 'DRAW'):
                    ledger.record(
                        'phase_start', actor_seat=head_actor,
                        card={'phase': derived_phase},
                        evidence=[Evidence('ENGINE_TRACE',
                                           {'derived': True,
                                            'rule': 'turn_start_fast_phases',
                                            'actor': head_actor,
                                            'turn': turn}, 0.7)],
                        status=FACT_CONFIRMED, confidence=0.7)
        hint_facts = []
        for row in frame.get('target_hints') or ():
            if not isinstance(row, Mapping):
                continue
            targets = tuple(row.get('target_seats') or ())
            if not targets:
                continue
            hint_facts.append(ledger.record(
                'target_hint', target_seats=targets, status=FACT_FUZZY,
                confidence=float(row.get('confidence') or 0.4),
                evidence=[Evidence(EVIDENCE_TARGET_LINE,
                                   {'hint': dict(row.get('fact_id') and
                                                 {'fact_id': row.get('fact_id')}
                                                 or {})},
                                   float(row.get('confidence') or 0.4))]))
        board = frame.get('board') or {}
        # 公共日志里的“谁对谁用什么牌/技能” → use_card/skill 事实。
        own_pid = self.seat_map.get('SELF')
        settled_total = settled_skipped = use_recorded = 0
        for row in situation.get('settled_actions') or ():
            settled_total += 1
            if not isinstance(row, Mapping):
                continue
            card_name = row.get('card')
            actor_seat = self._seat_of_role(row.get('actor'), frame)
            if not card_name or actor_seat is None:
                settled_skipped += 1
                continue
            targets = []
            target_seat = self._seat_of_role(row.get('target'), frame)
            if target_seat is not None:
                targets.append(target_seat)
            before = len(ledger.facts)
            use_recorded += 1
            fact = ledger.record(
                'use_card', actor_seat=actor_seat,
                target_seats=tuple(targets), card={'name': str(card_name)},
                status=FACT_CONFIRMED, confidence=0.7,
                evidence=[Evidence('PUBLIC_LOG',
                                   {'sequence': row.get('sequence'),
                                    'card': card_name,
                                    'target': row.get('target')}, 0.7)])
            if (len(ledger.facts) > before
                    and actor_seat != self.own_seat_number):
                ledger.record_played_card(actor_seat, str(card_name),
                                          evidence=None, record_fact=False)
        for event in situation.get('skill_events') or ():
            if not isinstance(event, Mapping):
                continue
            if event.get('status') not in (None, 'CONFIRMED'):
                continue
            skill = event.get('skill')
            actor_seat = self._seat_of_role(event.get('actor'), frame)
            if not skill or actor_seat is None:
                continue
            ledger.record(
                'skill', actor_seat=actor_seat, skill=str(skill),
                status=FACT_CONFIRMED, confidence=0.7,
                evidence=[Evidence('SKILL_BANNER',
                                   {'event': event.get('event'),
                                    'sequence': event.get('sequence')}, 0.7)])
        banner = frame.get('skill_banner') or {}
        if isinstance(banner, Mapping):
            actor_seat = self._seat_of_role(banner.get('role'), frame)
            if actor_seat is not None:
                for item in banner.get('skills') or ():
                    name = item.get('name') if isinstance(item, Mapping) else item
                    if not name:
                        continue
                    ledger.record(
                        'skill', actor_seat=actor_seat, skill=str(name),
                        status=FACT_CONFIRMED, confidence=0.8,
                        evidence=[Evidence('SKILL_BANNER',
                                           {'role': banner.get('role')}, 0.8)])
        # 指向线 ↔ 用牌/技能交叉验证：把“指向某座位”的提示并入最近的
        # 已知使用者的用牌/技能事实；使用者未知或目标等于使用者时不合并。
        if hint_facts:
            known_use = [fact for fact in ledger.facts
                         if fact.kind in ('use_card', 'skill')
                         and fact.actor_seat is not None]
            used = set()
            for hint in hint_facts:
                for fact in reversed(known_use):
                    if id(fact) in used:
                        continue
                    if fact.target_seats:
                        continue
                    if hint.target_seats == (fact.actor_seat,):
                        continue
                    ledger.link_target_to_fact(hint, fact)
                    used.add(id(fact))
                    break
        # 濒死求桃：提示文本里出现“X生命危急，需要1个桃” → 目标角色事实。
        prompt = str(frame.get('prompt') or '')
        if '生命危急' in prompt and '桃' in prompt:
            match = re.search(r'([\u4e00-\u9fff]{2,5})生命危急', prompt)
            if match:
                name = match.group(1)
                target_seat = None
                for role, row in board.items():
                    if not isinstance(row, Mapping):
                        continue
                    if row.get('general_name') == name:
                        target_seat = self._seat_of_role(role, frame)
                        break
                if target_seat is not None:
                    ledger.record(
                        'respond', target_seats=(target_seat,),
                        card={'name': '桃'}, status=FACT_FUZZY,
                        confidence=0.6,
                        evidence=[Evidence('PROMPT_TEXT',
                                           {'text': prompt}, 0.6)])
        # 对手手牌：只知道张数 → 模糊实体；张数变化即获得/打出。
        board = frame.get('board') or {}
        own_role = 'SELF'
        own_seat = self.own_seat_number
        for role, row in board.items():
            if not isinstance(row, Mapping):
                continue
            seat = (own_seat if role == own_role
                    else self._seat_of_role(role, frame))
            if seat is None or seat == own_seat:
                continue
            count = row.get('hand_count')
            if count is None:
                continue
            current = ledger.fuzzy_in(seat, 'HAND')
            tracked = sum(card.count for card in current)
            try:
                count = int(count)
            except (TypeError, ValueError):
                continue
            if count > tracked:
                ledger.declare_unknown_hand(seat, count - tracked)
            elif count < tracked:
                ledger.consume(seat, 'HAND', tracked - count,
                               note='hand_count decreased')
        # 手牌数量对账：公开的手牌张数（屏幕）↔ 引擎手牌区数量。
        world = self.world
        if world is not None:
            for role, row in board.items():
                if not isinstance(row, Mapping):
                    continue
                world_player = self.seat_map.get(role)
                seat = self._seat_number_of_world_player(world_player)
                count = row.get('hand_count')
                if seat is None or count is None or world_player is None:
                    continue
                try:
                    engine_count = len(world.cards_in(world_player, '手牌'))
                except Exception:
                    continue
                ledger.reconcile_zone(
                    f'HAND{seat}', engine_count=engine_count,
                    screen_count=int(count),
                    evidence={'source': EVIDENCE_ZONE_COUNT,
                              'role': role, 'seat': seat})
            if frame.get('hand_complete'):
                own_player = self.seat_map.get('SELF')
                if own_player is not None:
                    try:
                        engine_own = len(world.cards_in(own_player, '手牌'))
                    except Exception:
                        engine_own = None
                    screen_own = len([card for card in frame.get('hand') or ()
                                      if isinstance(card, Mapping)
                                      and card.get('name')])
                    if engine_own is not None:
                        ledger.reconcile_zone(
                            'HAND_SELF', engine_count=engine_own,
                            screen_count=screen_own,
                            evidence={'source': EVIDENCE_ZONE_COUNT,
                                      'role': 'SELF'})
        # 数量对账：屏幕数量 → 引擎区域数量。
        world = self.world
        zone_counts = frame.get('zone_counts')
        if isinstance(zone_counts, Mapping) and world is not None:
            for zone, item in zone_counts.items():
                if not isinstance(item, Mapping):
                    continue
                engine = item.get('engine')
                screen = item.get('screen')
                if isinstance(engine, int) and isinstance(screen, int):
                    ledger.reconcile_zone(
                        str(zone), engine_count=engine, screen_count=screen,
                        evidence={'source': EVIDENCE_ZONE_COUNT})
        deck_count = frame.get('deck_count')
        if isinstance(deck_count, int) and world is not None:
            try:
                engine = len(world.zones[('DRAW_PILE', None, None)])
            except Exception:
                engine = None
            if engine is not None:
                # 实机 2v2 的牌堆构成与标准模型牌堆可能不同：第一次同时
                # 看到屏幕/引擎数量时标定一个偏移量，之后按偏移后的差值
                # 对账（偏移量本身来自实机，不假设牌堆构成）。
                if self._deck_offset is None:
                    self._deck_offset = engine - deck_count
                target = deck_count + self._deck_offset
                # 牌堆“数量”是公开信息、牌序未知：按屏幕数量校准引擎牌堆张数
                # （多出的牌暂存到偏移池，缺口从偏移池补回），不改变任何已
                # 知牌面/区域，只让数量与屏幕一致。
                delta = engine - target
                draw_zone = ('DRAW_PILE', None, None)
                offset_zone = ('DRAW_OFFSET', None, None)
                parked = world.zones.setdefault(offset_zone, [])
                if delta > 0:
                    pool = world.zones.get(draw_zone) or []
                    moved = pool[-delta:]
                    if moved:
                        world.zones[draw_zone] = pool[:-delta]
                        parked.extend(moved)
                elif delta < 0 and parked:
                    need = min(-delta, len(parked))
                    restored = parked[:need]
                    del parked[:need]
                    world.zones.setdefault(draw_zone, []).extend(restored)
                engine_now = len(world.zones.get(draw_zone) or [])
                self._last_deck_issue = ledger.reconcile_zone(
                    'DRAW_PILE', engine_count=engine_now,
                    screen_count=target,
                    evidence={'source': EVIDENCE_ZONE_COUNT,
                              'raw_engine': engine,
                              'screen': deck_count,
                              'offset': self._deck_offset,
                              'pooled': len(world.zones.get(offset_zone) or [])})
        result = ledger.to_dict()
        result['timing'] = {'actor_seat': actor_seat, 'phase': phase,
                            'turn': turn,
                            'settled_total': settled_total,
                            'settled_skipped': settled_skipped,
                            'use_recorded': use_recorded,
                            'seat_map_keys': list(self.seat_map),
                            'situation_keys': sorted(situation.keys())
                            if isinstance(situation, Mapping) else [],
                            'context_keys': sorted(context.keys())
                            if isinstance(context, Mapping) else []}
        return result

    def trace(self, card_id):
        return self.observations.trace(card_id) if self.observations else {
            'card_id': card_id, 'found': False}

    # ---- per-frame update ----------------------------------------------
    def update(self, snapshot, events=(), own_seat=None, flow=None,
               constraints=None, seat_numbers=None,
               hand_complete=True, hand_count=None):
        """Advance the mirror by one stable snapshot.

        ``constraints`` is the optional ``screen-world-constraints/1.0`` report
        produced by ``屏幕桥接.world_constraints.evaluate``.  A field the
        constraint layer refuses (``blocked_fields``) is never written into the
        world; before the world exists it is treated as unknown identity, after
        construction it surfaces as an evidence-bound DESYNC instead of a
        silent overwrite.
        """
        self.snapshot = snapshot
        self.flow = flow
        self.constraints = constraints
        self._hand_complete_hint = bool(hand_complete)
        self._hand_count_hint = hand_count if isinstance(hand_count, int) else None
        if own_seat in (1, 2, 3, 4):
            self.own_seat_number = own_seat
        if seat_numbers:
            self.apply_seat_numbers(seat_numbers)
        # own_seat 是“画面槽位”（SCREEN_PLAYERS 固定映射，SELF=P3），
        # 不要改成 P{座位号}：座位号只决定 屏幕槽位→世界玩家 的映射（seat_map），
        # 否则身份/手牌/回合会整体错位（曾导致 P3.hand_count DESYNC）。
        self.unresolved = []
        self.mismatches = []
        self.retained = []
        self.pending = []
        self.events_verified = [{'rule_event_id': event.rule_event_id,
                                 'event_type': event.event_type,
                                 'actor': event.actor,
                                 'frames': list(event.evidence.frame_ids)}
                                for event in events if event.rule_event_id is not None]
        if snapshot is None:
            self.status = 'WAITING_IDENTITY'
            self.reason = '尚未进入对局'
            return self.report()

        blocked = (constraints or {}).get('blocked_fields') or {}
        world_built = self.world is not None
        slots = getattr(snapshot, 'slots', None) or {}
        self.generals = {}
        self.identity_evidence = {}
        for seat in slots:
            slot = _slot(snapshot, seat)
            fields = getattr(slot, 'fields', None) or {}
            fact = fields.get('general')
            self.identity_evidence[seat] = self._frames(slot, 'general')
            if (fact is not None and getattr(fact, 'status', None) == 'CONFIRMED'
                    and getattr(fact, 'value', None) is not None):
                if f'{seat}.general' in blocked and not world_built:
                    # The constraint layer refused this identity; it must stay
                    # unknown instead of constructing a wrong world.
                    continue
                self.generals[seat] = fact.value
        # 场上确认了哪些武将，就加载哪些武将的已评审技能（与世界模型同一份绑定表）。
        self.skill_view = SkillView(self.generals)
        self._track_order(snapshot)
        if slots:
            self.identity_wait_frames += 1

        missing = [seat for seat in slots if seat not in self.generals]
        if missing:
            if self.identity_wait_frames >= IDENTITY_UNRESOLVED_AFTER:
                self.identity_unresolved = True
                self.status = 'IDENTITY_UNRESOLVED'
                self.reason = ('武将身份无法从画面确认：' + '、'.join(sorted(missing))
                               + f'（已观察 {self.identity_wait_frames} 帧，'
                                 '仍需识别修复或人工纠正；不猜身份）')
            else:
                self.status = 'WAITING_IDENTITY'
                self.reason = '等待武将确认：' + '、'.join(sorted(missing))
            return self.report()
        self.identity_unresolved = False
        if self.cycle is None:
            self.status = 'WAITING_TURN_ORDER'
            self.reason = '等待完整行动顺序：已见 ' + '、'.join(self.seen_order)
            return self.report()
        if not self._ensure_world():
            return self.report()

        self._align(snapshot, flow)
        self._reconcile(snapshot)
        # 开局身份识别可能先错后对（例如把 SELF 的武将错配给另一座）。
        # GameWorld 的武将是构建时固定的；只有“纯武将错配”时用当前确认的
        # 身份重建世界（其它字段仍按画面事实重新对齐），避免整局卡 DESYNC。
        general_mismatch = [row for row in self.mismatches
                            if str(row.get('field')).endswith('.general')]
        other_mismatch = [row for row in self.mismatches
                          if not str(row.get('field')).endswith('.general')]
        if general_mismatch and not other_mismatch:
            key = tuple(sorted((seat, str(template))
                               for seat, template in self.generals.items()))
            if key != getattr(self, '_rebuilt_generals_key', None):
                self._rebuilt_generals_key = key
                self.world = None
                self.seat_map = {}
                self.signature = None
                self._decision = None
                self._decision_key = None
                self._deck_offset = None
                self._last_deck_issue = None
                self.mismatches = []
                if self._ensure_world():
                    self._align(snapshot, flow)
                    self._reconcile(snapshot)
        contradictions = [row for row in
                          (getattr(snapshot, 'card_constraints', None) or ())
                          if isinstance(row, dict)
                          and row.get('status') == 'CONTRADICTION']
        constraint_conflicts = list((constraints or {}).get('conflicts') or ())
        critical_gaps = getattr(snapshot, 'critical_gaps', None) or ()
        if self.mismatches:
            self.status = 'DESYNC'
            self.reason = '画面与世界不一致：' + '、'.join(
                row['field'] for row in self.mismatches[:4])
        elif contradictions:
            self.status = 'DESYNC'
            self.reason = '牌池数量矛盾：' + '、'.join(
                str(row.get('face')) for row in contradictions[:2])
        elif constraint_conflicts:
            self.status = 'DESYNC'
            self.reason = '世界模型约束冲突：' + '、'.join(
                f"{row.get('rule_id')}:{row.get('subject')}"
                for row in constraint_conflicts[:3])
        elif critical_gaps:
            self.status = 'PARTIAL'
            self.reason = '关键字段未确认：' + '、'.join(critical_gaps[:4])
        else:
            self.status = 'READY'
            self.reason = '已同步到正式 GameWorld'
        return self.report()

    # ---- identity and turn order ---------------------------------------
    def apply_seat_numbers(self, seat_numbers):
        """用画面上的“N号位”标签直接确定行动顺序环，免等观测到换人。

        四个角色的座位号必须完整且互异；按座位号升序（从自己开始）即行动
        顺序。识别标签抖动/缺失时整体忽略，保持原有的观测推导结果。
        """
        if not isinstance(seat_numbers, Mapping):
            return False
        numbers = {}
        for role, seat in seat_numbers.items():
            try:
                value = int(seat)
            except (TypeError, ValueError):
                continue
            if 1 <= value <= 4:
                numbers[role] = value
        roles = {'SELF', 'LEFT', 'TOP', 'RIGHT'}
        own = numbers.get('SELF') or self.own_seat_number
        if own not in (1, 2, 3, 4):
            return False
        if len(numbers) == 3 and len(set(numbers.values())) == 3:
            # 有一个座位的“N号位”标签被遮挡：座位号 1..4 互异，剩下的
            # 那个号就是缺失角色的座位（不猜，纯枚举）。
            missing_role = (roles - set(numbers)) - {'SELF'}
            if len(missing_role) != 1:
                return False
            remaining = ({1, 2, 3, 4} - set(numbers.values())).pop()
            numbers[missing_role.pop()] = remaining
        if len(numbers) != 4 or len(set(numbers.values())) != 4:
            return False
        self.own_seat_number = own
        ordered = sorted(numbers, key=lambda role: (numbers[role] - own) % 4)
        # cycle 与 _track_order 使用同一表示：世界玩家 id（P1..P4），
        # 而不是屏幕角色名；否则行动者检查会把刚建立的环清空。
        # cycle 存“画面槽位”（SELF=P3 等固定映射）；座位号只用于 _build_seat_map
        # 把画面槽位映射到绝对座位的世界玩家 P1..P4。
        self.cycle = [SCREEN_ROLE_PID[role] for role in ordered if role in SCREEN_ROLE_PID]
        return True

    def _track_order(self, snapshot):
        turn = snapshot.context.get('turn') or {}
        if turn.get('status') != 'CONFIRMED' or not turn.get('value'):
            return
        actor = turn['value']
        if self.cycle is not None:
            if actor not in self.cycle:
                self.cycle = None
                self.seen_order = [actor]
                self.status = 'WAITING_TURN_ORDER'
                self.reason = '画面出现座次表之外的行动者：' + str(actor)
            self.last_actor = actor
            return
        if actor == self.last_actor:
            return
        previous, self.last_actor = self.last_actor, actor
        if actor not in self.seen_order:
            self.seen_order.append(actor)
        if previous is not None and previous in RING and actor in RING:
            step = 0
            if RING[(RING.index(previous) + 1) % 4] == actor:
                step = 1
            elif RING[(RING.index(previous) - 1) % 4] == actor:
                step = -1
            if step and self.own_seat in RING:
                start = RING.index(self.own_seat)
                self.cycle = [RING[(start + step * offset) % 4] for offset in range(4)]
                return
        if len(self.seen_order) == 4 and actor == self.seen_order[0]:
            cycle = list(self.seen_order)
            if self.own_seat in cycle:
                index = cycle.index(self.own_seat)
                cycle = cycle[index:] + cycle[:index]
            self.cycle = cycle

    def _build_seat_map(self):
        """画面槽位（SELF=P3 固定）→ 绝对座位世界玩家（P1..P4）映射。

        cycle 是“从自己开始”的画面槽位行动顺序；自己的座位号决定 SELF 落在
        哪个世界玩家上（主位 1~4 都成立）。未读到座位号时按 1 号位处理。
        """
        base = int(self.own_seat_number or 1)
        cycle = list(self.cycle or ())
        if self.own_seat in cycle:
            index = cycle.index(self.own_seat)
            cycle = cycle[index:] + cycle[:index]
        return {role: f'P{(base - 1 + index) % 4 + 1}'
                for index, role in enumerate(cycle)}

    def _ensure_world(self):
        if self.world is not None:
            return True
        seat_map = self._build_seat_map()
        slots = getattr(self.snapshot, 'slots', None) or {}
        if (not seat_map or set(seat_map) != set(slots)
                or len(set(seat_map.values())) != 4
                or len(seat_map) != 4):
            # Defensive state: the derived cycle and the stable snapshot must
            # cover exactly the same four seats.  With the ring derivation this
            # cannot stay broken, but the reason is explicit if it ever does.
            self.status = 'WAITING_SEAT'
            self.reason = ('座次映射尚未完整：环 ' + '、'.join(self.cycle or ())
                           + ' vs 快照 ' + '、'.join(sorted(slots)))
            return False
        templates = [None] * 4
        for role, pid in seat_map.items():
            if role not in self.generals:
                self.status = 'WAITING_IDENTITY'
                self.reason = f'座次 {role} 的武将未确认'
                return False
            templates[int(pid[1:]) - 1] = self.generals[role]
        key = tuple(templates)
        if self._build_failure and self._build_failure[0] == key:
            self.status, self.reason = self._build_failure[1], self._build_failure[2]
            return False
        try:
            from 世界模型.core import GameWorld
            world = GameWorld(templates, seed=0)
        except Exception as error:
            self.status = 'UNSUPPORTED_TEMPLATE'
            self.reason = f'武将规则不可执行：{error}'
            self._build_failure = (key, self.status, self.reason)
            return False
        # The teammate hand is only a placeholder here; the recognition layer
        # confirms the own hand only, so it must not be exposed as known.
        world.PROFILE = dict(world.PROFILE, teammate_hand_visibility=False)
        self.world = world
        self.seat_map = seat_map
        self._build_failure = None
        self.signature = None
        self.revision = 0
        return True

    # ---- mirroring ------------------------------------------------------
    @staticmethod
    def _confirmed(slot, name):
        if slot is None:
            return None
        fields = getattr(slot, 'fields', None) or {}
        fact = fields.get(name)
        return fact.value if getattr(fact, 'status', None) == 'CONFIRMED' else None

    @staticmethod
    def _frames(slot, name):
        if slot is None:
            return []
        fields = getattr(slot, 'fields', None) or {}
        fact = fields.get(name)
        evidence = getattr(fact, 'evidence', None) if fact is not None else None
        frames = getattr(evidence, 'frame_ids', None)
        if not frames and isinstance(evidence, dict):
            frames = evidence.get('frame_ids')
        return [str(value) for value in (frames or ())]

    @staticmethod
    def _face(card):
        if hasattr(card, 'printed_name'):
            return (card.printed_name, card.printed_suit, card.printed_rank)
        return (card.get('name'), card.get('suit'), card.get('rank'))

    def _align(self, snapshot, flow=None):
        if flow is not None:
            self._align_flow(snapshot, flow)
        else:
            self._align_legacy(snapshot)
        self._align_tail(snapshot)

    def _blocked_fields(self):
        """Fields the constraint layer refused for world writes."""
        constraints = self.constraints
        if not isinstance(constraints, dict):
            return frozenset()
        return frozenset((constraints.get('blocked_fields') or {}).keys())

    def _align_legacy(self, snapshot):
        world = self.world
        all_uids = sorted(world.cards)
        used = set()
        blocked_fields = self._blocked_fields()

        def matches(uid, face):
            card = world.cards[uid]
            name = face.get('name')
            suit = face.get('suit')
            rank = face.get('rank')
            if name is not None and card.printed_name != name:
                return False
            if suit is not None and card.printed_suit != suit:
                return False
            if rank is not None and card.printed_rank != rank:
                return False
            return True

        def take(face):
            for uid in all_uids:
                if uid in used:
                    continue
                if matches(uid, face):
                    used.add(uid)
                    return uid
            return None

        zones = {key: [] for key in world.zones}
        offset_zone = ('DRAW_OFFSET', None, None)
        offset_uids = list(world.zones.get(offset_zone, []))
        used.update(offset_uids)
        zones.setdefault(offset_zone, []).extend(offset_uids)

        def put(zone, pid, uid):
            zones[(zone, pid, None)].append(uid)

        own_slot = _slot(snapshot, self.own_seat)
        own_pid = self.seat_map.get(self.own_seat)
        # Visible cards first: equipment and judgment zones must never be
        # displaced by anonymous placeholders used to pad hidden hands.
        for role, pid in self.seat_map.items():
            slot = _slot(snapshot, role)
            for name, zone in (('equipment', 'EQUIPMENT'), ('judge_zone', 'JUDGE')):
                if f'{role}.{name}' in blocked_fields:
                    continue
                rows = self._confirmed(slot, name) or ()
                for row in rows:
                    uid = take(row)
                    if uid is None:
                        self.unresolved.append({'seat': role, 'zone': zone,
                                                'face': to_dict(row)})
                        continue
                    put(zone, pid, uid)
        own_hand = self._confirmed(own_slot, 'hand') or ()
        placed = 0
        if f'{self.own_seat}.hand' not in blocked_fields:
            for face in own_hand:
                uid = take(face)
                if uid is None:
                    self.unresolved.append({'seat': self.own_seat, 'zone': 'HAND',
                                            'face': to_dict(face)})
                    continue
                put('HAND', own_pid, uid)
                placed += 1
        self.masked_own_cards = 0
        own_count = self._confirmed(own_slot, 'hand_count')
        if self._hand_count_hint is not None:
            own_count = min(int(own_count), self._hand_count_hint) if own_count is not None else None
        if own_count is None and self._hand_complete_hint and placed:
            own_count = placed
        if f'{self.own_seat}.hand_count' not in blocked_fields:
            if own_count is not None and own_count > placed:
                for _ in range(own_count - placed):
                    uid = take({'name': None})
                    if uid is None:
                        break
                    put('HAND', own_pid, uid)
                    self.masked_own_cards += 1
        for role, pid in self.seat_map.items():
            if role == self.own_seat:
                continue
            if f'{role}.hand_count' in blocked_fields:
                continue
            count = self._confirmed(_slot(snapshot, role), 'hand_count')
            if count is None:
                continue
            for _ in range(count):
                uid = take({'name': None})
                if uid is None:
                    break
                put('HAND', pid, uid)
        zones[('DRAW_PILE', None, None)] = [uid for uid in all_uids if uid not in used]
        world.zones = zones
        world.delayed_cards = {}
        self._sync_equipment_slots()

        for role, pid in self.seat_map.items():
            slot = _slot(snapshot, role)
            player = world.players[pid]
            # 画面已确认该角色阵亡时，姓名/血量可能被死亡横幅遮挡或复用旧值，
            # 不能拿这些字段判 DESYNC；只核对 alive。
            alive_fact = _fact(slot, 'alive')
            hp_fact = _fact(slot, 'hp')
            screen_dead = ((getattr(alive_fact, 'status', None) == 'CONFIRMED'
                            and alive_fact.value is False)
                           or (getattr(hp_fact, 'status', None) == 'CONFIRMED'
                               and hp_fact.value == 0))
            if screen_dead:
                if (getattr(alive_fact, 'status', None) == 'CONFIRMED'
                        and player.alive):
                    self.mismatches.append({'field': f'{role}.alive',
                                            'world': True, 'screen': False,
                                            'frames': self._frames(slot, 'alive')})
                continue
            for name, attribute in (('hp', 'hp'), ('max_hp', 'max_hp'),
                                    ('armor', 'armor'), ('alive', 'alive'),
                                    ('faction', 'team')):
                if f'{role}.{name}' in blocked_fields:
                    continue
                value = self._confirmed(slot, name)
                if value is not None and getattr(player, attribute) != value:
                    setattr(player, attribute, value)
            if f'{role}.marks' not in blocked_fields:
                marks = self._confirmed(slot, 'marks')
                if marks is not None and dict(player.character.marks) != dict(marks):
                    player.character.marks = dict(marks)

    def _align_flow(self, snapshot, flow):
        """Place cards from the persistent ledger; unseen cards keep their zone."""
        world = self.world
        all_uids = sorted(world.cards)
        used = set()
        zones = {key: [] for key in world.zones}
        offset_zone = ('DRAW_OFFSET', None, None)
        offset_uids = list(world.zones.get(offset_zone, []))
        used.update(offset_uids)
        zones.setdefault(offset_zone, []).extend(offset_uids)
        blocked_fields = self._blocked_fields()

        def put(zone, pid, uid):
            zones.setdefault((zone, pid, None), []).append(uid)

        def matches(uid, face):
            card = world.cards[uid]
            name = face.get('name')
            suit = face.get('suit')
            rank = face.get('rank')
            if name is not None and card.printed_name != name:
                return False
            if suit is not None and card.printed_suit != suit:
                return False
            if rank is not None and card.printed_rank != rank:
                return False
            return True

        def take(face):
            for uid in all_uids:
                if uid in used:
                    continue
                if matches(uid, face):
                    used.add(uid)
                    return uid
            return None

        try:
            ledger = flow.zones(_flow_seat_map(self.seat_map))
        except Exception:
            ledger = {}
        for (zone, pid, special), uids in ledger.items():
            if (zone, pid, special) not in zones:
                continue
            for uid in uids:
                if uid in world.cards and uid not in used:
                    zones[(zone, pid, special)].append(uid)
                    used.add(uid)
        self._collect_retained(flow)

        # A confirmed public row list is stronger than a retained ledger entry.
        for role, pid in self.seat_map.items():
            slot = _slot(snapshot, role)
            if slot is None:
                continue
            for name, zone in (('equipment', 'EQUIPMENT'), ('judge_zone', 'JUDGE')):
                if f'{role}.{name}' in blocked_fields:
                    continue
                fact = _fact(slot, name)
                if getattr(fact, 'status', None) != 'CONFIRMED':
                    continue
                rows = [row for row in (fact.value or ()) if isinstance(row, Mapping)]
                existing = list(zones.get((zone, pid, None), ()))
                kept = []
                for row in rows:
                    uid = next((u for u in existing
                                if u not in kept and matches(u, row)), None)
                    if uid is None:
                        uid = take(row)
                    if uid is None:
                        self.unresolved.append({'seat': role, 'zone': zone,
                                                'face': to_dict(row),
                                                'state': 'UNRESOLVED'})
                        continue
                    kept.append(uid)
                for uid in existing:
                    if uid in kept:
                        continue
                    if self._uid_retained(uid):
                        # A retained ledger card is "known but not read this
                        # frame": it must stay in its zone, unless a confirmed
                        # card positively replaced it in the same equipment
                        # slot (then it really moved to the discard pile).
                        if zone == 'EQUIPMENT' and self._same_equipment_slot(uid, kept):
                            zones[('DISCARD_PILE', None, None)].append(uid)
                            self.pending.append({
                                'seat': role, 'zone': zone, 'uid': uid,
                                'state': 'DISCARD', 'clue': 'EQUIPMENT_REPLACED',
                                'reason': '同槽已被确认的新装备替换，旧牌进弃牌堆'})
                        else:
                            kept.append(uid)
                            self.retained.append({'seat': role, 'zone': zone,
                                                  'uid': uid,
                                                  'state': 'RETAINED'})
                        continue
                    zones[('DISCARD_PILE', None, None)].append(uid)
                zones[(zone, pid, None)] = kept

        own_pid = self.seat_map.get(self.own_seat)
        self.masked_own_cards = 0
        if own_pid is not None:
            self._mirror_own_hand(snapshot, flow, zones, matches, take, used,
                                  blocked_fields)
        for role, pid in self.seat_map.items():
            if role == self.own_seat:
                continue
            if f'{role}.hand_count' in blocked_fields:
                continue
            count = self._confirmed(_slot(snapshot, role), 'hand_count')
            if count is None:
                continue
            for _ in range(count):
                uid = take({'name': None})
                if uid is None:
                    break
                put('HAND', pid, uid)
        zones[('DRAW_PILE', None, None)] = [uid for uid in all_uids if uid not in used]
        world.zones = zones
        world.delayed_cards = {}
        self._sync_equipment_slots()

        for role, pid in self.seat_map.items():
            slot = _slot(snapshot, role)
            player = world.players[pid]
            for name, attribute in (('hp', 'hp'), ('max_hp', 'max_hp'),
                                    ('armor', 'armor'), ('alive', 'alive'),
                                    ('faction', 'team')):
                if f'{role}.{name}' in blocked_fields:
                    continue
                value = self._confirmed(slot, name)
                if value is not None and getattr(player, attribute) != value:
                    setattr(player, attribute, value)
            if f'{role}.marks' not in blocked_fields:
                marks = self._confirmed(slot, 'marks')
                if marks is not None and dict(player.character.marks) != dict(marks):
                    player.character.marks = dict(marks)

        for row in list(getattr(flow, 'pending', ()))[-12:]:
            self.unresolved.append({'seat': row.get('role'), 'zone': 'PENDING',
                                    'face': {'name': row.get('name'),
                                             'suit': row.get('suit'),
                                             'rank': row.get('rank')},
                                    'state': 'PENDING', 'clue': row.get('clue'),
                                    'possible': list(row.get('possible') or ())})

    def _same_equipment_slot(self, uid, kept):
        """True when a confirmed equipment card occupies the retained one's slot."""
        world = self.world
        card = world.cards.get(uid)
        slot = CATEGORY_SLOT.get(card.category) if card is not None else None
        if slot is None:
            return False
        for other in kept:
            other_card = world.cards.get(other)
            if other_card is None:
                continue
            if CATEGORY_SLOT.get(other_card.category) == slot:
                return True
        return False

    @staticmethod
    def _ledger_entries(flow):
        entries = getattr(flow, 'entries', None) if flow is not None else None
        if isinstance(entries, dict):
            return list(entries.values())
        return list(entries or ())

    def _mirror_own_hand(self, snapshot, flow, zones, matches, take, used,
                         blocked_fields):
        """Mirror the own hand from CONFIRMED facts, using the ledger for uids.

        The stable layer is the authority for *which* cards are in hand and how
        many (badge).  The clue ledger supplies the physical uid and keeps
        cards that this frame could not be mapped.  Ledger cards not confirmed
        by the stable layer are moved to PROCESSING with an explicit PENDING
        reason: they are never counted as known hand cards, and they never
        disappear from the 160-card pool.
        """
        own_pid = self.seat_map.get(self.own_seat)
        if own_pid is None:
            return
        hand_key = ('HAND', own_pid, None)
        hand_uids = list(zones.get(hand_key, ()))
        own_slot = _slot(snapshot, self.own_seat)
        confirmed = (None if f'{self.own_seat}.hand' in blocked_fields
                     else self._confirmed(own_slot, 'hand'))
        count = (None if f'{self.own_seat}.hand_count' in blocked_fields
                 else self._confirmed(own_slot, 'hand_count'))
        # 识别层行数证据优先：徽标读大时不再补 masked 牌（否则永久等手牌完整）。
        if self._hand_count_hint is not None:
            count = min(int(count), self._hand_count_hint) if count is not None else self._hand_count_hint
        elif count is None and self._hand_complete_hint and confirmed is not None:
            count = len(confirmed)
        own_aliases = self._seat_aliases(self.own_seat)
        hand_entries = {}
        for entry in self._ledger_entries(flow):
            if (str(entry.get('zone') or '').upper() == 'HAND'
                    and entry.get('owner') in own_aliases
                    and entry.get('uid') in self.world.cards):
                hand_entries[entry['uid']] = entry
        world = self.world
        selected = []
        if confirmed is None:
            # No confirmed hand face list: keep the ledger hand and pad unknown
            # slots to the badge count (never invent a card name).
            selected = [uid for uid in hand_uids]
            if count is not None and count > len(selected):
                for _ in range(count - len(selected)):
                    uid = take({'name': None})
                    if uid is None:
                        break
                    selected.append(uid)
                    self.masked_own_cards += 1
            zones[hand_key] = selected
            return
        pool = list(hand_uids)
        for card in confirmed:
            face = self._face(card) if isinstance(card, Mapping) else None
            if face is None:
                continue
            uid = next((u for u in pool if u not in selected
                        and matches(u, {'name': face[0], 'suit': face[1],
                                        'rank': face[2]})), None)
            if uid is None:
                uid = next((e_uid for e_uid, entry in hand_entries.items()
                            if e_uid not in selected and e_uid not in pool
                            and matches(e_uid, {'name': face[0], 'suit': face[1],
                                                'rank': face[2]})), None)
                if uid is not None:
                    pool.append(uid)
            if uid is None:
                uid = take({'name': face[0], 'suit': face[1], 'rank': face[2]})
            if uid is not None and uid not in selected:
                selected.append(uid)
        # Ledger hand cards the screen did not confirm: keep them out of the
        # known hand, but keep them in the pool as "destination pending".
        for uid in pool:
            if uid in selected:
                continue
            entry = hand_entries.get(uid) or {}
            state = str(entry.get('state') or '').upper()
            clue = ('LEDGER_AHEAD_OF_CONFIRMED' if state in ('CONFIRMED', 'INFERRED')
                    else 'RETAINED_NOT_CONFIRMED')
            zones.setdefault(('PROCESSING', None, None), []).append(uid)
            used.add(uid)
            self.pending.append({
                'seat': self.own_seat, 'zone': 'HAND', 'uid': uid,
                'state': 'PENDING', 'clue': clue,
                'card': {'name': entry.get('name'), 'suit': entry.get('suit'),
                         'rank': entry.get('rank')},
                'reason': '台账牌面未被稳定层确认，暂放处理区，不当作已知手牌'})
        if count is not None:
            if count > len(selected):
                for _ in range(count - len(selected)):
                    uid = take({'name': None})
                    if uid is None:
                        break
                    selected.append(uid)
                    self.masked_own_cards += 1
            elif count < len(selected):
                # The badge is authoritative: confirmed faces above it are
                # downgraded to PROCESSING instead of DESYNC.
                extra = selected[count:]
                selected = selected[:count]
                for uid in extra:
                    zones.setdefault(('PROCESSING', None, None), []).append(uid)
                    used.add(uid)
                    self.pending.append({
                        'seat': self.own_seat, 'zone': 'HAND', 'uid': uid,
                        'state': 'PENDING', 'clue': 'BADGE_BELOW_CONFIRMED_HAND',
                        'reason': f'手牌徽标 {count} 少于已确认牌面，多余牌按待确认降级'})
        zones[hand_key] = selected

    def _collect_retained(self, flow):
        """Record ledger cards the world keeps but this frame did not confirm."""
        if flow is None:
            return
        entries = getattr(flow, 'entries', None)
        if isinstance(entries, dict):
            entries = entries.values()
        for entry in entries or ():
            if not isinstance(entry, dict):
                continue
            state = str(entry.get('state') or '').upper()
            zone = str(entry.get('zone') or '').upper()
            if state in _PENDING_STATES:
                self.pending.append({'seat': entry.get('owner'), 'zone': zone,
                                     'uid': entry.get('uid'), 'state': state,
                                     'clue': entry.get('clue')})
            elif state in _RETAINED_STATES and zone in ('HAND', 'EQUIPMENT', 'JUDGE'):
                self.retained.append({'seat': entry.get('owner'), 'zone': zone,
                                      'uid': entry.get('uid'), 'state': state,
                                      'clue': entry.get('clue')})

    def _uid_retained(self, uid):
        return any(row.get('uid') == uid for row in self.retained)

    def _sync_equipment_slots(self):
        """Zone alignment is the source of truth for weapon/armor/mount slots.

        ``distance`` and ``attack_range`` read ``equipment_slots``; without this
        the mirrored world would ignore weapons and mounts even though their
        cards already sit in the EQUIPMENT zone.
        """
        world = self.world
        slots = {pid: {} for pid in world.players}
        for (zone, pid, _special), uids in world.zones.items():
            if zone != 'EQUIPMENT' or pid not in slots:
                continue
            for uid in uids:
                card = world.cards.get(uid)
                slot = CATEGORY_SLOT.get(card.category) if card is not None else None
                if slot:
                    slots[pid][slot] = uid
        for pid, player in world.players.items():
            player.equipment_slots = slots[pid]

    def _align_tail(self, snapshot):
        world = self.world
        blocked_fields = self._blocked_fields()
        own_pid = self.seat_map.get(self.own_seat)
        self.aligned = []
        for role, pid in self.seat_map.items():
            slot = _slot(snapshot, role)
            for name in ('general', 'faction', 'hp', 'max_hp', 'armor',
                         'alive', 'hand_count', 'marks'):
                if f'{role}.{name}' in blocked_fields:
                    continue
                value = self._confirmed(slot, name)
                if value is None:
                    continue
                self.aligned.append({'field': f'{role}.{name}',
                                     'value': to_dict(value),
                                     'seat': int(pid[1:]),
                                     'frames': self._frames(slot, name)})
        own = _slot(snapshot, self.own_seat)
        hand = self._confirmed(own, 'hand')
        if hand is not None and own_pid is not None:
            self.aligned.append({'field': f'{self.own_seat}.hand',
                                 'value': to_dict(hand),
                                 'seat': int(own_pid[1:]),
                                 'frames': self._frames(own, 'hand')})
        self.aligned.append({'field': 'unknown',
                             'value': list(self.unknown_aspects)})
        if len(self.aligned) > 32:
            del self.aligned[32:]

        context = getattr(snapshot, 'context', None) or {}
        turn = context.get('turn') or {}
        phase = context.get('phase') or {}
        actor = (self.seat_map.get(turn.get('value'))
                 if turn.get('status') == 'CONFIRMED' else None)
        world.match_state['started'] = True
        world.turn_state['actor'] = actor
        world.turn_state['phases'] = list(PHASES)
        phase_value = phase.get('value') if phase.get('status') == 'CONFIRMED' else None
        if phase_value not in PHASES:
            phase_value = None
        world.phase_state['phase'] = phase_value
        world._last_phase = PHASES.index(phase_value) if phase_value else -1

        signature = self._signature()
        if signature != self.signature:
            self.signature = signature
            self.revision += 1

    def _signature(self):
        world = self.world
        players = {}
        for pid, player in world.players.items():
            players[pid] = {
                'hp': player.hp, 'max_hp': player.max_hp, 'armor': player.armor,
                'alive': player.alive, 'team': player.team,
                'marks': sorted(player.character.marks.items()) if player.character else [],
                'hand': sorted(self._face(world.cards[uid])
                               for uid in world.cards_in(pid, '手牌')),
                'equipment': sorted(self._face(world.cards[uid])
                                    for uid in world.cards_in(pid, '装备区的牌')),
                'judge': sorted(self._face(world.cards[uid])
                                for uid in world.cards_in(pid, '判定区的牌')),
            }
        return json.dumps({'players': players,
                           'actor': world.turn_state.get('actor'),
                           'phase': world.phase_state.get('phase')},
                          sort_keys=True, ensure_ascii=False)

    # ---- reconciliation --------------------------------------------------
    def _retained_uids(self):
        return {row.get('uid') for row in self.retained if row.get('uid')}

    def _seat_aliases(self, seat):
        """Ledger owners that belong to a stable seat (role names or P slot)."""
        aliases = {seat}
        for role, pid in SCREEN_ROLE_PID.items():
            if pid == seat:
                aliases.add(role)
        return aliases

    def _retained_for(self, seat, zone):
        aliases = self._seat_aliases(seat)
        return [row for row in self.retained
                if row.get('seat') in aliases
                and str(row.get('zone') or '').upper() == zone]

    def _pending_for(self, seat, zone):
        aliases = self._seat_aliases(seat)
        return [row for row in self.pending
                if row.get('seat') in aliases
                and str(row.get('zone') or '').upper() == zone]

    def _reconcile(self, snapshot):
        """Compare CONFIRMED screen facts with the mirrored world.

        RETAINED/INFERRED/PENDING ledger entries are expected to differ from the
        confirmed screen rows (the card is known but was not read this frame),
        so they are reported in ``retained``/``pending`` instead of becoming
        DESYNC.  Only fields the constraint layer blocked but the world still
        holds are compared as mismatches, which is exactly how a refused write
        becomes an evidence-bound DESYNC.
        """
        world = self.world
        context = getattr(snapshot, 'context', None) or {}
        retained_uids = self._retained_uids()
        for role, pid in self.seat_map.items():
            slot = _slot(snapshot, role)
            if slot is None or pid not in world.players:
                continue
            player = world.players[pid]
            for name, attribute in (('hp', 'hp'), ('max_hp', 'max_hp'),
                                    ('armor', 'armor'), ('alive', 'alive'),
                                    ('faction', 'team')):
                fact = _fact(slot, name)
                if getattr(fact, 'status', None) != 'CONFIRMED':
                    continue
                if getattr(player, attribute) != fact.value:
                    self.mismatches.append({'field': f'{role}.{name}',
                                            'world': getattr(player, attribute),
                                            'screen': to_dict(fact.value),
                                            'frames': self._frames(slot, name)})
            general = _fact(slot, 'general')
            character = getattr(player, 'character', None)
            if (getattr(general, 'status', None) == 'CONFIRMED'
                    and character is not None
                    and character.template_id != general.value):
                self.mismatches.append({'field': f'{role}.general',
                                        'world': character.template_id,
                                        'screen': general.value,
                                        'frames': self._frames(slot, 'general')})
            count = _fact(slot, 'hand_count')
            if getattr(count, 'status', None) == 'CONFIRMED':
                actual = len(world.cards_in(pid, '手牌'))
                retained_own = self._retained_for(role, 'HAND')
                pending_own = self._pending_for(role, 'HAND')
                tolerance = len(retained_own) + len(pending_own)
                if role == self.own_seat:
                    tolerance += self.masked_own_cards
                if abs(actual - count.value) > tolerance:
                    self.mismatches.append({'field': f'{role}.hand_count',
                                            'world': actual, 'screen': count.value,
                                            'frames': self._frames(slot, 'hand_count')})
                elif actual != count.value:
                    self.retained.append({'seat': role, 'zone': 'HAND',
                                          'state': 'RETAINED',
                                          'detail': f'世界 {actual} 张 / 画面确认 {count.value} 张'})
            for name, zone in (('equipment', '装备区的牌'), ('judge_zone', '判定区的牌')):
                fact = _fact(slot, name)
                if getattr(fact, 'status', None) != 'CONFIRMED':
                    continue
                # Screen rows often carry only the card name (templates do not
                # always know the suit/rank), so compare the public identity:
                # which named cards sit in this zone, not their hidden print.
                expected = Counter(str(row.get('name')) for row in fact.value
                                   if isinstance(row, Mapping) and row.get('name'))
                actual = Counter(world.cards[uid].printed_name
                                 for uid in world.cards_in(pid, zone))
                extra = Counter()
                for uid in world.cards_in(pid, zone):
                    if uid in retained_uids:
                        extra[world.cards[uid].printed_name] += 1
                if expected == actual - extra:
                    if actual != expected:
                        self.retained.append({'seat': role, 'zone': zone,
                                              'state': 'RETAINED',
                                              'detail': '装备/判定区有台账保留牌'})
                    continue
                if expected != actual:
                    self.mismatches.append({'field': f'{role}.{name}',
                                            'world': sorted(actual.elements()),
                                            'screen': sorted(expected.elements()),
                                            'frames': self._frames(slot, name)})
        own = _slot(snapshot, self.own_seat)
        hand = _fact(own, 'hand')
        own_pid = self.seat_map.get(self.own_seat)
        if (getattr(hand, 'status', None) == 'CONFIRMED'
                and not self.masked_own_cards and own_pid in world.players
                and not self._retained_for(self.own_seat, 'HAND')):
            expected = Counter(self._face(card) for card in hand.value)
            actual = Counter(self._face(world.cards[uid])
                             for uid in world.cards_in(own_pid, '手牌'))
            if expected != actual:
                self.mismatches.append({'field': f'{self.own_seat}.hand',
                                        'world': sorted(actual.elements()),
                                        'screen': sorted(expected.elements()),
                                        'frames': self._frames(own, 'hand')})
        turn = context.get('turn') or {}
        if turn.get('status') == 'CONFIRMED':
            expected = self.seat_map.get(turn.get('value'))
            if world.turn_state.get('actor') != expected:
                self.mismatches.append({'field': 'turn', 'world': world.turn_state.get('actor'),
                                        'screen': expected, 'frames': []})
        phase = context.get('phase') or {}
        if phase.get('status') == 'CONFIRMED':
            if world.phase_state.get('phase') != phase.get('value'):
                self.mismatches.append({'field': 'phase',
                                        'world': world.phase_state.get('phase'),
                                        'screen': phase.get('value'), 'frames': []})

    # ---- decision --------------------------------------------------------
    def _decision_signature(self):
        """Hand faces and HP are part of the cache key.

        ``revision`` already changes when the mirrored world changes, but the
        specification requires the cache to be keyed by the visible hand and HP
        as well, so a stale decision can never be reused after a re-read.
        """
        snapshot = self.snapshot
        own = _slot(snapshot, self.own_seat)
        hand = self._confirmed(own, 'hand') or ()
        faces = tuple(sorted(tuple(self._face(card)) for card in hand))
        hp = []
        for seat in PLAYER_SLOTS:
            value = self._confirmed(_slot(snapshot, seat), 'hp')
            if value is not None:
                hp.append((seat, value))
        return faces, tuple(hp)

    def _choose_action(self, actor):
        """选动作：默认 RealtimeSearch；SGS_ALGORITHM=1 时走 算法包.suggest 同源策略。

        算法包只做决策、不改世界，返回值一定来自 GameWorld.legal_actions；
        它内部再委托 决策引擎.play_policy 评分并做合法性回退。
        """
        actions = list(self.world.legal_actions(actor) or ())
        if not actions:
            raise ValueError('empty_legal_actions')
        if os.environ.get('SGS_ALGORITHM') == '1':
            agent = getattr(self, '_algorithm_agent', None)
            if agent is None:
                from 算法包 import build
                agent = build(budget_ms=4000, record=False)
                self._algorithm_agent = agent
            action, report = agent.choose(self.world, actor, actions)
            info = {
                'source': 'ALGORITHM_PACKAGE',
                'policy': report.get('policy'),
                'base_source': report.get('source'),
                'elapsed_ms': report.get('elapsed_ms'),
                'fallback': bool(report.get('fallback')),
                'chosen_type': report.get('chosen_type'),
                'base': report.get('base'),
            }
            return action, {'candidate_count': report.get('candidate_count')
                            or len(actions)}, info
        from 决策引擎.realtime_search import RealtimeSearch
        action, report = RealtimeSearch().choose(self.world, actor)
        return action, report, {'source': 'REALTIME_SEARCH'}

    # 用户设计：决策的前提不是“我的出牌/弃牌阶段”，而是“当前是否存在
    # 我可以操作的窗口”。窗口可能出现在别人回合（响应/濒死/技能触发）。
    WINDOW_LABELS = {
        'PLAY_PHASE': '我的出牌阶段',
        'DISCARD_PHASE': '我的弃牌阶段',
        'RESPONSE': '响应窗口（别人回合内也可出现）',
        'DYING': '濒死求桃窗口',
        'TRIGGER': '技能触发窗口',
        'SKILL': '技能发动窗口',
        'DECISION': '引擎待决策窗口',
    }

    def _own_world_player(self):
        """自己对应的世界玩家：兼容 seat_map 以世界玩家或屏幕角色为键。"""
        own = self.own_seat
        if own in self.seat_map:
            return self.seat_map[own]
        if 'SELF' in self.seat_map:
            return self.seat_map['SELF']
        if own in set(self.seat_map.values()):
            return own
        return None

    def _world_player_for_slot(self, slot):
        """屏幕/世界槽位 → 世界玩家（兼容两种 seat_map 方向）。"""
        if not slot:
            return None
        if slot in self.seat_map:
            return self.seat_map[slot]
        if slot in set(self.seat_map.values()):
            return slot
        return None

    def _operation_window(self, observation=None, world=None):
        """用正式世界判断“现在轮到我操作的窗口”，而不是只看阶段。

        引擎知道每个时机谁有合法技能/牌可用；这里只取正式世界的待处理
        窗口与合法动作，不构造任何动作。返回：
            active / kind / label_zh / legal_count / skill_opportunities /
            actor_turn / phase / turn_actor
        """
        world = world if world is not None else self.world
        own_pid = self._own_world_player()
        result = {'active': False, 'kind': None, 'label_zh': '',
                  'legal_count': 0, 'skill_opportunities': [],
                  'actor_turn': False, 'phase': None, 'turn_actor': None,
                  'pending_windows': [], 'action_types': [],
                  'needs_hand': False}
        if world is None or own_pid is None:
            return result
        try:
            obs = observation if isinstance(observation, Mapping) else world.observe(own_pid)
        except Exception:
            obs = {}
        try:
            actions = list(world.legal_actions(own_pid) or ())
        except Exception:
            actions = []
        result['legal_count'] = len(actions)
        card_types = {'USE_CARD', 'PLAY_CARD', 'RESPOND', 'DISCARD',
                      'REPOND', 'SELECT_CARD'}
        types = sorted({str(a.get('type')) for a in actions
                        if isinstance(a, Mapping)})
        result['action_types'] = types
        result['needs_hand'] = any(t in card_types for t in types) or any(
            isinstance(a, Mapping) and (a.get('parameters') or {}).get('uid')
            for a in actions)
        # 引擎的待处理窗口（响应/濒死/决策）—— 别人回合里也可能属于我。
        kinds = []
        try:
            for row in obs.get('response_windows') or ():
                if isinstance(row, Mapping) and row.get('responder') == own_pid:
                    kinds.append('RESPONSE')
            dying = obs.get('dying')
            if isinstance(dying, Mapping) and own_pid in (dying.get('responders') or ()):
                kinds.append('DYING')
            choice = obs.get('decision_window') or {}
            if isinstance(choice, Mapping) and choice.get('owner') == own_pid:
                kinds.append('TRIGGER')
        except Exception:
            pass
        turn = (self.snapshot.context or {}).get('turn') if self.snapshot else {}
        phase = (self.snapshot.context or {}).get('phase') if self.snapshot else {}
        turn_actor = (self._world_player_for_slot((turn or {}).get('value'))
                      if (turn or {}).get('status') == 'CONFIRMED' else None)
        phase_value = ((phase or {}).get('value')
                       if (phase or {}).get('status') == 'CONFIRMED' else None)
        result['turn_actor'] = turn_actor
        result['phase'] = phase_value
        result['actor_turn'] = bool(turn_actor == own_pid)
        if not kinds and result['actor_turn']:
            if phase_value == 'PLAY':
                kinds.append('PLAY_PHASE')
            elif phase_value == 'DISCARD':
                kinds.append('DISCARD_PHASE')
        if kinds:
            result['active'] = True
            result['kind'] = kinds[0]
            result['label_zh'] = self.WINDOW_LABELS.get(kinds[0], kinds[0])
            result['pending_windows'] = kinds
        # 合法动作里能看到的技能名（只做事后证据核对用，不命令递牌）。
        skills = []
        for action in actions:
            if not isinstance(action, Mapping):
                continue
            if str(action.get('type')).upper() not in ('USE_SKILL', 'SKILL'):
                continue
            params = action.get('parameters') or {}
            name = (params.get('skill') or params.get('skill_name')
                    or params.get('name'))
            if name:
                skills.append(str(name))
        result['skill_opportunities'] = sorted(set(skills))
        # 没有待处理窗口但引擎给了合法动作：视为“引擎待决策窗口”。
        if not result['active'] and actions and result['actor_turn']:
            result['active'] = True
            result['kind'] = 'DECISION'
            result['label_zh'] = self.WINDOW_LABELS['DECISION']
            result['pending_windows'] = ['DECISION']
        return result

    def decide(self, *, hand_complete=True, constraints=None):
        constraints = constraints if constraints is not None else self.constraints
        if self.identity_unresolved or self.status == 'IDENTITY_UNRESOLVED':
            return {'status': 'IDENTITY_UNRESOLVED',
                    'reason': self.reason,
                    'missing_generals': [seat for seat in self.identity_evidence
                                         if seat not in self.generals],
                    'identity_evidence': {seat: list(frames)
                                          for seat, frames in self.identity_evidence.items()},
                    'revision': self.revision}
        if self.world is None:
            return {'status': self.status, 'reason': self.reason,
                    'revision': self.revision}
        if self.status == 'DESYNC' or self.mismatches:
            return {'status': 'DESYNC', 'reason': self.reason,
                    'mismatches': list(self.mismatches[:4]), 'revision': self.revision}
        if isinstance(constraints, dict) and (
                constraints.get('conflicts')
                or any(row.get('status') == 'CONFLICT'
                       for row in (constraints.get('blocked_fields') or {}).values())):
            return {'status': 'CONSTRAINT_BLOCKED',
                    'reason': '世界模型约束冲突，禁止决策',
                    'blocked_fields': dict(constraints.get('blocked_fields') or {}),
                    'conflicts': list(constraints.get('conflicts') or ())[:4],
                    'revision': self.revision}
        snapshot = self.snapshot
        critical_gaps = list(getattr(snapshot, 'critical_gaps', None) or ())
        # 对手的隐藏信息（手牌数/装备未知等）不影响“我方合法动作”的判定，
        # 只影响对局推演精度；真正会阻塞决策的是自己的字段与回合/阶段/窗口。
        own_pid = self._own_world_player()
        def _blocking_gap(gap):
            text = str(gap)
            if text in ('turn', 'phase', 'window'):
                return True
            if text.startswith('SELF.') or text.startswith('own.'):
                return True
            if own_pid and text.startswith(f'{own_pid}.'):
                return True
            # 对手“手牌数”是隐藏信息，未知只降低推演精度，不影响我方合法动作；
            # 其它字段（血量/存活/装备/武将）缺失仍然阻塞，保持安全契约。
            if text.endswith('.hand_count'):
                return False
            return True
        blocking_gaps = [gap for gap in critical_gaps if _blocking_gap(gap)]
        self.ignored_gaps = [gap for gap in critical_gaps
                             if not _blocking_gap(gap)]
        if blocking_gaps:
            return {'status': 'UNCONFIRMED_FIELDS',
                    'reason': '关键字段未确认：' + '、'.join(blocking_gaps[:4]),
                    'fields': list(blocking_gaps),
                    'ignored_fields': list(self.ignored_gaps[:8]),
                    'revision': self.revision}
        # 关键设计：操作的判据是“有没有属于我的操作窗口”，不是“是否我的
        # 出牌/弃牌阶段”。技能/响应/濒死可能出现在别人回合内，窗口由正式
        # 世界的待处理窗口 + 合法动作判定；识别层只提供窗口存在的证据。
        window_info = self._operation_window()
        self.operation_window = window_info
        evidence = getattr(self, 'window_evidence', None)
        context = getattr(snapshot, 'context', None) or {}
        ctx_window = context.get('window') or {}
        screen_window = (ctx_window.get('status') == 'CONFIRMED'
                         and ctx_window.get('value') not in (None,
                                                            'PHASE_ACTIVE_WINDOW'))
        engine_pending = any(kind in window_info.get('pending_windows') or ()
                             for kind in ('RESPONSE', 'DYING', 'TRIGGER', 'SKILL'))
        hint = ''
        if isinstance(evidence, Mapping):
            hint = str(evidence.get('prompt') or '')
            expected = '、'.join(str(x) for x in evidence.get('expected') or ())
            if expected:
                hint = (hint + '，需出：' + expected) if hint else ('需出：' + expected)
        if screen_window and not engine_pending:
            # 画面显示响应/濒死/技能窗口，但引擎镜像还没重建出这个窗口：
            # 只能等证据同步，不能拿当前阶段的合法动作去猜。
            return {'status': 'WAITING_WINDOW',
                    'reason': ('画面显示操作窗口（' + str(ctx_window.get('value'))
                               + '），但引擎镜像尚未重建该窗口'
                               + ('：' + hint if hint else '')),
                    'window': window_info, 'evidence': evidence,
                    'revision': self.revision}
        if not window_info.get('active'):
            return {'status': 'WAITING_WINDOW',
                    'reason': ('当前没有可操作的窗口：回合/阶段/响应/技能触发均未确认'
                               + ('；画面证据：' + hint if hint else '')),
                    'window': window_info, 'evidence': evidence,
                    'revision': self.revision}
        if engine_pending and not screen_window:
            return {'status': 'WAITING_WINDOW',
                    'reason': '引擎有待处理的响应/技能窗口，画面尚未确认',
                    'window': window_info, 'evidence': evidence,
                    'revision': self.revision}
        need_hand = bool(window_info.get('needs_hand'))
        if need_hand and not hand_complete:
            return {'status': 'HAND_INCOMPLETE',
                    'reason': '窗口“' + str(window_info.get('label_zh'))
                              + '”需要选手牌，但自己手牌尚未完整识别',
                    'window': window_info, 'revision': self.revision}
        if need_hand:
            own = _slot(snapshot, self.own_seat)
            hand_fact = _fact(own, 'hand')
            if (getattr(hand_fact, 'status', None) != 'CONFIRMED'
                    or self.masked_own_cards):
                return {'status': 'HAND_INCOMPLETE',
                        'reason': '窗口“' + str(window_info.get('label_zh'))
                                  + f'”需要选牌，但有 {self.masked_own_cards} 张手牌未识别',
                        'window': window_info, 'revision': self.revision}
        phase = context.get('phase') or {}
        actor = self.seat_map.get(self.own_seat)
        if actor is None:
            return {'status': 'WAITING_SEAT', 'reason': '自己座位未映射到世界玩家',
                    'revision': self.revision}
        hand_faces, hp = self._decision_signature()
        # revision 每帧镜像都会变；决策只需在世界命令/手牌/阶段变化时重算。
        # 用 world.commands 长度（正式世界状态版本）做缓存键，避免每帧跑
        # RealtimeSearch/算法包（实机每帧 130ms 的卡顿来源）。
        world_revision = len(getattr(self.world, 'commands', ()))
        key = (world_revision, phase.get('value'), actor, bool(hand_complete),
               hand_faces, hp)
        if self._decision_key == key and self._decision is not None:
            return self._decision
        try:
            action, report, decision_info = self._choose_action(actor)
        except ValueError as error:
            result = {'status': 'NO_ACTION', 'revision': self.revision,
                      'reason': f'正式世界没有可用合法动作：{error}'}
        else:
            card = self.world.cards.get((action.get('parameters') or {}).get('uid'))
            labels = {'END_PHASE': '结束阶段', 'PASS': '放弃', 'USE_CARD': '出牌'}
            label = card.printed_name if card else labels.get(action['type'], action['type'])
            result = {'status': 'WORLD_ACTION', 'revision': self.revision,
                      'world_revision': len(self.world.commands), 'actor': actor,
                      'canonical_action': action, 'action_label': label,
                      'candidate_count': report['candidate_count'],
                      'source': 'GAME_WORLD_LEGAL_ACTIONS',
                      'decision_source': decision_info.get('source'),
                      'window': window_info,
                      'window_evidence': evidence,
                      'algorithm': decision_info,
                      'unknown_aspects': list(self.unknown_aspects),
                      'reason': '正式世界已给出合法动作，等待界面动作映射'}
        self._decision, self._decision_key = result, key
        return result

    def replay_public_use(self, actor_slot, card_name, target_slots=()):
        """把画面已确认的“公开用牌”重放进镜像，让引擎进入待响应/触发窗口。

        只接受公开牌名（不用来猜隐藏牌）：从牌堆/偏移池取一张同名牌放进
        出牌者手牌后执行 use_card；失败则把牌放回原处并返回错误。
        这是“识别证据 → 引擎窗口”的桥：识别只需要证明某人公开使用了什么牌。
        """
        return self._replay_on(self.world, actor_slot, card_name, target_slots)

    def _replay_on(self, world, actor_slot, card_name, target_slots=(), *,
                   assume_actor_phase=False):
        actor = self._world_player_for_slot(actor_slot)
        if world is None or actor is None or not card_name:
            return {'ok': False, 'reason': '世界或出牌者未绑定'}
        targets = [self._world_player_for_slot(slot) for slot in target_slots
                   if self._world_player_for_slot(slot) is not None]
        if assume_actor_phase:
            world.turn_state['actor'] = actor
            world.phase_state['phase'] = 'PLAY'
        zones = world.zones
        origin_zone = None
        uid = None
        for zone_name in (('DRAW_PILE', None, None), ('DRAW_OFFSET', None, None)):
            for candidate in zones.get(zone_name) or ():
                card = world.cards.get(candidate)
                if getattr(card, 'printed_name', None) == card_name:
                    uid, origin_zone = candidate, zone_name
                    break
            if uid:
                break
        if uid is None:
            return {'ok': False, 'reason': f'牌堆里找不到公开牌 {card_name}'}
        zones[origin_zone].remove(uid)
        hand = zones.setdefault(('HAND', actor, None), [])
        hand.append(uid)
        try:
            world.command('use_card', player=actor, uid=uid, targets=targets)
        except Exception as error:
            try:
                hand.remove(uid)
                zones[origin_zone].append(uid)
            except Exception:
                pass
            return {'ok': False, 'reason': f'{type(error).__name__}: {error}'}
        try:
            observation = world.observe(self._own_world_player())
            windows = [row for row in (observation.get('response_windows') or ())
                       if isinstance(row, Mapping)]
            legal = []
            own_pid = self._own_world_player()
            if own_pid:
                legal = list(world.legal_actions(own_pid) or ())
        except Exception:
            windows, legal = [], []
        return {'ok': True, 'applied_uid': uid, 'actor': actor,
                'targets': targets, 'response_windows': windows,
                'legal_count': len(legal),
                'window': self._operation_window(),
                'reason': '公开用牌已重放进镜像'}

    def decide_from_replayed_use(self, actor_slot, card_name, target_slots=()):
        """用“公开用牌”重放出的**探测世界**来决定响应/触发窗口的动作。

        识别已确认某人公开使用了某张牌；在 world 的 deepcopy 上重放这张牌，
        引擎会生成响应/触发窗口并给出合法动作。探测世界与正式镜像隔离，
        决策不会污染镜像（不会造成 DESYNC），适合实机“证据 → 窗口决策”。
        """
        import copy
        if self.world is None:
            return {'status': self.status, 'reason': self.reason,
                    'revision': self.revision}
        try:
            probe = copy.deepcopy(self.world)
        except Exception as error:
            return {'status': 'PROBE_FAILED',
                    'reason': f'世界探测副本失败：{type(error).__name__}: {error}',
                    'revision': self.revision}
        replay = self._replay_on(probe, actor_slot, card_name, target_slots,
                                 assume_actor_phase=True)
        if not replay.get('ok'):
            return {'status': 'WAITING_WINDOW',
                    'reason': '公开用牌重放失败：' + str(replay.get('reason')),
                    'replay': replay, 'revision': self.revision}
        window_info = self._operation_window(world=probe)
        self.operation_window = window_info
        evidence = getattr(self, 'window_evidence', None)
        own_pid = self._own_world_player()
        if not window_info.get('active') or own_pid is None:
            return {'status': 'WAITING_WINDOW',
                    'reason': '重放公开用牌后，引擎没有给出属于我的操作窗口',
                    'window': window_info, 'replay': replay,
                    'evidence': evidence, 'revision': self.revision}
        try:
            actions = list(probe.legal_actions(own_pid) or ())
            if not actions:
                raise ValueError('empty_legal_actions')
            if os.environ.get('SGS_ALGORITHM') == '1':
                from 算法包 import build
                agent = getattr(self, '_probe_algorithm_agent', None)
                if agent is None:
                    agent = build(budget_ms=4000, record=False)
                    self._probe_algorithm_agent = agent
                action, report = agent.decide(probe.observe(own_pid), actions)
                decision_source = 'ALGORITHM_PACKAGE'
            else:
                from 决策引擎.realtime_search import RealtimeSearch
                action, report = RealtimeSearch().choose(probe, own_pid)
                decision_source = 'REALTIME_SEARCH'
        except Exception as error:
            return {'status': 'NO_ACTION',
                    'reason': f'重放世界窗口动作失败：{type(error).__name__}: {error}',
                    'window': window_info, 'replay': replay,
                    'revision': self.revision}
        card = probe.cards.get((action.get('parameters') or {}).get('uid'))
        labels = {'END_PHASE': '结束阶段', 'PASS': '放弃', 'RESPOND': '响应',
                  'USE_CARD': '出牌', 'USE_SKILL': '发动技能'}
        label = (getattr(card, 'printed_name', None)
                 or labels.get(action.get('type'), action.get('type')))
        return {'status': 'WORLD_ACTION', 'revision': self.revision,
                'actor': own_pid, 'canonical_action': action,
                'action_label': label,
                'candidate_count': len(actions),
                'source': 'REPLAYED_PUBLIC_USE',
                'decision_source': decision_source,
                'window': window_info, 'window_evidence': evidence,
                'probe': True,
                'replay': {'actor': replay.get('actor'),
                           'card': card_name,
                           'targets': replay.get('targets'),
                           'response_windows': len(replay.get('response_windows') or ())},
                'reason': '公开用牌重放后引擎给出窗口动作（探测世界，不改镜像）'}

    # ---- reporting -------------------------------------------------------
    def expected_activations(self, events=(), *, requested=()):
        """L1 侧回答“此刻谁能发动什么”。

        时机知识属于世界模型（技能 IR 的 timing），不属于识别层；识别只负责
        提供“画面里出现了哪个技能名”的证据。这里把已确认事件 + 世界状态
        （回合/阶段/存活/座位映射）交给时机推导，输出候选集合。
        """
        from sgs_core.state import timing_expect
        templates = {}
        for role, pid in (self.seat_map or {}).items():
            template = (self.generals or {}).get(role)
            if template:
                templates[pid] = template
        if not templates:
            return []
        alive = {}
        for pid in templates:
            player = (self.world.players.get(pid)
                      if self.world is not None else None)
            alive[pid] = bool(getattr(player, 'alive', True))
        actor = None
        phase = None
        if self.world is not None:
            actor = (getattr(self.world, 'turn_state', {}) or {}).get('actor')
            phase = (getattr(self.world, 'phase_state', {}) or {}).get('phase')
        return timing_expect.expected_skills(
            {'actor': actor, 'phase': phase, 'alive': alive,
             'requested': [str(name) for name in (requested or ()) if name],
             'templates': templates},
            events=events)

    def report(self):
        snapshot = self.snapshot
        decision = self._decision
        slots = getattr(snapshot, 'slots', None) or {}
        constraint_report = self.constraints
        return {
            'schema_version': 'screen-world-session/1.0',
            'session_id': self.session_id,
            'ruleset_version': self.ruleset_version,
            'status': self.status,
            'reason': self.reason,
            'revision': self.revision,
            'world_revision': len(getattr(self.world, 'commands', ())) if self.world is not None else 0,
            'own_seat': self.own_seat,
            'own_seat_number': self.own_seat_number,
            'seat_source': 'DRAFT' if self.own_seat_number else 'RELATIVE_TURN_ORDER',
            'seat_map': dict(self.seat_map),
            'identity': {role: {'template_id': tid,
                                'world_player': self.seat_map.get(role)}
                         for role, tid in self.generals.items()},
            'identity_unresolved': bool(self.identity_unresolved),
            'missing_generals': [seat for seat in slots if seat not in self.generals],
            'identity_evidence': {seat: list(frames)
                                  for seat, frames in (self.identity_evidence or {}).items()},
            'identity_wait_frames': self.identity_wait_frames,
            'skills': (self.skill_view.describe()
                       if self.skill_view is not None else {}),
            'turn_order': list(self.cycle or ()),
            'critical_gaps': list(getattr(snapshot, 'critical_gaps', None) or ()),
            'blocking_fields': list(getattr(snapshot, 'blocking_fields', None) or ()),
            'mismatches': list(self.mismatches[:8]),
            'unresolved_faces': list(self.unresolved[:8]),
            'retained': list(self.retained[:12]),
            'pending': list(self.pending[:12]),
            'constraints': ({'status': constraint_report.get('status'),
                             'counts': dict(constraint_report.get('counts') or {}),
                             'blocked_fields': dict(
                                 constraint_report.get('blocked_fields') or {})}
                            if isinstance(constraint_report, dict) else None),
            'own_hand_masked': self.masked_own_cards,
            'unknown_aspects': list(self.unknown_aspects),
            'aligned': list(self.aligned),
            'events': list(self.events_verified),
            'decision': ({'status': decision.get('status'),
                          'label': decision.get('action_label'),
                          'candidate_count': decision.get('candidate_count')}
                         if decision else None),
            'observations': self._observation_summary(),
        }

    def _observation_summary(self):
        ledger = getattr(self, 'observations', None)
        if ledger is None:
            return {}
        fuzzy = [card for card in ledger.fuzzy.values() if card.count > 0]
        return {
            'facts': len(ledger.facts),
            'confirmed': len(ledger.confirmed_facts()),
            'pending': len(ledger.pending_facts()),
            'fuzzy_cards': len(fuzzy),
            'unknown_hand_cards': sum(card.count for card in fuzzy
                                      if card.zone == 'HAND'),
            'reconcile_pending': len(ledger.reconcile_issues),
            'deck_screen': (self._last_deck_issue or {}).get('screen_count'),
            'deck_engine': (self._last_deck_issue or {}).get('engine_count'),
            'deck_delta': (self._last_deck_issue or {}).get('delta'),
            'deck_offset': self._deck_offset,
            'use_facts': sum(1 for fact in ledger.facts
                             if fact.kind == 'use_card'),
            'skill_facts': sum(1 for fact in ledger.facts
                               if fact.kind == 'skill'),
            'targeted_facts': sum(1 for fact in ledger.facts
                                  if fact.kind in ('use_card', 'skill')
                                  and fact.target_seats),
        }
