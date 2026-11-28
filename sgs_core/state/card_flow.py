"""Cross-frame card flow ledger.

Screen recognition loses cards: a card can vanish for one frame, an equipment
row can still be animating, a conversion material can be clicked before the
result is drawn.  This ledger keeps one persistent record per physical card and
resolves disappearances with rule evidence (card model + phase + target arrow +
hand-count change), instead of treating "not seen" as "gone".
"""
from __future__ import annotations
from sgs_core.paths import PROJECT_ROOT  # noqa: E402

import json
from collections import Counter
from pathlib import Path

ROOT = PROJECT_ROOT
CATALOG = ROOT / '卡牌数据' / 'golden_2v2.json'

HAND = 'HAND'
EQUIPMENT = 'EQUIPMENT'
JUDGE = 'JUDGE'
DISCARD = 'DISCARD'
DRAW = 'DRAW'
PROCESSING = 'PROCESSING'
PENDING = 'PENDING'
UNKNOWN = 'UNKNOWN'

CONFIRMED = 'CONFIRMED'
INFERRED = 'INFERRED'
RETAINED = 'RETAINED'

ZONE_NAMES = {HAND: '手牌', EQUIPMENT: '装备区', JUDGE: '判定区',
              DISCARD: '弃牌堆', DRAW: '牌堆', PROCESSING: '处理区',
              PENDING: '去向待确认', UNKNOWN: '未知'}
SLOT_NAMES = {'weapon': '武器', 'armor': '防具',
              'offensive_mount': '坐骑(-1)', 'defensive_mount': '坐骑(+1)'}
ROLES = ('TOP', 'LEFT', 'RIGHT', 'SELF')


def _load_deck():
    data = json.loads(CATALOG.read_text(encoding='utf8'))
    copies = {}
    for copy in data['copies']:
        copies[copy['catalog_copy_id']] = {
            'uid': copy['catalog_copy_id'],
            'name': copy['printed_name'],
            'suit': copy['printed_suit'],
            'rank': copy['printed_rank'],
        }
    return copies


def _rule(name):
    try:
        from 世界模型.card_models import rule_for
        return rule_for(name) or {}
    except Exception:
        return {}


def _equip_slot(name):
    for effect in _rule(name).get('effects') or ():
        if effect.get('op') == 'EQUIP' and effect.get('slot'):
            return effect['slot']
    return None


def _is_delayed(name):
    rule = _rule(name)
    if rule.get('delayed'):
        return True
    return any(effect.get('to') == 'TARGET_JUDGE'
               for effect in rule.get('effects') or ())


def _face(card):
    if not isinstance(card, dict):
        return None
    name, suit, rank = card.get('name'), card.get('suit'), card.get('rank')
    if not name or not suit or rank in (None, ''):
        return None
    return name, suit, int(rank)


def _row_face(card):
    """Board rows may know only the printed name; keep that partial face."""
    if not isinstance(card, dict):
        return None
    name, suit, rank = card.get('name'), card.get('suit'), card.get('rank')
    if not name:
        return None
    try:
        rank = int(rank) if rank not in (None, '') else None
    except (TypeError, ValueError):
        rank = None
    return name, suit or None, rank


def _match(entry, face):
    """A partial face (None components) still identifies an entry."""
    for key, value in zip(('name', 'suit', 'rank'), face):
        if value is not None and entry.get(key) != value:
            return False
    return True


def _face_key(entry):
    if not entry.get('name') or not entry.get('suit') or entry.get('rank') in (None, ''):
        return None
    return entry['name'], entry['suit'], int(entry['rank'])


def _face_group(name, suit, rank):
    """Stable equivalence group for the same printed face (multiple copies)."""
    if not name:
        return None
    return f'{name}|{suit or ""}|{rank if rank is not None else ""}'


class CardFlowLedger:
    """Persistent physical-card ledger with clue-resolved transitions."""

    def __init__(self, own_role='SELF'):
        self.own_role = own_role
        self.deck = _load_deck()
        self.reset()

    def reset(self):
        self.entries = {}
        for uid, card in self.deck.items():
            self.entries[uid] = {
                'uid': uid, 'name': card['name'], 'suit': card['suit'],
                'rank': card['rank'], 'zone': DRAW, 'owner': None,
                'state': 'DECK', 'slot': None, 'clue': None,
                'selected': False, 'preview': False, 'pos': None,
                'equivalence_group': _face_group(card['name'], card['suit'],
                                                 card['rank']),
                'seen_frame': 0, 'since': 0,
            }
        self.transitions = []
        self.pending = []
        self.conversions = []
        self._sequence = 0
        self._frame = 0
        self._last_material_uses = 0
        self._expected_hand = None
        self._raw_hand_complete = False
        self._last_signature = None

    # ---- public view ----------------------------------------------------
    def hand_view(self):
        rows = [e for e in self.entries.values()
                if e['zone'] == HAND and e['owner'] == self.own_role]
        rows.sort(key=lambda e: (e['pos'] or (999, 999), e['uid']))
        return [self._view(e) for e in rows]

    def zones(self, seat_map):
        """Physical cards grouped as ``{(zone, world_player, special): [uid]}``.

        ``seat_map`` must translate a ledger owner (screen role
        ``TOP/LEFT/SELF/RIGHT``) to a world player id (``P1..P4``); the world
        session passes exactly that mapping.  Owners that cannot be translated
        are skipped (never guessed).  ``DISCARD``/``PENDING`` cards are returned
        under the shared piles so they can never fall back into the deck.
        """
        result = {}
        for entry in self.entries.values():
            if entry['state'] not in (CONFIRMED, INFERRED, RETAINED, PENDING):
                continue
            if entry['zone'] == PENDING:
                # Destination unknown: keep the physical card out of the deck.
                result.setdefault(('PROCESSING', None, None), []).append(entry['uid'])
                continue
            if entry['zone'] == DISCARD:
                # A card inferred out of a zone must not fall back to the deck.
                result.setdefault(('DISCARD_PILE', None, None), []).append(entry['uid'])
                continue
            if entry['zone'] not in (HAND, EQUIPMENT, JUDGE):
                continue
            pid = seat_map.get(entry['owner'])
            if not pid:
                continue
            result.setdefault((entry['zone'], pid, None), []).append(entry['uid'])
        return result

    def nonconfirmed(self):
        """Ledger cards kept but not confirmed this frame (for audits/tests)."""
        rows = []
        for entry in self.entries.values():
            if entry['state'] not in (INFERRED, RETAINED, PENDING):
                continue
            rows.append({'uid': entry['uid'], 'name': entry.get('name'),
                         'suit': entry.get('suit'), 'rank': entry.get('rank'),
                         'owner': entry.get('owner'), 'zone': entry.get('zone'),
                         'state': entry['state'], 'clue': entry.get('clue')})
        return rows

    def compact(self):
        hand = self.hand_view()
        equipment = {role: [] for role in ROLES}
        judge = {role: [] for role in ROLES}
        for entry in self.entries.values():
            if entry['state'] not in (CONFIRMED, INFERRED, RETAINED):
                continue
            if entry.get('owner') not in ROLES:
                continue
            if entry['zone'] == EQUIPMENT:
                equipment[entry['owner']].append(self._view(entry))
            elif entry['zone'] == JUDGE:
                judge[entry['owner']].append(self._view(entry))
        known = all(row.get('name') and row.get('suit') and row.get('rank') for row in hand)
        expected = self._expected_hand
        complete = known and (expected is None or len(hand) == expected)
        return {
            'hand': hand,
            'hand_count': len(hand),
            'hand_expected': expected,
            'hand_complete': complete,
            'hand_known_complete': complete,
            'equipment': equipment,
            'judge': judge,
            'pending': list(self.pending[-40:]),
            'transitions': list(self.transitions[-200:]),
            'conversions': list(self.conversions[-40:]),
        }

    # ---- per-frame observation -----------------------------------------
    def observe(self, frame, snapshot=None):
        self._frame += 1
        frame_no = frame.get('number') or self._frame
        seen = set()
        previous_hand = [e for e in self.entries.values()
                         if e['zone'] == HAND and e['owner'] == self.own_role
                         and e['state'] != PENDING]
        previous_count = len(previous_hand)

        # Roll back an inferred move if the card is visibly back in hand.
        self._rollback_inferred(frame)

        # 1. own hand faces
        hand_cards = [card for card in frame.get('hand') or ()
                      if _face(card) and card.get('status') == 'RECOGNIZED']
        for card in hand_cards:
            uid = self._bind(card, HAND, self.own_role,
                             pos=(card.get('left'), card.get('top')), taken=seen)
            entry = self.entries[uid]
            entry.update(zone=HAND, owner=self.own_role, state=CONFIRMED,
                         selected=bool(card.get('selected')),
                         preview=False, seen_frame=frame_no,
                         pos=(card.get('left'), card.get('top')), clue='SEEN')
            seen.add(uid)

        previews = [card for card in frame.get('equipped_previews') or () if _face(card)]
        for card in previews:
            uid = self._bind(card, HAND, self.own_role,
                             pos=(card.get('left'), card.get('top')), taken=seen)
            entry = self.entries[uid]
            entry.update(zone=HAND, owner=self.own_role, state=CONFIRMED,
                         preview=True, selected=True, seen_frame=frame_no,
                         pos=(card.get('left'), card.get('top')), clue='EQUIP_PREVIEW')
            seen.add(uid)

        # 2. visible equipment / judge rows
        for role, player in (frame.get('board') or {}).items():
            for field, zone in (('equipment', EQUIPMENT), ('judge_zone', JUDGE)):
                for row in player.get(field) or ():
                    face = _row_face(row)
                    if face is None:
                        continue
                    uid = self._bind(row, zone, role, taken=seen)
                    entry = self.entries[uid]
                    prior_zone, prior_state = entry['zone'], entry['state']
                    entry.update(zone=zone, owner=role, state=CONFIRMED,
                                 slot=row.get('slot') or entry.get('slot'),
                                 seen_frame=frame_no, clue='SEEN')
                    seen.add(uid)
                    if prior_state in (PENDING, INFERRED) and prior_zone != zone:
                        self._transition(entry, prior_zone, zone, role,
                                         'ROW_CONFIRMED', CONFIRMED)

        # 3. hand count and disappearances
        badge = frame.get('own_hand_count_badge')
        self._raw_hand_complete = bool(frame.get('hand_complete'))
        if badge is not None:
            expected = int(badge)
        elif self._raw_hand_complete:
            expected = len(hand_cards) + len(previews)
        else:
            expected = None
        self._expected_hand = expected
        missing = [e for e in previous_hand if e['uid'] not in seen]
        left_count = max(0, previous_count - expected) if expected is not None else 0
        if expected is None:
            left_count = 0
        leaving = self._choose_leaving(missing, left_count, expected, hand_cards)
        for entry in missing:
            if entry['uid'] in leaving:
                self._resolve_departure(entry, frame, frame_no)
            else:
                entry.update(zone=HAND, owner=self.own_role, state=RETAINED,
                             seen_frame=frame_no, clue='UNOBSERVED_RETAINED')

        # 3b. never show more hand cards than the badge; an unseen surplus must
        # have left, so resolve it instead of silently inflating the hand.
        if expected is not None:
            current = [e for e in self.entries.values()
                       if e['zone'] == HAND and e['owner'] == self.own_role]
            surplus = len(current) - expected
            if surplus > 0:
                stale = [e for e in current if e['uid'] not in seen]
                stale.sort(key=lambda e: (e['state'] != RETAINED,
                                          e['seen_frame'], e['uid']))
                for entry in stale[:surplus]:
                    self._resolve_departure(entry, frame, frame_no)

        # 3c. If the badge is still smaller than the faces read this frame, the
        # badge is authoritative (it is the same source the stable layer and the
        # world use).  The least-supported seen cards are downgraded to PENDING
        # with an explicit reason; they are not dropped, not renamed, and can be
        # rebound as known hand cards once the badge/recognition agrees again.
        if expected is not None:
            current = [e for e in self.entries.values()
                       if e['zone'] == HAND and e['owner'] == self.own_role]
            surplus = len(current) - expected
            if surplus > 0:
                ranked = sorted(
                    [e for e in current if e['uid'] in seen],
                    key=lambda e: (not e.get('selected'), not e.get('preview'),
                                   -int(e.get('seen_frame') or 0), e['uid']))
                for entry in ranked[:surplus]:
                    prior = entry['zone']
                    entry.update(zone=PENDING, state=PENDING,
                                 clue='BADGE_BELOW_SEEN_HAND',
                                 seen_frame=frame_no)
                    self._note_pending(entry, frame_no, prior,
                                       'BADGE_BELOW_SEEN_HAND',
                                       [DISCARD, EQUIPMENT, JUDGE])
                    self._transition(entry, prior, PENDING, self.own_role,
                                     'BADGE_BELOW_SEEN_HAND', PENDING)

        # 4. draw evidence: a face that was in the deck and is now in hand
        for uid in seen:
            entry = self.entries[uid]
            if entry['zone'] == HAND and entry['state'] == CONFIRMED:
                if entry.get('clue') == 'SEEN' and entry['uid'] not in {e['uid'] for e in previous_hand}:
                    prior = entry.get('_prior_zone') or DRAW
                    if prior in (DRAW, DISCARD, PENDING):
                        self._transition(entry, prior, HAND, self.own_role,
                                         'NEW_HAND_FACE', CONFIRMED)

        # 5. keep unseen equipment / judge cards instead of deleting them
        confirmed = self._confirmed_rows(snapshot)
        for entry in list(self.entries.values()):
            if entry['zone'] in (EQUIPMENT, JUDGE) and entry['uid'] not in seen:
                names = confirmed.get((entry['zone'], entry['owner']))
                if names is not None and entry.get('name') not in names:
                    # A confirmed public row list no longer holds this card.
                    prior = entry['zone']
                    entry.update(zone=PENDING, state=PENDING, clue='ROW_REMOVED')
                    self._note_pending(entry, frame_no, prior, 'ROW_REMOVED', [DISCARD])
                    self._transition(entry, prior, PENDING, entry.get('owner'),
                                     'ROW_REMOVED', PENDING)
                    continue
                if entry['state'] in (CONFIRMED, INFERRED):
                    if frame_no - entry['seen_frame'] > 90:
                        prior = entry['zone']
                        entry.update(zone=PENDING, state=PENDING,
                                     clue='UNOBSERVED_TIMEOUT')
                        self._note_pending(entry, frame_no, prior, 'UNOBSERVED_TIMEOUT',
                                           [DISCARD])
                        self._transition(entry, prior, PENDING, entry.get('owner'),
                                         'UNOBSERVED_TIMEOUT', PENDING)
                    else:
                        entry['state'] = RETAINED
                        entry['clue'] = 'UNOBSERVED_RETAINED'
            entry.pop('_prior_zone', None)

        # 6. conversions
        self._observe_conversion(frame, frame_no)
        return self.compact()

    # ---- binding --------------------------------------------------------
    def _bind(self, card, zone, owner, pos=None, taken=()):
        face = _row_face(card) if zone in (EQUIPMENT, JUDGE) else _face(card)
        if face is None:
            return self._unknown_slot()
        candidates = [e for e in self.entries.values()
                      if _match(e, face) and e['uid'] not in taken
                      and (e['zone'] == zone or e['state'] in (PENDING, INFERRED))]
        # A face may have several physical copies.  Copies of one printed face
        # form an equivalence group: the exact uid may change when two identical
        # cards swap places, but a bound copy must not drift between other
        # faces, and same-position reads keep their physical identity.
        group = _face_group(*face)
        for entry in candidates:
            entry.setdefault('equivalence_group', group)
        if zone == HAND and pos and pos[0] is not None:
            near = [e for e in candidates
                    if e['zone'] == HAND and e.get('pos')
                    and abs(e['pos'][0] - pos[0]) <= 6]
            if near:
                near.sort(key=lambda e: (e.get('equivalence_group') != group,
                                         e['uid']))
                return near[0]['uid']
        if candidates:
            candidates.sort(key=lambda e: (e.get('equivalence_group') != group,
                                           e['zone'] != zone,
                                           e['state'] != CONFIRMED,
                                           e['uid']))
            return candidates[0]['uid']
        # a face may have several physical copies; take the first free one
        free = [e for e in self.entries.values()
                if _match(e, face) and e['uid'] not in taken
                and e['zone'] in (DRAW, DISCARD)]
        if free:
            free.sort(key=lambda e: (e.get('equivalence_group') != group,
                                     e['zone'] != DRAW, e['uid']))
            uid = free[0]['uid']
            self.entries[uid]['_prior_zone'] = free[0]['zone']
            return uid
        # completely unknown face (virtual or not in this deck): keep a slot
        uid = f'unknown:{self._frame}:{len(self.entries)}'
        self.entries[uid] = {
            'uid': uid, 'name': face[0], 'suit': face[1], 'rank': face[2],
            'zone': zone, 'owner': owner, 'state': CONFIRMED, 'slot': None,
            'clue': 'NOT_IN_DECK', 'selected': False, 'preview': False,
            'pos': pos, 'seen_frame': self._frame, 'since': self._frame,
            'equivalence_group': group,
        }
        return uid

    def _unknown_slot(self):
        uid = f'unknown:{self._frame}:{len(self.entries)}'
        self.entries[uid] = {
            'uid': uid, 'name': None, 'suit': None, 'rank': None,
            'zone': HAND, 'owner': self.own_role, 'state': UNKNOWN,
            'slot': None, 'clue': 'NO_FACE', 'selected': False, 'preview': False,
            'pos': None, 'seen_frame': self._frame, 'since': self._frame,
            'equivalence_group': None,
        }
        return uid

    # ---- departure resolution ------------------------------------------
    def _choose_leaving(self, missing, left_count, expected, hand_cards):
        if left_count <= 0 or not missing:
            return set()
        # Selected/preview cards first: they are the ones the player acted on.
        ordered = sorted(missing, key=lambda e: (not e.get('preview'),
                                                 not e.get('selected'), e['uid']))
        chosen = [e['uid'] for e in ordered[:left_count]]
        return set(chosen)

    def _resolve_departure(self, entry, frame, frame_no):
        name = entry.get('name')
        context = frame.get('turn_context') or {}
        phase = context.get('current_phase')
        targets = list(frame.get('selected_targets') or ())
        plan = frame.get('plan') or {}
        kind = plan.get('kind')
        requested = bool(frame.get('requested_response'))
        selected = bool(entry.get('selected') or entry.get('preview'))
        slot = _equip_slot(name) if name else None
        delayed = _is_delayed(name) if name else False
        discard_now = phase == 'DISCARD' or kind == 'DISCARD' or bool(frame.get('discard_count'))

        destination = None
        owner = self.own_role
        clue = None
        target = None
        if discard_now:
            destination, clue = DISCARD, 'DISCARD_PHASE'
        elif entry.get('preview') or (slot and selected):
            destination, clue = EQUIPMENT, 'CLICK_EQUIP'
        elif delayed and (selected or targets):
            destination = JUDGE
            target = targets[0] if targets else None
            owner = target or self.own_role
            clue = 'TARGET_JUDGE'
        elif selected and targets:
            destination, clue = DISCARD, 'CARD_TARGET'
            target = targets[0]
        elif requested:
            destination, clue = DISCARD, 'RESPONSE_WINDOW'
        if destination is None:
            entry.update(zone=PENDING, state=PENDING, owner=self.own_role,
                         clue='DESTINATION_UNKNOWN', seen_frame=frame_no)
            self._note_pending(entry, frame_no, HAND, 'DESTINATION_UNKNOWN',
                               self._possible(entry))
            self._append({
                'frame': frame_no, 'card': self._view(entry), 'from': HAND,
                'to': PENDING, 'owner': self.own_role, 'clue': 'NO_CLUE',
                'state': PENDING, 'reason': '没有点击/数量/阶段线索，保留去向待确认',
            })
            return
        entry.update(zone=destination, owner=owner, state=INFERRED,
                     slot=slot, seen_frame=frame_no, clue=clue)
        self._transition(entry, HAND, destination, owner, clue, INFERRED,
                         {'target': target} if target else None)

    def _possible(self, entry):
        name = entry.get('name')
        if not name:
            return []
        result = set()
        if _equip_slot(name):
            result.add(EQUIPMENT)
        if _is_delayed(name):
            result.add(JUDGE)
        result.add(DISCARD)
        return sorted(result)

    # ---- conversions ----------------------------------------------------
    def _observe_conversion(self, frame, frame_no):
        uses = int(frame.get('confirmed_material_uses') or 0)
        increased = uses > self._last_material_uses
        self._last_material_uses = uses
        prompt = frame.get('conversion_observation')
        if not isinstance(prompt, dict):
            return
        material = prompt.get('material_name')
        result = prompt.get('result_name')
        if not material or not result:
            return
        candidates = [e for e in self.entries.values()
                      if e.get('name') == material
                      and e['zone'] in (HAND, PENDING, PROCESSING)]
        if not candidates:
            return
        candidates.sort(key=lambda e: (not e.get('selected'), e['uid']))
        chosen = candidates[0]
        link = {'frame': frame_no, 'material_uid': chosen['uid'],
                'material': material, 'virtual': result,
                'source': prompt.get('source') or 'SCREEN_PROMPT',
                'state': CONFIRMED if increased else INFERRED}
        if not any(row['material_uid'] == chosen['uid'] and row['virtual'] == result
                   for row in self.conversions):
            self.conversions.append(link)
            self.conversions = self.conversions[-60:]
        if increased and chosen['zone'] == HAND:
            chosen.update(zone=DISCARD, state=INFERRED, clue='CONVERSION_MATERIAL')
            self._transition(chosen, HAND, DISCARD, self.own_role,
                             'CONVERSION_MATERIAL', INFERRED)
            virtual_uid = f'virtual:{self._frame}:{len(self.entries)}'
            self.entries[virtual_uid] = {
                'uid': virtual_uid, 'name': result, 'suit': None, 'rank': None,
                'zone': PROCESSING, 'owner': self.own_role, 'state': INFERRED,
                'slot': None, 'clue': 'CONVERSION_RESULT', 'selected': False,
                'preview': False, 'pos': None, 'seen_frame': frame_no,
                'since': frame_no,
            }

    # ---- helpers --------------------------------------------------------
    def _rollback_inferred(self, frame):
        hand_faces = {_face(c) for c in frame.get('hand') or ()} - {None}
        visible = {}
        for role, player in (frame.get('board') or {}).items():
            for field, zone in (('equipment', EQUIPMENT), ('judge_zone', JUDGE)):
                for row in player.get(field) or ():
                    face = _face(row)
                    if face:
                        visible[(zone, role, face)] = True
        for entry in self.entries.values():
            if entry['state'] != INFERRED or entry['zone'] not in (EQUIPMENT, JUDGE):
                continue
            face = _face_key(entry)
            if face in hand_faces and (entry['zone'], entry['owner'], face) not in visible:
                prior = entry['zone']
                entry.update(zone=HAND, owner=self.own_role, state=CONFIRMED,
                             clue='INFERRED_REVERTED')
                self._append({'frame': self._frame, 'card': self._view(entry),
                              'from': prior, 'to': HAND, 'owner': self.own_role,
                              'clue': 'CARD_BACK_IN_HAND', 'state': CONFIRMED,
                              'reason': '推断去向未出现，牌仍在手牌'})

    def _transition(self, entry, source, destination, owner, clue, state, extra=None):
        entry['since'] = self._frame
        row = {
            'frame': self._frame, 'card': self._view(entry),
            'from': source, 'to': destination, 'owner': owner,
            'clue': clue, 'state': state,
            'reason': f"{ZONE_NAMES.get(source, source)}→{ZONE_NAMES.get(destination, destination)}",
        }
        if extra:
            row.update(extra)
        self._append(row)

    def _note_pending(self, entry, frame_no, source, clue, possible):
        self.pending.append({
            'frame': frame_no, 'uid': entry['uid'], 'name': entry.get('name'),
            'suit': entry.get('suit'), 'rank': entry.get('rank'),
            'role': entry.get('owner'), 'from': source,
            'state': PENDING, 'clue': clue, 'possible': list(possible),
        })
        self.pending = self.pending[-80:]

    @staticmethod
    def _confirmed_rows(snapshot):
        """Rows confirmed by the previous stable snapshot, keyed by zone/role."""
        result = {}
        slots = getattr(snapshot, 'slots', None) or {}
        for role, slot in slots.items():
            fields = getattr(slot, 'fields', None) or {}
            for name, zone in (('equipment', EQUIPMENT), ('judge_zone', JUDGE)):
                fact = fields.get(name)
                if fact is None or getattr(fact, 'status', None) != 'CONFIRMED':
                    continue
                names = {row.get('name') for row in (fact.value or ())
                         if isinstance(row, dict) and row.get('name')}
                result[(zone, role)] = names
        return result

    def _append(self, row):
        self._sequence += 1
        row['sequence'] = self._sequence
        self.transitions.append(row)
        self.transitions = self.transitions[-300:]

    def _view(self, entry):
        left, top = (entry.get('pos') or (None, None))
        return {'uid': entry['uid'], 'name': entry.get('name'),
                'suit': entry.get('suit'), 'rank': entry.get('rank'),
                'zone': entry['zone'], 'owner': entry.get('owner'),
                'state': entry.get('state'), 'slot': entry.get('slot'),
                'clue': entry.get('clue'), 'selected': bool(entry.get('selected')),
                'preview': bool(entry.get('preview')),
                'equivalence_group': entry.get('equivalence_group'),
                'left': left, 'top': top,
                'center': [left, top] if left is not None and top is not None else None}
