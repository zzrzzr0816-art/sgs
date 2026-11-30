"""Bounded screen pilot: IR-based proposals, with client UI confirmation.

These are explicitly partial UI intents, not the world's canonical legal list.
The client must accept a use before the pilot records any gameplay success.

Every emitted ``CLICK`` plan carries a ``point_source`` derived from the current
frame: a confirmed hand/public card bbox, a confirmed seat target anchor (plus
optional target-line evidence), a recognized control centre, or an explicitly
documented fixed calibration for the draft confirm button. A click whose point
cannot be traced back to the frame becomes ``WAIT`` instead of a guessed point.
"""
from collections import Counter
from functools import lru_cache
import re
import time
import os

import numpy as np
from .action_clicker import (ActionClickRefused, classify_skill_trigger,
                             find_confirm, find_hand_card, plan_action_click)
from 决策引擎.play_policy import WEIGHTS
from 世界模型.card_models import rule_for
from sgs_core.decision.skills import FALLBACK_ACTIVE

FRAME_WIDTH, FRAME_HEIGHT = 431, 788
# Screen-seat id (stable snapshot P1..P4) -> screen seat role.
ROLE_BY_SCREEN_ID = {'P1': 'TOP', 'P2': 'LEFT', 'P3': 'SELF', 'P4': 'RIGHT'}
TARGET_ROLES = ('TOP', 'LEFT', 'RIGHT')
# Confirm buttons include skill wording; coordinates always come from controls.
CONFIRM_LABELS = ('确定', '出牌', '发动', '确定发动', '发动技能', '使用', '确认')
CANCEL_LABELS = ('取消', '不发动', '放弃', '取消发动')
PROMPT_STAGES = ('SKILL_PROMPT', 'PROMPT_PANEL', 'SELECT_CARD', 'SELECT_TARGET')
STEP_EXPECT = {'SELECT_CARD': 'CARD_SELECTED', 'SELECT_TARGET': 'TARGET_SELECTED',
               'CONFIRM': 'HAND_OR_STAGE_CHANGED', 'KEEP_HAND': 'STAGE_CHANGED',
               'END_PHASE': 'TURN_ENDED', 'PASS': 'STAGE_CHANGED',
               'SELECT_GENERAL_CARD': 'GENERAL_SELECTED',
               'CONFIRM_GENERAL': 'GENERAL_ENTERED', 'PICK_CARD': 'STAGE_CHANGED',
               'BACK_ROOM': 'STAGE_CHANGED', 'START_GAME': 'STAGE_CHANGED'}
_CN_NUM = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5,
           '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
_RESPONSE_PRIORITY = {'酒': 0, '杀': 1, '火杀': 2, '雷杀': 2, '闪': 1, '桃': 3}
_KEEP_VALUE = {'桃': 6, '闪': 4, '无懈可击': 4, '酒': 3}


def _keep_value(card):
    return _KEEP_VALUE.get(card.get('name'), 2)


def _pick_button(frame, labels):
    """Recognized button from frame['controls'] by label; never a fixed point."""
    controls = [c for c in (frame.get('controls') or ()) if isinstance(c, dict)]
    by_label = {}
    for control in controls:
        label = control.get('label_zh')
        if label and label not in by_label:
            by_label[label] = control
    for label in labels:
        control = by_label.get(label)
        if control is None or control.get('enabled') is False:
            continue
        if _clean_point(control.get('center')) is not None:
            return control
    return None


def _required_card_count(text):
    """Known card-count requirement from the prompt text ('' when absent)."""
    text = str(text or '')
    match = re.search(r'([0-9]+|[一二三四五六七八九十])\s*张', text)
    if match:
        raw = match.group(1)
        return int(raw) if raw.isdigit() else _CN_NUM.get(raw)
    if any(word in text for word in ('选择一张', '选一张', '弃一张', '弃置一张',
                                     '选择1张', '弃1张', '弃牌一张')):
        return 1
    return None


NULLIFICATION_CARD = '无懈可击'
CARD_USE_KEYWORDS = ('是否使用', '是否打出', '是否响应', '请出', '请打出', '打出', '使用')


@lru_cache(maxsize=1)
def _card_catalog_names():
    try:
        from 世界模型.card_models import registry
        return tuple(sorted((name for name in registry() if name), key=len, reverse=True))
    except Exception:
        return ()


def _mentioned_card_name(text):
    for name in _card_catalog_names():
        if name and name in text:
            return name
    return None


def _prompt_card_request(frame):
    """Card-use/nullification request from the prompt text or its parsed class.

    Skill banner names alone never decide panel semantics; the prompt sentence
    (or the parsed prompt class) is the authority here.
    Returns (card_name or None, reason_kind).
    """
    observation = frame.get('prompt_observation') or {}
    observation = observation if isinstance(observation, dict) else {}
    prompt_class = str(observation.get('prompt_class') or '')
    blob = ' '.join(part for part in (
        _frame_prompt_text(frame), str(observation.get('prompt_text') or ''))
        if part)
    if prompt_class == 'NULLIFICATION' or NULLIFICATION_CARD in blob:
        return NULLIFICATION_CARD, 'NULLIFICATION'
    # 延时锦囊即将生效的提示即使 OCR 掉字，也明确只需要无懈可击。
    if '即将生效' in blob:
        return NULLIFICATION_CARD, 'NULLIFICATION_WINDOW'
    for keyword in CARD_USE_KEYWORDS:
        start = 0
        while True:
            index = blob.find(keyword, start)
            if index < 0:
                break
            tail = blob[index + len(keyword):index + len(keyword) + 10]
            tail = re.split(r'[，。；、\s\]】）)」]',
                            tail.lstrip('【[（(「'))[0]
            name = _mentioned_card_name(tail)
            if name:
                return name, 'CARD_USE'
            start = index + len(keyword)
    return None, None


def _card_face(obj):
    """Exact {name,suit,rank} only when all three are confirmed; never guess."""
    if not isinstance(obj, dict):
        return None
    name, suit, rank = obj.get('name'), obj.get('suit'), obj.get('rank')
    if not name or suit is None or rank is None:
        return None
    return {'name': name, 'suit': suit, 'rank': rank}


SEAT_CYCLE = ('SELF', 'RIGHT', 'TOP', 'LEFT')


def _seat_for_role(frame, role):
    """Screen role -> algorithm seat number (seat_labels first, own-seat cycle)."""
    labels = frame.get('seat_labels') or {}
    row = labels.get(role) if isinstance(labels, dict) else None
    if isinstance(row, dict):
        try:
            seat = int(row.get('seat'))
        except (TypeError, ValueError):
            seat = None
        if seat is not None and 1 <= seat <= 4:
            return seat
    if role not in SEAT_CYCLE:
        return None
    own = frame.get('own_seat')
    try:
        own = int(own)
    except (TypeError, ValueError):
        return None
    index = SEAT_CYCLE.index(role)
    return ((own - 1 + index) % 4) + 1


def _hand_readable(frame):
    """True only when every hand slot is recognized and has a point."""
    if not frame.get('hand_complete'):
        return False
    # task-33：显式完整原因码存在且非 None 表示不可信。
    if 'hand_complete_reason' in frame and frame.get('hand_complete_reason') is not None:
        return False
    for card in frame.get('hand') or ():
        if not isinstance(card, dict):
            return False
        if card.get('status') != 'RECOGNIZED' or _clean_point(card.get('center')) is None:
            return False
    return True


def _prefer_playable(cards):
    """从候选牌里优先挑“当前可用”的（不可用的被游戏压暗，点了也不会生效）。"""
    cards = [card for card in cards if isinstance(card, dict)]
    playable = [card for card in cards if card.get('playable') is True]
    return playable or cards


def _response_request(frame):
    """(names, required_count, trusted) for a response window.

    Prefers frame['prompt_request'] (task-33 extension point) with the OCR
    requested_response list as fallback. trusted is only True when the frame
    carries an explicit trusted-complete marker; without it a missing card must
    be treated as WAIT, never as PASS.
    """
    spec = frame.get('prompt_request')
    names, count = [], None
    trusted = bool(frame.get('hand_complete_trusted') is True
                   or frame.get('trusted_hand_complete') is True)
    # task-33：hand_complete_reason=None 且 hand_complete=True 才是可信完整。
    if frame.get('hand_complete') is True and 'hand_complete_reason' in frame \
            and frame.get('hand_complete_reason') is None:
        trusted = True
    if isinstance(spec, dict):
        need = spec.get('need') if isinstance(spec.get('need'), dict) else {}
        raw = (spec.get('cards') or spec.get('names')
               or spec.get('requested') or spec.get('card'))
        if isinstance(raw, str):
            raw = [raw]
        if isinstance(raw, (list, tuple)):
            names = [str(name) for name in raw if name]
        if not names:
            if need.get('name'):
                names = [str(need['name'])]
            elif spec.get('card_names'):
                names = [str(name) for name in spec['card_names'] if name]
        value = need.get('count')
        if value is None:
            value = spec.get('cards_needed')
        try:
            count = int(value) if value is not None else None
        except (TypeError, ValueError):
            count = None
        trusted = trusted or bool(spec.get('trusted')
                                  or frame.get('prompt_request_trusted') is True)
    if not names:
        names = [str(name) for name in (frame.get('requested_response') or ()) if name]
    text = _frame_prompt_text(frame)
    if count is None and names:
        count = _required_card_count(text) or 1
    return names, count, trusted


def _prompt_request_conversion(frame, names):
    """prompt_request.acceptable + conversion_map -> 转化响应建议。"""
    names = [str(name) for name in (names or ()) if name]
    if not names:
        return None
    hand = [card for card in (frame.get('hand') or ()) if isinstance(card, dict)]
    spec = frame.get('prompt_request') or {}
    acceptable = spec.get('acceptable') if isinstance(spec, dict) else None
    conversion_map = frame.get('conversion_map') or {}
    if not isinstance(conversion_map, dict):
        conversion_map = {}
    via_skills = []
    if isinstance(acceptable, (list, tuple)):
        for item in acceptable:
            if not isinstance(item, dict):
                continue
            via = item.get('via')
            if item.get('name') in names and via:
                via_skills.append(str(via))
    if not via_skills:
        via_skills = [skill for skill, relations in conversion_map.items()
                      if any(isinstance(row, dict) and row.get('as') in names
                             for row in (relations or ()))]
    for skill in via_skills:
        for row in conversion_map.get(skill) or ():
            if not isinstance(row, dict) or row.get('as') not in names:
                continue
            for material in row.get('materials') or ():
                mat_name = material.get('name') if isinstance(material, dict) else material
                if not mat_name:
                    continue
                for card in hand:
                    if (card.get('status') == 'RECOGNIZED'
                            and card.get('name') == mat_name
                            and _clean_point(card.get('center'))):
                        return {'card': {'name': str(mat_name)},
                                'as_card': str(row.get('as')),
                                'skill': str(skill),
                                'source': 'PROMPT_REQUEST_CONVERSION'}
    return None


SUGGESTION_KEYS = ('response_suggestion', 'action_suggestion',
                   'ai_suggestion', 'conversion_suggestion')


def _face_matches(card, face):
    """Exact card-face match (suit/rank optional in the suggestion)."""
    if not isinstance(card, dict) or not isinstance(face, dict):
        return False
    if card.get('name') != face.get('name'):
        return False
    if face.get('suit') is not None and card.get('suit') != face.get('suit'):
        return False
    if face.get('rank') is not None and card.get('rank') != face.get('rank'):
        return False
    return True


def _response_suggestion(frame, requested_names):
    """Conversion-response suggestion {card, as_card, skill} (task-35 supply).

    Only screen/AI-provided suggestions are consumed; when absent or invalid the
    caller must fall back to WAIT (never cancel) instead of guessing.
    """
    requested = [str(name) for name in (requested_names or ()) if name]
    rows = []
    for key in SUGGESTION_KEYS:
        value = frame.get(key)
        if isinstance(value, dict):
            rows.append(value)
        elif isinstance(value, (list, tuple)):
            rows.extend(row for row in value if isinstance(row, dict))
    for row in rows:
        card = row.get('card')
        if isinstance(card, str):
            card = {'name': card}
        face = _card_face(card)
        as_card = row.get('as_card') or row.get('as') or row.get('virtual')
        skill = row.get('skill')
        if isinstance(skill, dict):
            skill = skill.get('name')
        if face is None or not isinstance(as_card, str) or not as_card:
            continue
        if requested and as_card not in requested:
            continue
        return {'card': face, 'as_card': as_card,
                'skill': skill if isinstance(skill, str) else None,
                'source': row.get('source'), 'raw': row}
    return None


def _conversion_prompt_active(frame, skill):
    """The client asks to activate the conversion skill (是否发动龙胆/武圣…)."""
    text = _frame_prompt_text(frame)
    if not text:
        return False
    if skill and skill in text:
        return True
    if '发动' in text and frame.get('stage') in PROMPT_STAGES:
        return True
    window = frame.get('skill_window')
    if isinstance(window, dict) and window.get('skill'):
        prompt = frame.get('skill_prompt')
        return isinstance(prompt, dict) and bool(prompt.get('name'))
    return False


ENGINE_SUIT_TO_NAME = {1: 'spade', 2: 'club', 3: 'heart', 4: 'diamond'}
ENGINE_SUIT_NAMES = {'spade', 'heart', 'club', 'diamond'}


def _normalize_engine_card(raw):
    """影子引擎卡牌 {id,name,suit,number} -> {name,suit,rank}（suit 数字枚举）。"""
    if isinstance(raw, str):
        raw = {'name': raw}
    if not isinstance(raw, dict) or not raw.get('name'):
        return None
    suit = raw.get('suit')
    if isinstance(suit, int):
        suit = ENGINE_SUIT_TO_NAME.get(suit)
    elif isinstance(suit, str) and suit.isdigit():
        suit = ENGINE_SUIT_TO_NAME.get(int(suit))
    rank = raw.get('rank')
    if rank is None:
        rank = raw.get('number')
    return {'name': str(raw['name']), 'suit': suit, 'rank': rank}


def suggestion_action_from_row(frame, row):
    """AI建议行 -> 固定点击动作（影子引擎 schema 兼容）。"""
    if not isinstance(row, dict) or not isinstance(frame, dict):
        return None
    if isinstance(row.get('action'), dict):
        return dict(row['action'])
    kind = str(row.get('kind') or '').lower()
    command = str(row.get('command') or '').lower()
    card = _normalize_engine_card(row.get('card'))
    skill = row.get('skill')
    if isinstance(skill, dict):
        skill = skill.get('name')
    as_card = row.get('as_card')
    if isinstance(as_card, dict):
        as_card = as_card.get('name')
    prompt_row = frame.get('prompt_observation') or {}
    prompt_class = str((prompt_row.get('prompt_class')
                        if isinstance(prompt_row, dict) else '') or '')
    request = frame.get('prompt_request')
    response_window = (frame.get('stage') in PROMPT_STAGES
                       or prompt_class in ('RESPONSE_CARD', 'NULLIFICATION')
                       or (isinstance(request, dict)
                           and request.get('kind') == 'RESPONSE_CARD'))
    if kind in ('cancel', 'pass') or command in ('cancel', 'pass', 'passcard'):
        if response_window:
            action = {'kind': 'PROMPT_RESPONSE', 'decision': 'CANCEL'}
            if isinstance(skill, str) and skill:
                action['skill'] = skill
            return action
        return {'kind': 'PASSIVE'}
    if kind in ('skill', 'use_skill') or command in ('useskill', 'skill'):
        if not isinstance(skill, str) or not skill:
            return None
        return {'kind': 'PROMPT_RESPONSE', 'skill': skill, 'decision': 'CONFIRM'}
    if kind in ('discard',) or command in ('discard', 'discardcard'):
        raw_cards = (row.get('cards') or row.get('cost_cards') or [])
        cards = [face for face in (_normalize_engine_card(item)
                                   for item in raw_cards) if face]
        value = row.get('value')
        if value is None:
            value = row.get('count')
        try:
            count = int(value) if value is not None else (len(cards) or None)
        except (TypeError, ValueError):
            count = len(cards) or None
        if not cards and count is None:
            return None
        return {'kind': 'DISCARD', 'cards': cards, 'count': count}
    if kind == 'card' or command in ('playcard', 'use_card', 'play'):
        if response_window:
            if card is None:
                return None
            action = {'kind': 'RESPOND', 'card': card}
            if isinstance(as_card, str) and as_card:
                action['as_card'] = as_card
            if isinstance(skill, str) and skill:
                action['skill'] = skill
            return action
        if card is None:
            return None
        targets = []
        for seat in row.get('targets') or ():
            if type(seat) is int and 1 <= seat <= 4:
                targets.append(seat)
        return {'kind': 'USE_CARD', 'card': card, 'targets': targets}
    return None


def suggestion_missing_card(frame, action):
    """采用前校验：建议牌（转化按材料牌）必须在当前识别手牌中。"""
    if not isinstance(frame, dict) or not isinstance(action, dict):
        return None
    hand = [card for card in (frame.get('hand') or ()) if isinstance(card, dict)]
    kind = str(action.get('kind') or '').upper()
    faces = []
    if kind in ('USE_CARD', 'RESPOND') and isinstance(action.get('card'), dict):
        faces.append(action['card'])
    elif kind == 'DISCARD':
        faces.extend(face for face in (action.get('cards') or ())
                     if isinstance(face, dict))
    for face in faces:
        if not any(card.get('status') == 'RECOGNIZED' and _face_matches(card, face)
                   for card in hand):
            return face
    return None


def suggestion_substitute_card(frame, action):
    """AI 建议的牌与识别手牌只差花色/点数时，用识别到的同名真实牌替换。

    影子引擎手牌与实机手牌可能有轻微错位（同步不完整）：只要牌名一致，
    就按识别到的真实牌去执行，比直接放弃建议更接近“聪明地打”。
    """
    if not isinstance(frame, dict) or not isinstance(action, dict):
        return None
    kind = str(action.get('kind') or '').upper()
    if kind not in ('USE_CARD', 'RESPOND'):
        return None
    face = action.get('card')
    if not isinstance(face, dict) or not face.get('name'):
        return None
    name = str(face.get('name'))
    for card in frame.get('hand') or ():
        if not isinstance(card, dict):
            continue
        if card.get('status') != 'RECOGNIZED':
            continue
        if str(card.get('name') or '') != name:
            continue
        center = card.get('center')
        replaced = dict(action)
        replaced['card'] = {'name': name, 'suit': card.get('suit'),
                            'rank': card.get('rank'), 'center': center}
        if isinstance(center, (list, tuple)) and len(center) == 2:
            replaced['card_center'] = list(center)
        return replaced
    return None


def _frame_prompt_text(frame):
    """Best visible prompt sentence, from OCR/parsed prompt or the skill window."""
    for key in ('prompt', 'prompt_text', 'ui_text_joined'):
        value = frame.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    observation = frame.get('prompt_observation') or {}
    if isinstance(observation, dict) and str(observation.get('prompt_text') or '').strip():
        return str(observation.get('prompt_text')).strip()
    for holder in ('skill_prompt', 'skill_window'):
        row = frame.get(holder) or {}
        for key in ('prompt_text', 'text', 'full_text'):
            value = row.get(key) if isinstance(row, dict) else None
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ''


def signature(card):
    return (card.get('name'), card.get('suit'), card.get('rank'))


def _wait(reason, blocked=None):
    plan = {'kind': 'WAIT', 'reason_zh': reason}
    if blocked:
        plan['blocked_by'] = list(blocked)
    return plan


def _clean_point(raw):
    """Integer point inside the calibrated 431x788 client frame, else None."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None
    x, y = raw
    if type(x) not in (int, float) or type(y) not in (int, float):
        return None
    if not (np.isfinite(x) and np.isfinite(y)):
        return None
    x, y = int(round(x)), int(round(y))
    if not (0 <= x < FRAME_WIDTH and 0 <= y < FRAME_HEIGHT):
        return None
    return [x, y]


def _card_source(card):
    """Point + provenance for a confirmed hand card (left/top/center)."""
    point = _clean_point(card.get('center'))
    if point is None:
        return None, None
    left, top = card.get('left'), card.get('top')
    bbox = None
    width = card.get('visible_width')
    if type(left) in (int, float) and type(top) in (int, float):
        if type(width) not in (int, float) or width <= 0:
            width = 86
        bbox = [int(left), int(top), int(left) + int(width), int(top) + 110]
    source = {'kind': 'CARD_BBOX', 'bbox': bbox, 'center': point,
              'name': card.get('name'), 'suit': card.get('suit'),
              'rank': card.get('rank'), 'left': left, 'top': top}
    return point, source


def _public_card_source(card):
    point = _clean_point(card.get('center'))
    if point is None:
        point = _clean_point(card.get('bbox')[0:2]) if isinstance(card.get('bbox'), (list, tuple)) and len(card.get('bbox')) == 4 else None
    if point is None:
        return None, None
    bbox = card.get('bbox')
    bbox = [int(v) for v in bbox] if isinstance(bbox, (list, tuple)) and len(bbox) == 4 and all(type(v) in (int, float) for v in bbox) else None
    return point, {'kind': 'PUBLIC_CARD', 'bbox': bbox, 'center': point,
                   'name': card.get('name'), 'suit': card.get('suit'),
                   'rank': card.get('rank')}


def _control_source(control, *, kind='CONTROL', note=None):
    point = _clean_point(control.get('center'))
    if point is None:
        return None, None
    source = {'kind': kind, 'control_id': control.get('id'),
              'label_zh': control.get('label_zh'), 'center': point,
              'detector': control.get('source')}
    if note:
        source['note'] = note
    return point, source


def _draft_source(candidate):
    point = _clean_point(candidate.get('center'))
    if point is None:
        return None, None
    return point, {'kind': 'DRAFT_SLOT', 'slot': candidate.get('slot'),
                   'template_id': candidate.get('template_id'),
                   'name': candidate.get('name'), 'center': point}


def _point_source(control, *, calibrated=False):
    if not isinstance(control, dict):
        return None, None
    if calibrated:
        return _control_source(control, kind='CALIBRATED_FIXED',
                               note='431x788 布局固定坐标（选将确认按钮），需随布局变更重新标定')
    if 'bbox' in control:
        return _public_card_source(control)
    if 'left' in control or 'visible_width' in control or 'status' in control:
        return _card_source(control)
    if 'slot' in control and 'template_id' in control:
        return _draft_source(control)
    return _control_source(control)


def _target_line_evidence(frame, anchor, limit=120.0):
    """Closest target-line endpoint to a seat anchor, as read from the frame."""
    lines = frame.get('target_lines') or ()
    best = None
    for line in lines:
        if not isinstance(line, dict):
            continue
        ends = (line.get('from'), line.get('to'))
        for end in ends:
            if _clean_point(end) is None:
                continue
            distance = ((end[0] - anchor[0]) ** 2 + (end[1] - anchor[1]) ** 2) ** .5
            if distance <= limit and (best is None or distance < best[0]):
                best = (distance, {'from': list(line.get('from') or ()),
                                   'to': list(line.get('to') or ()),
                                   'length': line.get('length'),
                                   'anchor_distance': round(distance, 1)})
    return None if best is None else best[1]


def _line_endpoint_distance(frame, anchor):
    """Nearest target-line endpoint distance to a seat anchor (inf if none)."""
    best = float('inf')
    for line in frame.get('target_lines') or ():
        if not isinstance(line, dict):
            continue
        for end in (line.get('from'), line.get('to')):
            point = _clean_point(end)
            if point is None:
                continue
            distance = ((point[0] - anchor[0]) ** 2 + (point[1] - anchor[1]) ** 2) ** .5
            best = min(best, distance)
    return best


def _target_point(frame, role):
    """Confirmed seat anchor for a target role, plus optional line evidence."""
    board = frame.get('board') or {}
    row = board.get(role) or {}
    point = _clean_point(row.get('target'))
    if point is None:
        return None, None
    source = {'kind': 'TARGET_ANCHOR', 'role': role, 'anchor': point,
              'relationship': row.get('relationship')}
    line = _target_line_evidence(frame, point)
    if line is not None:
        source['line'] = line
    return point, source


def _object_id(control, data):
    name = data.get('card')
    if name:
        return 'hand:' + str(name)
    target = data.get('target')
    if target:
        return 'target:' + str(target)
    if isinstance(control, dict):
        if control.get('slot'):
            return 'draft:' + str(control.get('slot'))
        if control.get('id'):
            return 'control:' + str(control.get('id'))
    return 'control:click'


class UiPilot:
    def __init__(self, *, input_driven=False):
        self.pending = None
        self.history = []
        self.banned = set()
        self.turn_active = False
        self.confirmed_uses = 0
        self.phase_uses = Counter()
        self.equipment = {}
        self.wine = False
        self.last_candidates = []
        self.card_pick_at = 0.0
        self.general_seen_at = 0.0
        self.input_driven = input_driven
        self.proposed_pending = None
        self.draft_slot = None
        self.verified_draft_slot = None
        self.proposed_draft_slot = None
        self._target_click_counts = {}
        self._target_prompt_key = None
        self.draft_clicked_at = 0.0
        self.draft_confirm_fallback = False
        # Diagnostics only: why the last world action produced no CLICK plan.
        self.last_world_mapping_reason = None
        self._turn_skill_used = set()
        self._turn_skill_key = None

    def _after_click(self, pending):
        if self.input_driven:
            self.proposed_pending = pending
        else:
            self.pending = pending

    def input_sent(self):
        if self.proposed_draft_slot is not None:
            self.draft_slot = self.proposed_draft_slot
        if self.proposed_pending is not None:
            self.pending = self.proposed_pending

    # ---- click plan construction ---------------------------------------
    def _click_plan(self, frame, control, reason, action_kind='USE_CARD',
                    step='SELECT_CARD', total_steps=2, *, role=None,
                    calibrated=False, expect=None, **data):
        """One CLICK plan whose point is traceable to the current frame."""
        if role is not None:
            if role not in TARGET_ROLES:
                return _wait(f'目标座位 {role} 不在可点击范围，暂停点击', ['target:' + str(role)])
            point, source = _target_point(frame, role)
            if point is None:
                return _wait(f'目标 {role} 没有已确认的座位锚点，暂停点击', ['target:' + str(role)])
            data.setdefault('target', role)
        else:
            if not isinstance(control, dict):
                return _wait('点击对象不是已识别控件，暂停点击', ['control'])
            if control.get('enabled') is False:
                label = control.get('label_zh') or control.get('id') or ''
                return _wait(f'控件当前不可用：{label}', ['control_disabled'])
            point, source = _point_source(control, calibrated=calibrated)
            if point is None:
                return _wait('点击对象缺少可追溯坐标，暂停点击', ['point_source'])
        frame_sha = frame.get('source_sha256')
        source = dict(source or {'kind': 'UNKNOWN'})
        source['frame_sha256'] = frame_sha
        object_id = 'target:' + str(role) if role is not None else _object_id(control, data)
        # 同名手牌消歧：action_id 带花色/点数/坐标，避免“hand:杀”一个 ID 封禁所有杀
        if role is None and isinstance(data.get('card'), str) and isinstance(control, dict):
            face = _card_face(control) or {}
            center = _clean_point(control.get('center'))
            if center:
                object_id = (f"hand:{data['card']}:{face.get('suit')}:{face.get('rank')}:"
                             f"{center[0]}x{center[1]}")
        return {
            'kind': 'CLICK', 'point': list(point), 'reason_zh': reason,
            'source_sha256': frame_sha,
            'legality_authority': 'VISIBLE_CLIENT_INTERFACE',
            'candidate_completeness': 'PARTIAL_UI_INTENTS',
            'optimality': 'APPROXIMATE_NOT_GLOBAL_OPTIMUM',
            'action_kind': action_kind, 'step': step, 'total_steps': total_steps,
            'action_id': f"{frame.get('stage')}:{action_kind}:{step}:{object_id}",
            'object_id': object_id, 'expect': expect or STEP_EXPECT.get(step, 'UNKNOWN'),
            'point_source': source, **data,
        }

    # ---- multi-step confirmation owned by the pilot ----------------------
    def _pending_plan(self, frame, click, *, hand, board, confirm, cancel,
                      visible_timing, world_view):
        """Advance one already-started multi-step action; None when it cleared."""
        pending = self.pending
        if not pending:
            return None
        current = Counter(signature(c) for c in hand if c.get('name'))
        if (pending['step'] == 'WAIT_ACCEPTANCE' and frame.get('hand_complete')
                and len(hand) < pending['before_size']
                and current[pending['card_signature']] < pending['before_count']):
            self.confirmed_uses += 1
            self.history.append({'status': 'MATERIAL_LEFT_HAND_AFTER_CLIENT_INPUT',
                                 'name': pending['name'], 'target': pending['target'],
                                 'rule_ref': pending['rule_ref'],
                                 'suit': pending['card_signature'][1],
                                 'rank': pending['card_signature'][2]})
            self.phase_uses[pending['name']] += 1
            if pending['slot']:
                self.equipment[pending['slot']] = pending['name']
            if pending['name'] == '酒':
                self.wine = True
            if pending['name'] in ('杀', '火杀', '雷杀'):
                self.wine = False
            self.pending = None
            return None
        elapsed = time.monotonic() - pending['started']
        if elapsed > 5:
            self.banned.add((pending['card_signature'], pending['target']))
            self.history.append({'status': 'NO_CONFIRMED_MATERIAL_CHANGE',
                                 'name': pending['name']})
            self.pending = None
            if cancel:
                return click(cancel, '未确认出牌成功，取消选择并重新读屏', 'PASS', 'PASS', 1)
            return _wait('未确认出牌成功，等待客户端回到可操作界面')
        same_window = (world_view.get('response_actor') == 'P3'
                       if pending['action_kind'] == 'RESPOND'
                       else (world_view.get('current_phase'),
                             world_view.get('current_turn_player')) == ('PLAY', 'P3'))
        if visible_timing and pending['step'] != 'WAIT_ACCEPTANCE' and not same_window:
            return _wait('世界状态尚未确认原操作窗口，等待重新识别')
        if pending['step'] == 'SELECT_TARGET':
            if not self._selected_material(pending, hand):
                return _wait('等待计划手牌选中')
            target = board.get(pending['target']) or {}
            if target.get('relationship') != 'ENEMY':
                return _wait(f"目标 {pending['target']} 关系未确认为敌方，暂停点击目标",
                             ['target:' + str(pending['target'])])
            if _clean_point(target.get('target')) is None:
                return _wait(f"目标 {pending['target']} 没有已确认的座位锚点，暂停点击目标",
                             ['target:' + str(pending['target'])])
            self._after_click(dict(pending, step='CONFIRM'))
            return click(None, f"已选 {pending['name']}，点击目标 {pending['target']}",
                         pending['action_kind'], 'SELECT_TARGET', pending['total_steps'],
                         role=pending['target'])
        if (pending['step'] == 'CONFIRM' and confirm and confirm.get('enabled', True)
                and self._selected_material(pending, hand)):
            self._after_click(dict(pending, step='WAIT_ACCEPTANCE'))
            return click(confirm,
                         f"目标 {pending['target'] or '无'} 已选，点击确定打出 {pending['name']}",
                         pending['action_kind'], 'CONFIRM', pending['total_steps'],
                         card=pending['name'])
        return _wait(f"等待 {pending['name']} 的客户端结算")

    # ---- structured action (for the fixed click program) ---------------
    def _derive_structured(self, frame, action_kind, step, control, data, role):
        """USE_CARD/RESPOND action only when card face (and target seat) is confirmed."""
        if step != 'SELECT_CARD' or action_kind not in ('USE_CARD', 'RESPOND'):
            return None
        card = control if _card_face(control) else None
        if card is None and data.get('card'):
            wanted = data.get('card')
            card = next((row for row in (frame.get('hand') or ())
                         if isinstance(row, dict) and row.get('name') == wanted
                         and row.get('status') == 'RECOGNIZED'
                         and _card_face(row)), None)
        face = _card_face(card)
        if face is None:
            return None
        center = _clean_point(card.get('center')) if isinstance(card, dict) else None
        if action_kind == 'RESPOND':
            out = {'kind': 'RESPOND', 'card': face}
            if center:
                out['card_center'] = list(center)
            return out
        target_role = role or data.get('target')
        targets = []
        if target_role:
            seat = _seat_for_role(frame, target_role)
            if seat is None:
                return None
            targets = [seat]
        out = {'kind': 'USE_CARD', 'card': face, 'targets': targets}
        if center:
            out['card_center'] = list(center)
        return out

    # ---- skill / prompt window operations ------------------------------
    @staticmethod
    def _skill_context(frame):
        """Only screen-confirmed skill facts: name/actor/status/phase/cost."""
        prompt = frame.get('skill_prompt')
        prompt = prompt if isinstance(prompt, dict) else {}
        window = frame.get('skill_window')
        window = window if isinstance(window, dict) else {}
        events = [e for e in (frame.get('skill_events') or ()) if isinstance(e, dict)]
        use = next((e for e in reversed(events) if e.get('event') == 'SKILL_USE'), None)
        payload = (use or {}).get('payload')
        payload = payload if isinstance(payload, dict) else {}
        name = prompt.get('name') or window.get('skill') or (use or {}).get('skill')
        explicit = bool(prompt.get('name') or window.get('skill'))
        actor = prompt.get('actor') or window.get('actor') or (use or {}).get('actor')
        status = window.get('status') or prompt.get('status') or (use or {}).get('status')
        phase = window.get('phase') or prompt.get('phase')
        return {'name': name, 'actor': actor, 'status': status, 'phase': phase,
                'explicit': explicit,
                'cost_type': prompt.get('cost_type') or payload.get('cost_type'),
                'target_requirement': (prompt.get('target_requirement')
                                       or payload.get('target_requirement')),
                'conversion': prompt.get('conversion') or payload.get('conversion')}

    @staticmethod
    def _skill_trigger_text(text, skill):
        """The prompt asks us to decide about an own skill (no response wording)."""
        text = str(text or '')
        if not text:
            return False
        if any(word in text for word in ('请出', '打出', '响应')):
            return False
        if any(word in text for word in
               ('是否', '发动', '视为', '当作', '转化', '失去', '放弃')):
            return True
        name = skill.get('name')
        return bool(name and name in text)

    def _target_candidates(self, frame):
        """目标候选排序：距离可读且≤1的优先，其次体力低→高（供逐帧重试）。"""
        board = frame.get('board') or {}
        labels = frame.get('seat_labels') or {}
        enemies = [role for role in TARGET_ROLES
                   if (board.get(role) or {}).get('relationship') == 'ENEMY'
                   and _clean_point((board.get(role) or {}).get('target'))]

        def _distance(role):
            row = labels.get(role) or {}
            value = row.get('distance')
            return value if isinstance(value, int) else None

        def _hp(role):
            return (board.get(role) or {}).get('hp') or 99

        near = sorted([r for r in enemies if (_distance(r) is not None and _distance(r) <= 1)],
                      key=_hp)
        far = sorted([r for r in enemies if r not in near], key=_hp)
        return near + far

    def _pick_target_role(self, frame):
        """Unique confirmed enemy seat; a target line may disambiguate several."""
        board = frame.get('board') or {}
        enemies = [role for role in TARGET_ROLES
                   if (board.get(role) or {}).get('relationship') == 'ENEMY'
                   and _clean_point((board.get(role) or {}).get('target'))]
        if len(enemies) == 1:
            return enemies[0]
        if len(enemies) > 1:
            ranked = sorted(
                ((_line_endpoint_distance(
                    frame, _clean_point((board.get(role) or {}).get('target'))), role)
                 for role in enemies))
            if (ranked and ranked[0][0] <= 120
                    and (len(ranked) == 1 or ranked[1][0] - ranked[0][0] >= 20)):
                return ranked[0][1]
            # 无目标线证据时：优先距离≤1的敌人（座次标签直读），再按体力最低。
            labels = frame.get('seat_labels') or {}

            def _distance(role):
                row = labels.get(role) or {}
                value = row.get('distance')
                return value if isinstance(value, int) else None

            near = [role for role in enemies
                    if (_distance(role) is not None and _distance(role) <= 1)]
            pool = near or enemies
            hp = {role: ((board.get(role) or {}).get('hp') or 99) for role in pool}
            return min(pool, key=lambda role: hp[role])
        return None

    def _is_prompt_window(self, stage, frame, confirm, cancel, prompt):
        """A skill/prompt panel that needs an ordered UI operation."""
        if stage in PROMPT_STAGES:
            return True
        if stage in ('HUMAN_ROOM', 'SELECT_GENERAL', 'MATCH_RESULT', 'MULLIGAN',
                     'CARD_PICK', 'DISCARD_SELECTION', 'DEAD_SPECTATING'):
            return False
        if not (confirm or cancel):
            return False
        observation = frame.get('prompt_observation') or {}
        skill = self._skill_context(frame)
        prompt_row = frame.get('skill_prompt')
        prompt_row = prompt_row if isinstance(prompt_row, dict) else {}
        window_row = frame.get('skill_window')
        window_row = window_row if isinstance(window_row, dict) else {}
        # Only an explicit prompt/skill-window opens a modal operation; historical
        # SKILL_USE events alone must not hijack a normal PLAY frame.
        has_window = bool(prompt_row.get('name') or window_row.get('skill'))
        class_hint = str((observation or {}).get('prompt_class') or '')
        # 实机里“是否发动技能/是否使用/是否跳过”的询问可能没有被识别成技能窗口，
        # 但它不是出牌阶段：必须走提示窗口处理，不能按出牌打分点牌。
        question = str(prompt or '')
        if confirm and any(word in question for word in (
                '是否发动', '是否使用', '是否弃置', '是否跳过', '是否摸牌',
                '发动【', '发动技能', '是否视为', '是否令')):
            return True
        if has_window and confirm:
            return True
        # 普通出牌栏 = 确定 + 结束出牌：绝不当成弹窗（否则整段卡在 WAIT）
        bar_labels = {str(label) for label in
                      (c.get('label_zh') for c in frame.get('controls') or ()
                       if isinstance(c, dict))}
        if '结束出牌' in bar_labels:
            return False
        # A modal prompt has both 确定/取消; a normal PLAY action bar does not
        # (e.g. frame 2445: 确定 + 结束出牌 must stay a normal USE_CARD plan).
        return bool(confirm and cancel and class_hint in
                    ('RESPONSE_CARD', 'SELECT_CARD', 'SELECT_TARGET',
                     'ITEM_DESCRIPTION', 'NULLIFICATION'))

    def _response_plan(self, frame, click, *, hand, confirm, cancel,
                       names, count, trusted, prefix='响应窗口', suggestion=None):
        """Select the requested card(s) first; never cancel without trust evidence."""
        names = [str(name) for name in (names or ()) if name]
        required = count if isinstance(count, int) else (1 if names else None)
        matches = [card for card in hand
                   if card.get('status') == 'RECOGNIZED'
                   and (not names or card.get('name') in names)
                   and _clean_point(card.get('center'))]
        selected = [card for card in matches if card.get('selected')]
        evidence = {'hand': [(card.get('name'), card.get('status'))
                             for card in hand if isinstance(card, dict)],
                    'hand_complete': frame.get('hand_complete'),
                    'hand_readable': _hand_readable(frame),
                    'requested': list(names), 'required': required,
                    'recognized': len(matches)}
        if suggestion:
            # 转化响应（龙胆：杀当闪等）：按 AI 建议选“材料牌”，再按提示
            # 发动转化技，最后点确定完成响应。材料牌未确认时 WAIT，禁止取消。
            face = suggestion['card']
            as_card = suggestion['as_card']
            skill = suggestion.get('skill')
            evidence['suggestion'] = {'card': face, 'as_card': as_card,
                                      'skill': skill,
                                      'source': suggestion.get('source')}
            material = [card for card in hand
                        if card.get('status') == 'RECOGNIZED'
                        and _face_matches(card, face)
                        and _clean_point(card.get('center'))]
            if material:
                chosen = material[0]
                if chosen.get('selected'):
                    if _conversion_prompt_active(frame, skill) and confirm:
                        return click(confirm,
                                     f'转化响应：点确定发动【{skill or as_card}】',
                                     'SKILL', 'CONFIRM', 3,
                                     expect='STAGE_CHANGED', skill=skill,
                                     response_evidence=evidence,
                                     structured={'kind': 'PROMPT_RESPONSE',
                                                 'skill': skill,
                                                 'decision': 'CONFIRM'})
                    if confirm:
                        return click(confirm,
                                     f'转化响应：已选 {chosen.get("name")}，点击确定完成响应',
                                     'RESPOND', 'CONFIRM', 3,
                                     expect='STAGE_CHANGED',
                                     card=chosen.get('name'),
                                     response_evidence=evidence)
                return click(chosen,
                             f'转化响应：{chosen.get("name")} 当 {as_card}'
                             f'（{skill or "转化技"}），先选该手牌',
                             'RESPOND', 'SELECT_CARD', 3,
                             card=chosen.get('name'), response_evidence=evidence,
                             structured={'kind': 'RESPOND', 'card': face,
                                         'as_card': as_card, 'skill': skill})
            plan = _wait(f'转化建议的材料牌 {face.get("name")} 未在手牌确认，'
                         f'暂停响应（禁止取消）', ['response_evidence'])
            plan['response_evidence'] = evidence
            return plan
        if selected and confirm and (required is None or len(selected) >= required):
            return click(confirm,
                         f'{prefix}：已选 {"/".join(c.get("name") or "" for c in selected)}，'
                         f'点击确定', 'RESPOND', 'CONFIRM',
                         (required or 1) + 1, card=selected[0].get('name'),
                         expect='STAGE_CHANGED', response_evidence=evidence,
                         response_card=(names[0] if len(names) == 1 else None))
        if matches and (required is None or len(matches) >= required):
            chosen = min(_prefer_playable(matches), key=lambda card:
                         _RESPONSE_PRIORITY.get(card.get('name'), 1))
            return click(chosen,
                         f'{prefix}：选择已确认的响应牌 {chosen.get("name")}'
                         f'（已识别 {len(matches)}/{required or "?"}）',
                         'RESPOND', 'SELECT_CARD', (required or 1) + 1,
                         card=chosen.get('name'), response_evidence=evidence,
                         response_card=(names[0] if len(names) == 1 else None))
        if not matches and str(frame.get('stage') or '') in (
                'PLAY', 'PROMPT_PANEL', 'SKILL_PROMPT', 'SELECT_CARD', 'SELECT_TARGET'):
            # 没有直接可用的响应牌：尝试转化技（龙胆 杀当闪 / 武圣 红牌当杀 /
            # 倾国 黑牌当闪 / 丈八 两张手牌当杀 / 国色 方块当乐不思蜀 …）
            try:
                from sgs_core.decision.conversions import rule_candidates
                for wanted in (names or ()):
                    for cand in rule_candidates(frame, hand, wanted):
                        materials = cand['cards']
                        if not materials:
                            continue
                        first = materials[0]
                        structured = {
                            'kind': 'CONVERT', 'skill': cand['skill'],
                            'cards': [{'name': card.get('name'), 'suit': card.get('suit'),
                                       'rank': card.get('rank')} for card in materials],
                            'as_card': cand['to'],
                        }
                        if len(names) == 1:
                            structured['as_card'] = names[0]
                        return click(first,
                                     f'{prefix}：转化响应 {cand["skill"]} '
                                     f'{first.get("name")}→{cand["to"]}',
                                     'RESPOND', 'SELECT_CARD', 3,
                                     card=first.get('name'),
                                     structured=structured)
            except Exception:
                pass
        if not _hand_readable(frame):
            plan = _wait(f'{prefix}：手牌未读全（hand_complete='
                         f'{frame.get("hand_complete")}），暂停选择/取消',
                         ['hand_incomplete'])
            plan['response_evidence'] = evidence
            return plan
        if not trusted:
            # 识别到的牌不足且没有可信“完整手牌”标记：可能是漏识别，
            # 禁止直接取消；WAIT 等更完整画面（task-33 会提供可信标记）。
            plan = _wait(f'{prefix}：提示要求 {required or "?"} 张'
                         f' {"/".join(names) or "响应牌"}，仅识别到 {len(matches)}，'
                         f'无可信完整手牌证据，暂停取消', ['response_evidence'])
            plan['response_evidence'] = evidence
            return plan
        if cancel:
            return click(cancel,
                         f'{prefix}：手牌完整且确认没有 {"/".join(names) or "所需响应牌"}，'
                         f'放弃本次响应', 'PASS', 'PASS', 1,
                         response_evidence=evidence)
        plan = _wait(f'{prefix}：没有所需响应牌且未识别到取消按钮', ['control:cancel'])
        plan['response_evidence'] = evidence
        return plan

    def _prompt_window_plan(self, frame, click, *, hand, board, confirm, cancel,
                            prompt):
        recognized = [card for card in hand or ()
                      if isinstance(card, dict) and card.get('status') == 'RECOGNIZED'
                      and _clean_point(card.get('center'))]
        # 1) 花色选择（周瑜反间等）：选自己手牌里该花色最多的。
        suit_choices = frame.get('suit_choices') or ()
        if suit_choices:
            suit_map = {'黑桃': 'spade', '红桃': 'heart', '梅花': 'club', '方块': 'diamond'}
            counts = {}
            for card in recognized:
                suit = str(card.get('suit') or '')
                counts[suit] = counts.get(suit, 0) + 1
            best = max(suit_choices,
                       key=lambda row: counts.get(suit_map.get(row['suit'], ''), 0))
            return click({'id': 'suit_choice', 'label_zh': best['suit'],
                          'center': list(best['center'])},
                         f'选择花色：{best["suit"]}（手牌中该花色最多）',
                         'SKILL', 'SELECT_TARGET', 2, suit=best['suit'])
        # 2) 火攻/展示：选一张最不心疼的手牌展示/弃置。
        if frame.get('reveal_request') or frame.get('fire_attack_discard'):
            playable = [card for card in recognized if card.get('playable') is not False]
            pool = playable or recognized
            if pool:
                reveal = min(pool, key=_keep_value)
                face = {'name': reveal.get('name'), 'suit': reveal.get('suit'),
                        'rank': reveal.get('rank')}
                self.card_pick_at = time.monotonic()
                return click(reveal,
                             f'展示/弃置代价最小的手牌：{reveal.get("name")}'
                             f'（{reveal.get("suit")}{reveal.get("rank")}）',
                             'RESPOND', 'SELECT_CARD', 2, card=reveal.get('name'),
                             structured={'kind': 'USE_CARD', 'card': face})
            return _wait('展示/火攻窗口但手牌未读全，暂停', ['hand_incomplete'])
        """Ordered skill/prompt operations: response -> cost -> target -> confirm.

        Every click point comes from frame evidence (recognized button centre,
        confirmed hand card centre, confirmed seat anchor). No evidence => WAIT.
        Returns a plan or None when this frame carries no prompt-window evidence.
        """
        observation = frame.get('prompt_observation') or {}
        observation = observation if isinstance(observation, dict) else {}
        text = _frame_prompt_text(frame)
        prompt_class = str(observation.get('prompt_class') or '')
        skill = self._skill_context(frame)
        own_skill = (bool(skill['name']) and skill['actor'] == 'SELF'
                     and bool(skill.get('explicit')))
        if not (confirm or cancel):
            return _wait('提示窗口未识别到可点击的确定/取消按钮，等待画面稳定',
                         ['control:prompt_button'])
        # 0) Prompt sentence wins over the skill banner: "是否使用【卡名】"/无懈
        #    窗口必须先选该牌，再点确定；横幅里的技能名不能单独决定语义。
        request_card, request_kind = _prompt_card_request(frame)
        requested_names, requested_count, trusted = _response_request(frame)
        if request_card and not (requested_names
                                 and request_kind not in ('NULLIFICATION',
                                                          'NULLIFICATION_WINDOW')):
            return self._response_plan(
                frame, click, hand=hand, confirm=confirm, cancel=cancel,
                names=[request_card],
                count=_required_card_count(text) or 1, trusted=trusted,
                prefix=f'提示要求使用/打出 {request_card}',
                suggestion=(_response_suggestion(
                    frame, requested_names or [request_card])
                    or _prompt_request_conversion(
                        frame, requested_names or [request_card])))
        # 1) Response window inside a panel: play the requested card then confirm.
        if requested_names or prompt_class == 'RESPONSE_CARD':
            return self._response_plan(
                frame, click, hand=hand, confirm=confirm, cancel=cancel,
                names=requested_names, count=requested_count, trusted=trusted,
                prefix='响应窗口',
                suggestion=(_response_suggestion(frame, requested_names)
                            or _prompt_request_conversion(frame, requested_names)))
        # 2) Card cost / selection window: pick confirmed cards then confirm.
        card_cost = (skill['cost_type'] == 'CARD'
                     or prompt_class == 'SELECT_CARD'
                     or skill['phase'] == 'SELECT_CARD'
                     or bool(re.search(r'([0-9]+|[一二三四五六七八九十])\s*张', text))
                     or any(word in text for word in
                            ('请弃牌', '选择一张', '选一张', '弃一张', '弃置一张')))
        count = _required_card_count(observation.get('prompt_text') or text)
        if card_cost and count is None:
            count = 1
        selected = [card for card in hand if card.get('selected')]
        if card_cost and count and len(selected) >= count:
            if confirm:
                return click(confirm, f'选牌窗口：已选 {len(selected)}/{count} 张，点击确定',
                             'SKILL', 'CONFIRM', count + 1, expect='STAGE_CHANGED',
                             skill=skill['name'])
            return _wait('已选够费用牌但未识别到确定按钮', ['control:confirm'])
        if card_cost:
            # 选牌窗口只需要“够足够数量的已确认牌”，不要求整手牌全部识别
            # （未知槽位不影响选择已知牌）。
            options = [card for card in hand if card.get('status') == 'RECOGNIZED'
                       and _clean_point(card.get('center'))]
            if len(options) < count:
                return _wait('可用于选择的已确认手牌不足，暂停选牌')
            chosen = min(options, key=_keep_value)
            # 把“选够 N 张 + 确定”作为一个结构化动作交给固定点击程序执行，
            # 避免逐帧单击时“选中状态不变”被误判为无效。
            ordered = list(selected)
            for card in sorted(options, key=_keep_value):
                if len(ordered) >= count:
                    break
                if card not in ordered:
                    ordered.append(card)
            cost_faces = [{'name': card.get('name'), 'suit': card.get('suit'),
                           'rank': card.get('rank'),
                           'center': list(_clean_point(card.get('center')))}
                          for card in ordered]
            structured = {'kind': 'SKILL_SELECT', 'skill': skill['name'],
                          'cost_cards': cost_faces, 'targets': []}
            return click(chosen, f'选牌窗口：选择已确认手牌 {chosen.get("name")}'
                                 f'（{len(selected) + 1}/{count}）',
                         'SKILL', 'SELECT_CARD', count + 1, card=chosen.get('name'),
                         skill=skill['name'], structured=structured)
        # 3) HP cost: the prompt itself says the fee is HP, confirm directly.
        if '失去' in text and '体力' in text and confirm:
            return click(confirm, f'技能费用：失去体力（{skill["name"] or "技能"}），点击确定',
                         'SKILL', 'CONFIRM', 2, expect='STAGE_CHANGED',
                         skill=skill['name'])
        # 4) Target window: click the unique confirmed legal target then confirm.
        target_hint = (prompt_class == 'SELECT_TARGET'
                       or skill['phase'] == 'SELECT_TARGET'
                       or '选择目标' in text or '选择一名' in text)
        if target_hint:
            selected_targets = [role for role in (frame.get('selected_targets') or ())
                                if role in TARGET_ROLES]
            if selected_targets and confirm:
                return click(confirm, '目标窗口：已选目标，点击确定', 'SKILL', 'CONFIRM', 3,
                             expect='STAGE_CHANGED', target=selected_targets[0])
            role = self._pick_target_role(frame)
            if role is None:
                candidates = self._target_candidates(frame)
                if candidates:
                    prompt_key = (str(text)[:40], tuple(candidates))
                    if prompt_key != self._target_prompt_key:
                        self._target_prompt_key = prompt_key
                        self._target_click_counts = {}
                    counts = self._target_click_counts
                    candidates = sorted(candidates,
                                        key=lambda r: (counts.get(r, 0),
                                                       candidates.index(r)))
                    role = candidates[0]
                    counts[role] = counts.get(role, 0) + 1
            if role:
                return click(None, f'目标窗口：点击目标 {role}（尝试 {self._target_click_counts.get(role, 0)}）',
                             'SKILL', 'SELECT_TARGET', 3, role=role)
            return _wait('目标窗口未确认合法目标，暂停点击', ['target_evidence'])
        # 5) Own active skill confirmation: confirm/activate instead of cancel.
        #    Only when the prompt sentence asks about the skill itself; a card-use
        #    sentence was already handled above and never reaches here.
        class_blocked = prompt_class in ('RESPONSE_CARD', 'NULLIFICATION')
        if own_skill and not class_blocked:
            try:
                skill_mode = classify_skill_trigger(skill['name'], frame)['mode']
            except Exception:
                skill_mode = 'BUTTON'
            if skill_mode == 'NONE':
                plan = _wait(f'被动/锁定技【{skill["name"]}】自动发动，不需要点击')
                plan['structured_action'] = {'kind': 'PASSIVE', 'skill': skill['name']}
                return plan
        if own_skill and confirm and not class_blocked \
                and self._skill_trigger_text(text, skill):
            return click(confirm,
                         f'发动已确认主动技【{skill["name"]}】（{skill["actor"]}）',
                         'SKILL', 'CONFIRM', 2, expect='STAGE_CHANGED',
                         skill=skill['name'],
                         structured={'kind': 'PROMPT_RESPONSE',
                                     'skill': skill['name'],
                                     'decision': 'CONFIRM'})
        return None

    def _active_skill_plan(self, frame, click, board):
        """出牌阶段主动技：有可用技能按钮且本回合未用过 → 点技能按钮。"""
        buttons = [row for row in (frame.get('skill_buttons') or ())
                   if isinstance(row, dict) and (row.get('name') or row.get('skill'))
                   and row.get('enabled') is not False]
        if not buttons:
            return None
        catalog = {row['name']: row['type']
                   for row in (frame.get('skill_catalog') or ()) if isinstance(row, dict)}
        for row in buttons:
            name = str(row.get('name') or row.get('skill'))
            if name in self._turn_skill_used:
                continue
            type_ = catalog.get(name)
            if type_ == 'CONVERT':
                continue  # 转化技只能在出牌/响应时通过材料牌使用，不点“发动”
            if type_ not in ('ACTIVE_PLAY', 'UNKNOWN') and name not in FALLBACK_ACTIVE:
                continue
            attempts = self._target_click_counts.get(('skill', name), 0)
            if attempts >= 2:
                continue
            self._target_click_counts[('skill', name)] = attempts + 1
            self._turn_skill_used.add(name)
            center = row.get('center')
            control = {'id': 'skill_' + name, 'label_zh': name,
                       'center': list(center) if isinstance(center, (list, tuple)) else None}
            point = _clean_point(center)
            if point is None:
                continue
            return click({'id': 'skill_' + name, 'label_zh': name,
                          'center': [point[0], point[1]]},
                         f'发动主动技【{name}】', 'SKILL', 'SELECT_SKILL', 2,
                         skill=name,
                         structured={'kind': 'USE_SKILL', 'skill': name})
        return None

    # ---- decision ------------------------------------------------------
    EQUIP_NAMES = {
        '诸葛连弩', '寒冰剑', '青釭剑', '雌雄双股剑', '丈八蛇矛', '贯石斧',
        '方天画戟', '麒麟弓', '古锭刀', '朱雀羽扇', '八卦阵', '仁王盾', '藤甲',
        '白银狮子', '赤兔', '的卢', '爪黄飞电', '绝影', '大宛', '紫骍', '骅骝',
    }

    def _simple_plan(self, frame, click, *, controls, hand, board, stage, labels):
        """稳定小核心：不做技能/转化/AI，只做最基础可验证的动作。"""
        recognized = [card for card in hand
                      if card.get('status') == 'RECOGNIZED'
                      and _clean_point(card.get('center'))
                      and card.get('playable') is not False]

        def use_card(card, targets=None, reason=''):
            face = {'name': card.get('name'), 'suit': card.get('suit'),
                    'rank': card.get('rank'),
                    'center': list(card.get('center') or ())}
            return click(card, reason or f'出牌：{card.get("name")}',
                         'USE_CARD', 'SELECT_CARD', 2, card=card.get('name'),
                         structured={'kind': 'USE_CARD', 'card': face,
                                     'targets': list(targets or ())})

        def respond(card, reason=''):
            face = {'name': card.get('name'), 'suit': card.get('suit'),
                    'rank': card.get('rank')}
            return click(card, reason or f'响应：{card.get("name")}',
                         'RESPOND', 'SELECT_CARD', 2, card=card.get('name'),
                         structured={'kind': 'RESPOND', 'card': face})

        if stage == 'DISCARD_SELECTION':
            selected = [card for card in hand if card.get('selected')]
            need = frame.get('discard_count')
            if not isinstance(need, int):
                own_hp = (board.get('SELF') or {}).get('hp')
                need = max(0, len(hand) - (own_hp if isinstance(own_hp, int) else 0))
            need = max(0, int(need))
            if len(selected) >= need and need > 0:
                confirm = labels.get('确定') or labels.get('弃牌')
                if confirm:
                    return click(confirm, f'弃牌完成（{len(selected)}/{need}），确定',
                                 'DISCARD', 'CONFIRM', need + 1, expect='STAGE_CHANGED')
                return _wait('已选够弃牌但未找到确定按钮')
            pool = [card for card in recognized if not card.get('selected')]
            if pool:
                chosen = min(pool, key=_keep_value)
                return click(chosen, f'弃牌：{chosen.get("name")}'
                                     f'（{len(selected) + 1}/{need}）',
                             'DISCARD', 'SELECT_CARD', need + 1,
                             card=chosen.get('name'))
            return _wait('弃牌窗口手牌不足，等待读屏')

        if stage == 'CARD_PICK':
            # 已选中牌后会出现“确定/使用”：必须先确认，否则牌不会进手。
            confirm = labels.get('确定') or labels.get('使用') or labels.get('取')
            if confirm:
                return click(confirm, '明牌：确认选择', 'PICK_CARD', 'CONFIRM', 2,
                             expect='STAGE_CHANGED')
            cards = [card for card in (frame.get('public_cards') or ())
                     if isinstance(card, dict) and card.get('name')
                     and _clean_point(_public_card_source(card)[0])]
            if cards:
                chosen = max(cards, key=_keep_value)
                return click(chosen, f'明牌选择：{chosen.get("name")}',
                             'PICK_CARD', 'PICK_CARD', 2)
            return _wait('明牌区未识别到可点牌，等待')

        if stage in ('PROMPT_PANEL', 'SKILL_PROMPT', 'SELECT_TARGET', 'SELECT_CARD'):
            requested = [str(name) for name in (frame.get('requested_response') or ())
                         if name]
            if frame.get('rescue') and '桃' not in requested:
                requested.append('桃')
            if requested:
                matches = [card for card in recognized
                           if str(card.get('name')) in requested]
                if matches:
                    chosen = matches[0]
                    if chosen.get('selected'):
                        confirm = labels.get('确定') or labels.get('使用')
                        if confirm:
                            return click(confirm, '响应：已选牌，确定',
                                         'RESPOND', 'CONFIRM', 2, expect='STAGE_CHANGED')
                    return respond(chosen)
            for label in ('取消', '不出', '放弃'):
                if label in labels:
                    return click(labels[label], f'响应窗口：{label}',
                                 'SKILL', 'CONFIRM', 2)
            confirm = labels.get('确定') or labels.get('使用')
            if confirm:
                return click(confirm, '提示窗口：确定', 'SKILL', 'CONFIRM', 2,
                             expect='STAGE_CHANGED')
            return _wait('提示窗口没有可用证据，等待读屏')

        if stage == 'PLAY':
            enemies = [(role, row) for role, row in board.items()
                       if isinstance(row, dict) and row.get('relationship') == 'ENEMY'
                       and (row.get('hp') or 0) > 0]
            own_seat = frame.get('own_seat')
            offsets = {'SELF': 0, 'RIGHT': 1, 'TOP': 2, 'LEFT': 3}
            own_hp_value = (board.get('SELF') or {}).get('hp')
            peaches = [card for card in recognized if card.get('name') == '桃']
            # 残血（<=2）优先吃桃自救，而不是继续进攻。
            if peaches and isinstance(own_hp_value, int) and own_hp_value <= 2:
                return use_card(peaches[0], [], f'残血（{own_hp_value}血）优先用【桃】')
            attacks = [card for card in recognized
                       if str(card.get('name')) in ('杀', '火杀', '雷杀')]
            if attacks and enemies and own_seat:
                role = min(enemies, key=lambda item: item[1].get('hp') or 10)[0]
                seat = (int(own_seat) - 1 + offsets.get(role, 0)) % 4 + 1
                return use_card(attacks[0], [seat],
                                f'出【{attacks[0].get("name")}】→{seat}号位')
            for name in ('无中生有', '五谷丰登'):
                cards = [card for card in recognized if card.get('name') == name]
                if cards:
                    return use_card(cards[0], [], f'收益牌：{name}')
            equip = [card for card in recognized if card.get('name') in self.EQUIP_NAMES]
            if equip:
                return use_card(equip[0], [], f'装备：{equip[0].get("name")}')
            own_hp = (board.get('SELF') or {}).get('hp')
            own_max = frame.get('own_max_hp') or (board.get('SELF') or {}).get('max_hp')
            if peaches and isinstance(own_hp, int) and isinstance(own_max, int) \
                    and own_hp < own_max:
                return use_card(peaches[0], [], '自己未满血，用【桃】回复')
            end = labels.get('结束出牌') or labels.get('结束')
            if end:
                return click(end, '没有正收益动作，结束出牌', 'END_PHASE', 'END_PHASE', 1)
            return _wait('出牌阶段没有可执行动作，等待读屏')
        return None

    def plan(self, frame):
        self.last_candidates = []
        self.proposed_pending = None
        controls = {c.get('id'): c for c in frame.get('controls') or () if isinstance(c, dict)}
        stage = frame['stage']
        # 阶段以“局面叙述/事件”为准：出牌阶段与弃牌阶段互斥；
        # 被乐不思蜀/兵粮寸断跳过出牌阶段时，不能把弃牌阶段当作可出牌。
        phase_auth = ((frame.get('situation') or {}).get('phase') or {}).get('code')
        early_prompt = str(frame.get('prompt') or '')
        disc_prompt = ('请弃牌' in early_prompt or '点击确定弃牌' in early_prompt
                       or isinstance(frame.get('discard_count'), int))
        if phase_auth == 'DISCARD' and stage in ('PLAY', 'DISCARD_SELECTION'):
            stage = 'DISCARD_SELECTION'
        elif phase_auth in ('PREPARE', 'JUDGE', 'DRAW', 'FINISH') and stage in (
                'PLAY', 'DISCARD_SELECTION'):
            stage = 'WAIT_PHASE'
        elif phase_auth == 'PLAY' and stage == 'DISCARD_SELECTION' and not disc_prompt:
            stage = 'PLAY'
        if stage == 'WAIT_PHASE':
            return _wait(f'当前为 {phase_auth} 阶段，等待出牌/弃牌窗口', ['phase'])
        frame['stage'] = stage
        frame['phase_authoritative'] = phase_auth
        hand = [c for c in frame.get('hand') or () if isinstance(c, dict)]
        board = frame.get('board') or {}
        self.proposed_draft_slot = None
        if stage != 'SELECT_GENERAL':
            # 选将界面会与 UNKNOWN 抖动几帧；1.5s 内回来视为同一窗口，不重置计时。
            if time.monotonic() - self.general_seen_at > 1.5:
                self.general_seen_at = 0.0
                self.draft_slot = None
                self.verified_draft_slot = None
        labels = {c.get('label_zh'): c for c in frame.get('controls') or ()
                  if isinstance(c, dict) and c.get('label_zh')}
        visible_timing = 'turn_context' in frame
        world_view = (frame.get('state_sync') or {}).get('observable_state') or {}
        own_play = (world_view.get('current_turn_player') == 'P3' and
                    world_view.get('current_phase') == 'PLAY' and
                    world_view.get('current_window') == 'PHASE_ACTIVE_WINDOW')
        response_window = world_view.get('response_actor') == 'P3'
        prompt = frame.get('prompt', '')

        def click(control, reason, action_kind='USE_CARD', step='SELECT_CARD',
                  total_steps=2, *, role=None, calibrated=False, expect=None,
                  structured=None, **data):
            plan = self._click_plan(frame, control, reason, action_kind, step,
                                    total_steps, role=role, calibrated=calibrated,
                                    expect=expect, **data)
            if plan.get('kind') == 'CLICK':
                if structured is None:
                    structured = self._derive_structured(
                        frame, action_kind, step, control, data, role)
                if structured:
                    plan['structured_action'] = structured
            return plan

        # 简单模式（稳定优先，SGS_SIMPLE=1 开启，启动器默认打开）：
        # 只做基础出牌/响应/弃牌；完整策略/技能/转化/AI 仍保留在 SGS_SIMPLE 未开时。
        if os.environ.get('SGS_SIMPLE') == '1' and stage in (
                'PLAY', 'DISCARD_SELECTION', 'PROMPT_PANEL', 'SKILL_PROMPT',
                'SELECT_TARGET', 'SELECT_CARD', 'CARD_PICK'):
            simple_plan = self._simple_plan(frame, click, controls=controls,
                                            hand=hand, board=board, stage=stage,
                                            labels=labels)
            if simple_plan is not None:
                return simple_plan
        if stage == 'MULLIGAN':
            keep = controls.get('keep_hand')
            if keep is None:
                return _wait('换牌界面未识别到“保留手牌”按钮，暂停点击', ['control:keep_hand'])
            return click(keep, '保留初始手牌；不使用换牌资源', 'KEEP_HAND', 'KEEP_HAND', 1)
        if stage == 'LOBBY_MODE':
            card = controls.get('mode_card_2v2') or controls.get('mode_card_5p')
            if card:
                return click(card, f"好友房：进入 {card.get('label_zh')} 模式",
                             'OPEN_ROOM', 'OPEN_ROOM', 1)
            return _wait('好友房模式列表未识别到可用模式', ['control:mode_card'])
        if stage == 'LOBBY':
            room = controls.get('open_friend_room')
            if not room:
                # 通用 UI 文字扫描兜底：大厅里“好友房”文字的位置随版本变化。
                for row in frame.get('ui_texts') or ():
                    if isinstance(row, dict) and '好友房' in str(row.get('text') or ''):
                        center = row.get('center')
                        if isinstance(center, (list, tuple)) and len(center) == 2:
                            room = {'id': 'open_friend_room_text',
                                    'label_zh': '好友房', 'center': list(center),
                                    'source': 'UI_TEXT_SCAN'}
                            break
            if not room:
                # 最后一档：大厅固定布局（实测位置，随版本可能变，仅在 OCR 缺失时用）
                room = {'id': 'open_friend_room_fixed', 'label_zh': '好友房',
                        'center': [37, 630], 'source': 'LOBBY_FIXED'}
            return click(room, '大厅：进入好友房', 'OPEN_ROOM', 'OPEN_ROOM', 1)
        if stage == 'HUMAN_ROOM':
            filled = frame.get('room_slots_filled')
            required = frame.get('room_slots_required') or 5
            fill = controls.get('fill_room')
            start = controls.get('human_start') or next(
                (c for c in frame['controls'] if '开始' in c.get('label_zh', '')), None)
            # 有“开始游戏”按钮就直接开始（房间是否满由游戏判断）；
            # 没有开始按钮才去一键填满，避免满员房间反复点“一键填满”。
            if start:
                return click(start, '房间已就绪，自动开始匹配', 'START_GAME', 'START_GAME', 1)
            if fill and isinstance(filled, int) and filled < required:
                return click(fill, f'房间空位未满（已就位 {filled}/{required}），先一键填满',
                             'FILL_ROOM', 'FILL_ROOM', 1)
            return _wait('房间已就绪，但未找到开始按钮', ['control:human_start'])
        if stage == 'MATCH_RESULT':
            if 'return_room' in controls:
                return click(controls['return_room'], '对局结束，返回房间',
                             'BACK_ROOM', 'BACK_ROOM', 1)
            return _wait('等待识别返回房间按钮', ['control:return_room'])
        if stage == 'DEAD_SPECTATING':
            # 阵亡界面提示“按左上角退出按钮”，但该按钮位置不稳定；
            # 以等待本局结束→结算→返回房间 的路径自动继续（已验证可用）。
            return _wait('自身阵亡，等待本局结束后自动返回房间')
        confirm = labels.get('出牌') or _pick_button(frame, CONFIRM_LABELS)
        if confirm and confirm.get('enabled') is False:
            confirm = None
        cancel = _pick_button(frame, CANCEL_LABELS)
        end = labels.get('结束') or labels.get('结束出牌') or labels.get('弃牌')
        if stage == 'SELECT_GENERAL':
            draft = frame.get('draft') or {}
            if not self.general_seen_at:
                self.general_seen_at = time.monotonic()
            if time.monotonic() - self.general_seen_at < 0.7:
                return _wait('等待选将界面稳定')
            if self.draft_slot is not None:
                slot, template_id = self.draft_slot
                confirm_control = labels.get('确定') or labels.get('确认') or confirm
                if (not frame.get('selected_general')
                        and time.monotonic() - float(getattr(self, 'draft_clicked_at', 0.0)) > 0.4):
                    # 已点候选但没检测到金色选中：客户端可能仍需要一次“确定”，
                    # 补点一次；不改变“无证据不猜”原则（位置来自已标定的确认区）。
                    self.draft_confirm_fallback = True
                    return click({'id': 'general_confirm', 'center': [215, 747]},
                                 f"补点确定选将（候选 {str(template_id or slot).rsplit('/', 1)[-1]}）",
                                 'SELECT_GENERAL', 'CONFIRM_GENERAL', 2,
                                 slot=slot, template_id=template_id, calibrated=True)
                selected = next((c for c in draft.get('candidates', [])
                                 if c.get('slot') == slot and c.get('template_id') == template_id), None)
                highlight = draft.get('selected_slot')
                verified = self.input_driven and self.verified_draft_slot == self.draft_slot
                conflicting = any(c.get('slot') == slot and c.get('template_id') not in (None, template_id)
                                  for c in draft.get('candidates', []))
                observed = selected and highlight == slot and not self.input_driven
                if (frame.get('selected_general') and not conflicting
                        and (observed or (verified and highlight in (None, slot)))):
                    return click({'id': 'general_confirm', 'center': [215, 747]},
                                 f"确认已选武将：{str(template_id or slot).rsplit('/', 1)[-1]}", 'SELECT_GENERAL',
                                 'CONFIRM_GENERAL', 2, slot=slot, template_id=template_id,
                                 calibrated=True)
                return _wait('等待看见指定武将被选中且确认按钮可用')
            candidate = draft.get('recommendation')
            if candidate is None:
                named = [c for c in draft.get('candidates') or ()
                         if c.get('name') and c.get('template_id') and c.get('center')]
                named.sort(key=lambda c: float(c.get('score') or 0.0), reverse=True)
                candidate = named[0] if named else None
            if candidate is None:
                # 名字没读全也不要卡住选将：按分数挑一个有坐标的候选并确认。
                clickable = [c for c in draft.get('candidates') or ()
                             if _clean_point(c.get('center')) and c.get('slot') is not None]
                clickable.sort(key=lambda c: float(c.get('score') or 0.0), reverse=True)
                candidate = clickable[0] if clickable else None
            if candidate is None:
                return _wait('座次或可比较的武将信息不足，等待读屏')
            self.proposed_draft_slot = (candidate['slot'], candidate['template_id'])
            if not self.input_driven:
                self.draft_slot = self.proposed_draft_slot
            if self.input_driven:
                self.draft_clicked_at = time.monotonic()
            display_name = candidate.get('name') or candidate.get('template_id') or f"候选{candidate.get('slot')}"
            return click(candidate, f"{draft['seat']}号位推荐：{display_name}",
                         'SELECT_GENERAL', 'SELECT_GENERAL_CARD', 2,
                         slot=candidate['slot'], template_id=candidate['template_id'])
        if stage == 'CARD_PICK':
            if time.monotonic() - self.card_pick_at < 1.2:
                return _wait('等待明牌选择结算')
            cards = [c for c in frame.get('public_cards') or ()
                     if isinstance(c, dict) and c.get('name') and c.get('suit')
                     and c.get('rank') is not None and _public_card_source(c)[0] is not None]
            if not cards:
                return _wait('明牌区未识别出可点击的已确认牌面，暂停点击', ['public_cards'])
            self.card_pick_at = time.monotonic()
            prompt_text = str(prompt or frame.get('prompt') or '')
            if any(word in prompt_text for word in ('弃置', '获得')) and any(
                    word in prompt_text for word in ('拆', '顺', '一张牌')):
                threat = ('乐不思蜀', '兵粮寸断', '闪电', '诸葛连弩', '寒冰剑',
                          '青釭剑', '雌雄双股剑', '丈八蛇矛', '贯石斧', '方天画戟',
                          '麒麟弓', '古锭刀', '朱雀羽扇', '八卦阵', '仁王盾',
                          '藤甲', '白银狮子')
                risky = [card for card in cards if card.get('name') in threat]
                if risky:
                    chosen_risky = max(risky, key=_keep_value)
                    return click(chosen_risky,
                                 f'拆/顺：优先处理高威胁牌 {chosen_risky.get("name")}',
                                 'PICK_CARD', 'PICK_CARD', 1)
            chosen = max(cards, key=_keep_value)
            return click(chosen, f'五谷/明牌区：选保留价值最高的 {chosen.get("name")}'
                                 f'（{chosen.get("suit")}{chosen.get("rank")}）',
                         'PICK_CARD', 'PICK_CARD', 1)
        if self.pending:
            pending_plan = self._pending_plan(
                frame, click, hand=hand, board=board, confirm=confirm,
                cancel=cancel, visible_timing=visible_timing, world_view=world_view)
            if pending_plan is not None:
                return pending_plan
        if self._is_prompt_window(stage, frame, confirm, cancel, prompt):
            window_plan = self._prompt_window_plan(
                frame, click, hand=hand, board=board, confirm=confirm,
                cancel=cancel, prompt=prompt)
            if window_plan is not None:
                return window_plan
            text_now = str(prompt or frame.get('ui_text_joined') or '')
            # 兜底：提示里出现“是否发动/你可以发动/是否使用 + 我方技能名” → 确认发动。
            catalog_names = [row.get('name') for row in (frame.get('skill_catalog') or ())
                             if isinstance(row, dict) and row.get('name')]
            if confirm:
                # 条件触发技（反馈/遗计/刚烈…）：技能窗口已识别出技能名，
                # 即使目录为空/提示文字缺失，也按“发动”确认（不选取消）。
                trigger_name = None
                for key in ('skill_prompt', 'skill_window'):
                    row = frame.get(key)
                    if isinstance(row, dict):
                        trigger_name = (row.get('skill') or row.get('name')
                                        or row.get('prompt_skill'))
                        if trigger_name:
                            break
                skill_types = {row.get('name'): row.get('type')
                               for row in (frame.get('skill_catalog') or ())
                               if isinstance(row, dict)}
                if skill_types.get(str(trigger_name)) == 'CONVERT':
                    trigger_name = None  # 转化技不是“发动/确认”类技能
                own_names = set(catalog_names)
                own_names.update(str(n) for n in (frame.get('known_skill_names') or ()))
                banner_row = frame.get('skill_banner') or {}
                if isinstance(banner_row, dict):
                    for row in banner_row.get('skills') or ():
                        if isinstance(row, dict) and row.get('name'):
                            own_names.add(str(row['name']))
                skills_own = bool(own_names) and str(trigger_name) in own_names
                if trigger_name and skills_own:
                    return click(confirm, f'发动触发技【{trigger_name}】', 'SKILL', 'CONFIRM', 2,
                                 expect='STAGE_CHANGED', skill=trigger_name,
                                 structured={'kind': 'PROMPT_RESPONSE', 'skill': str(trigger_name),
                                             'decision': 'CONFIRM'})
            if confirm and text_now:
                for name in catalog_names:
                    if name and name in text_now and any(
                            word in text_now for word in ('是否发动', '你可以发动',
                                                          '是否使用', '发动【', '使用【')):
                        return click(confirm, f'发动技能【{name}】', 'SKILL', 'CONFIRM', 2,
                                     expect='STAGE_CHANGED', skill=name,
                                     structured={'kind': 'PROMPT_RESPONSE', 'skill': name,
                                                 'decision': 'CONFIRM'})
            # 明确的“点击确定/确认/展示”提示：按钮已识别就直接确定（不猜坐标）。
            if confirm and any(word in text_now for word in
                               ('点击确定', '点击确', '确定展示', '确认展示', '选择完毕', '展示一张')):
                return click(confirm, '提示窗口：按提示点击确定',
                             'SKILL', 'CONFIRM', 2, expect='STAGE_CHANGED')
            return _wait('操作提示窗口存在但无法按证据推进（不默认取消），暂停点击',
                         ['prompt_window'])
        if stage == 'DISCARD_SELECTION':
            # 画面已经识别为弃牌界面，这是直接证据；世界时序字段只用于
            # 明确冲突时阻断（未知时不猜测，也不无限等待）。
            turn = world_view.get('current_turn_player')
            phase = world_view.get('current_phase')
            if visible_timing and turn not in (None, 'P3'):
                return _wait('世界状态确认当前不是自己的回合，暂停弃牌点击')
            if visible_timing and phase not in (None, 'DISCARD'):
                return _wait('世界状态确认当前不是弃牌阶段，暂停弃牌点击')
            # 弃牌只要求“知道该弃几张 + 有位置的牌够选”，不要求牌面全部识别
            # （弃牌动作本身不需要牌面身份）。
            selectable = [c for c in hand if _clean_point(c.get('center'))]
            own_hp = board.get('SELF', {}).get('hp')
            request = frame.get('prompt_request') or {}
            required = frame.get('discard_count')
            if required is None and isinstance(request, dict) \
                    and request.get('kind') == 'DISCARD':
                need = request.get('need') if isinstance(request.get('need'), dict) else {}
                required = need.get('count')
                if required is None:
                    required = request.get('cards_needed')
                try:
                    required = int(required) if required is not None else None
                except (TypeError, ValueError):
                    required = None
            if required is None and isinstance(own_hp, int):
                required = max(0, len(hand) - own_hp)
            if required is None:
                return _wait('未读准弃牌数量或体力，暂停弃牌')
            if len(selectable) < required:
                return _wait('弃牌数量超过已识别手牌位置，等待更完整画面')
            selected = [c for c in hand if c.get('selected')]
            evidence = {'hand': [(c.get('name'), c.get('status')) for c in hand],
                        'hand_complete': frame.get('hand_complete'),
                        'own_hp': own_hp, 'required': required,
                        'selected': len(selected),
                        'discard_mode': frame.get('discard_mode'),
                        'discard_count_source': frame.get('discard_count_source')}
            # 只有“已选数 == 应弃数”才允许确定；客户端自动选择也必须核对。
            if len(selected) == required:
                if required == 0 and confirm:
                    return click(confirm, '应弃 0 张，直接确认弃牌',
                                 'DISCARD', 'CONFIRM', 1, discard_evidence=evidence)
                if confirm:
                    return click(confirm,
                                 f'已选 {len(selected)}/{required} 张，确认弃牌',
                                 'DISCARD', 'CONFIRM', required + 1,
                                 discard_evidence=evidence)
                return _wait(f'已选 {len(selected)}/{required} 张但未识别到确定按钮',
                             ['control:confirm'])
            if len(selected) > required:
                chosen = max(selected, key=_keep_value)
                return click(chosen,
                             f'多选了 {len(selected) - required} 张，取消选择保留价值最高的牌',
                             'DISCARD', 'SELECT_CARD', required + 1,
                             card=chosen.get('name'), discard_evidence=evidence)
            options = [c for c in selectable if not c.get('selected')
                       and c.get('status') == 'RECOGNIZED']
            if not options:
                # 已识别的牌不够时，才考虑牌面未知但位置已知的牌（弃牌不需要读牌面）
                options = [c for c in selectable if not c.get('selected')]
            if not options:
                return _wait('弃牌选择与数量不一致，等待画面更新')
            chosen = min(options, key=_keep_value)
            return click(chosen,
                         f'按应弃 {required} 张选牌：还需选 {required - len(selected)} 张',
                         'DISCARD', 'SELECT_CARD', required + 1,
                         card=chosen.get('name'), discard_evidence=evidence)
        requested_names, requested_count, trusted = _response_request(frame)
        requested = (world_view.get('requested_cards') if response_window else None
                     ) if visible_timing else frame.get('requested_response')
        if requested_names:
            return self._response_plan(
                frame, click, hand=hand, confirm=confirm, cancel=cancel,
                names=requested_names, count=requested_count, trusted=trusted,
                prefix='响应窗口',
                suggestion=(_response_suggestion(frame, requested_names)
                            or _prompt_request_conversion(frame, requested_names)))
        if '发动' in prompt:
            # Skill prompts must be handled by the ordered prompt-window branch;
            # reaching here means no confirmed button/evidence, so do not cancel.
            return _wait('检测到“发动”提示，但未确认可点击的发动/确定按钮，暂停点击',
                         ['control:confirm'])
        turn = world_view.get('current_turn_player')
        phase = world_view.get('current_phase')
        if visible_timing and turn not in (None, 'P3'):
            # 画面证据优先：有“结束出牌”按钮/“当前应当你出牌了”提示时，
            # 即使世界回合信息暂时滞后，也按自己回合处理。
            screen_own_turn = ('结束出牌' in labels
                               or '应当你出牌' in str(frame.get('prompt') or '')
                               or '请选择' in str(frame.get('prompt') or ''))
            if not screen_own_turn:
                return _wait('世界状态确认当前不是自己的行动回合，暂停点击')
        if visible_timing and phase not in (None, 'PLAY'):
            return _wait('世界状态确认当前不是出牌阶段，暂停点击')
        self_turn = bool(frame.get('self_turn'))
        prompt_text = str(frame.get('prompt') or '')
        # 实机出牌栏并不总有“结束出牌”按钮（有时只有“确定”）：
        # 画面证据（提示“当前应当你出牌了”/“请选择”/结束按钮）都算主动出牌窗口。
        screen_own_turn = bool(end) or '应当你出牌' in prompt_text or '请选择' in prompt_text
        active = (stage == 'PLAY'
                  and (own_play or self_turn or not visible_timing or screen_own_turn))
        if not active:
            if self.turn_active:
                self.phase_uses.clear()
                self.wine = False
                self.banned.clear()
            self.turn_active = False
            return _wait('当前不是已识别的主动出牌窗口')
        self.turn_active = True
        # 每回合重置技能使用记录
        turn_key = (frame.get('round'), frame.get('own_seat'))
        if self._turn_skill_key != turn_key:
            self._turn_skill_key = turn_key
            self._turn_skill_used = set()
        skill_plan = self._active_skill_plan(frame, click, board)
        if skill_plan is not None:
            return skill_plan
        enemies = [role for role, p in board.items() if p.get('relationship') == 'ENEMY']

        def _role_seat(role):
            labels = frame.get('seat_labels') or {}
            seat = (labels.get(role) or {}).get('seat')
            if seat:
                try:
                    return int(seat)
                except (TypeError, ValueError):
                    pass
            own = frame.get('own_seat')
            cycle = {'SELF': 0, 'RIGHT': 1, 'TOP': 2, 'LEFT': 3}
            if own and role in cycle:
                return (int(own) + cycle[role] - 1) % 4 + 1
            return None

        import re as _re
        _dist_table = {}
        for _item in frame.get('ui_texts') or ():
            _m = _re.search(r'([一二三四])号位距离[:：]?\s*(\d+)',
                            str((_item or {}).get('text') or ''))
            if _m:
                _dist_table['一二三四'.index(_m.group(1)) + 1] = int(_m.group(2))

        _weapon = self.equipment.get('weapon') if isinstance(self.equipment, dict) else None
        _weapon_name = _weapon.get('name') if isinstance(_weapon, dict) else (
            _weapon if isinstance(_weapon, str) else None)
        _RANGE = {'诸葛连弩': 1, '寒冰剑': 2, '青釭剑': 2, '雌雄双股剑': 2,
                  '丈八蛇矛': 3, '贯石斧': 3, '方天画戟': 4, '麒麟弓': 5,
                  '古锭刀': 2, '朱雀羽扇': 4, '银月枪': 3, '连弩': 1}
        _attack_range = _RANGE.get(str(_weapon_name or ''), 1)

        def _distance(role):
            seat = _role_seat(role)
            if seat is not None and seat in _dist_table:
                return _dist_table[seat]
            return {'SELF': 0, 'LEFT': 1, 'RIGHT': 1, 'TOP': 2}.get(role, 1)

        def _distance_known(role):
            seat = _role_seat(role)
            return seat is not None and seat in _dist_table

        # 只有“读到过距离”且确实超出射程才排除；距离未知时保守按可选处理。
        _in_range = [role for role in enemies
                     if (not _distance_known(role)) or _distance(role) <= _attack_range]
        selectable = [role for role in (frame.get('selectable_targets') or ())
                      if role in _in_range]
        if selectable:
            _in_range = selectable
        preferred = (min(_in_range, key=lambda role: board[role].get('hp') or 10)
                     if _in_range else None)
        rows = []
        for card in hand:
            if not card.get('name') or card.get('status') != 'RECOGNIZED':
                continue
            if card.get('playable') is False:
                # 游戏把当前不可用的牌压暗了：点了也不会生效，跳过。
                continue
            rule = rule_for(card['name'])
            ops = {e['op'] for e in rule['effects']}
            target = None
            score = None
            slot = None
            why = ''
            if ops == {'EQUIP'}:
                slot = rule['effects'][0]['slot']
                score = 1 if slot not in self.equipment else -1
                why = '装备槽为空，先补装备'
            elif ops == {'DRAW'}:
                score = sum(e['count'] for e in rule['effects']) * WEIGHTS['draw'] - WEIGHTS['card']
                why = '摸牌收益高于保留这张牌的成本'
            elif ops == {'DAMAGE'}:
                if card['name'] in ('杀', '火杀', '雷杀') and sum(self.phase_uses[n] for n in ('杀', '火杀', '雷杀')):
                    continue  # More quota needs a confirmed modifier; do not invent it.
                if rule['target'].get('population') == 'OTHER_LIVING':
                    score = WEIGHTS['hp'] * sum(1 if p.get('relationship') == 'ENEMY' else -1 if p.get('relationship') == 'ALLY' else 0
                                               for p in board.values()) - WEIGHTS['card']
                    why = '群体伤害，按敌方/友方数量计价'
                elif preferred:
                    target = preferred
                    score = WEIGHTS['hp'] - WEIGHTS['card'] + 2 / max(1, board[target].get('hp') or 4)
                    why = f'单体伤害，优先体力较低的敌人 {target}'
                else:
                    # 没有攻击范围内的敌人：不要出【杀】类牌（否则会反复选不中目标而超时）。
                    continue
            elif ops == {'RECOVER'}:
                hp = board.get('SELF', {}).get('hp')
                maximum = frame.get('own_max_hp')
                if hp is not None and maximum is not None and hp < maximum:
                    score = WEIGHTS['hp'] - WEIGHTS['card']
                    why = '自己未满血，回复收益为正'
            elif 'WINE_NEXT_SLASH_BONUS' in ops and not self.wine and not self.phase_uses['酒'] and any(
                    c.get('name') in ('杀', '火杀', '雷杀') for c in hand):
                score = WEIGHTS['hp'] - 2 * WEIGHTS['card']
                why = '酒可以强化本回合的杀'
            if score is not None and score > 0 and (signature(card), target) not in self.banned:
                rows.append((score, card, target, slot, why))
        best = max(rows, key=lambda row: row[0]) if rows else None
        self.last_candidates = [{'card': card.get('name'), 'suit': card.get('suit'), 'rank': card.get('rank'),
                                 'target': target, 'score': round(float(score), 2), 'reason': why,
                                 'selected': bool(best and card is best[1] and target == best[2]),
                                 'rule_ref': rule_for(card['name'])['id']}
                                for score, card, target, slot, why in sorted(rows, key=lambda row: row[0], reverse=True)[:5]]
        if best:
            score, card, target, slot, why = best
            target_text = f"，目标 {target}" if target else ''
            if card.get('selected'):
                return click(card, '先解除客户端已有的手牌选择', 'CLEAR_SELECTION', 'SELECT_CARD', 1,
                             card=card['name'])
            return self.select(card, target, hand, click,
                               f'{why}；分值 {score:.2f}{target_text}', slot, score=score)
        # 主动转化：没有直接可出的【杀】时，尝试用转化技（武圣/龙胆/丈八等）出杀。
        try:
            from sgs_core.decision.conversions import rule_candidates
            enemies = [role for role, p in board.items()
                       if p.get('relationship') == 'ENEMY' and (p.get('hp') or 0) > 0]
            own_seat = frame.get('own_seat')
            offset = {'SELF': 0, 'RIGHT': 1, 'TOP': 2, 'LEFT': 3}
            if enemies and own_seat:
                role = min(enemies, key=lambda r: board[r].get('hp') or 10)
                seat = (int(own_seat) + offset.get(role, 0) - 1) % 4 + 1
                for cand in rule_candidates(frame, hand, '杀'):
                    materials = cand.get('cards') or []
                    if not materials:
                        continue
                    faces = [{'name': c.get('name'), 'suit': c.get('suit'),
                              'rank': c.get('rank')} for c in materials]
                    action = {'kind': 'CONVERT', 'skill': cand['skill'],
                              'cards': faces, 'as_card': '杀', 'targets': [seat]}
                    return click(materials[0],
                                 f'转化主动技 {cand["skill"]}：{materials[0].get("name")}'
                                 f'→杀（目标 {role}）', 'RESPOND', 'SELECT_CARD', 3,
                                 card=materials[0].get('name'), structured=action)
        except Exception:
            pass
        return click(end, '当前已处理的动作没有正收益，结束出牌；不是全局最优证明',
                     'END_PHASE', 'END_PHASE', 1)

    # ---- canonical world action -> UI step ------------------------------
    def _world_target_role(self, frame, targets):
        """Map world player ids to a screen seat role without guessing."""
        if not isinstance(targets, (list, tuple)) or not targets:
            return None
        seat_map = (frame.get('world_session') or {}).get('seat_map') or {}
        inverse = {}
        for screen_id, pid in seat_map.items():
            role = ROLE_BY_SCREEN_ID.get(screen_id)
            if role and pid:
                inverse[pid] = role
        if len(targets) == 1:
            role = inverse.get(targets[0])
            if role:
                return role
            enemies = [role for role, row in (frame.get('board') or {}).items()
                       if isinstance(row, dict) and row.get('relationship') == 'ENEMY'
                       and role in TARGET_ROLES]
            if len(enemies) == 1:
                return enemies[0]
        return None

    def plan_world_action(self, frame, world_model):
        """Canonical GameWorld action -> next single CLICK plan, else ``None``.

        ``world_model`` is the LiveRuleWorld decision dict
        ``{'status':'WORLD_ACTION','canonical_action':{...},'action_label':'杀',
        'candidate_count':N,'source':'GAME_WORLD_LEGAL_ACTIONS','actor':'P1'}``
        (a bare canonical action dict is accepted too).

        Returns a dict with the same fields as :meth:`plan` (``kind``/``point``/
        ``step``/``expect``/``action_id`` ...) plus ``point_source``; the point
        always comes from the current frame: confirmed hand card bbox, confirmed
        seat anchor (+optional target-line evidence), recognized control centre.
        Returns ``None`` when the action is not mappable uniquely (unknown
        action type, card name not among confirmed hand, target relationship not
        confirmed, missing button): the caller keeps its explicit WAIT and no
        click is invented. ``last_world_mapping_reason`` keeps the reason.
        """
        plan = self._world_action_plan(frame, world_model)
        if not isinstance(plan, dict) or plan.get('kind') != 'CLICK':
            self.last_world_mapping_reason = (
                plan.get('reason_zh') if isinstance(plan, dict) else '未生成界面映射')
            return None
        self.last_world_mapping_reason = None
        return plan

    def _world_action_plan(self, frame, world_result):
        """Internal mapper: CLICK plan or WAIT with the blocking reason."""
        frame = frame if isinstance(frame, dict) else {}
        result = world_result if isinstance(world_result, dict) else {}
        action = result.get('canonical_action') if isinstance(result.get('canonical_action'), dict) else result
        action_type = str(action.get('type') or result.get('action_type') or '').upper()
        params = action.get('parameters') if isinstance(action.get('parameters'), dict) else {}
        hand = [c for c in frame.get('hand') or () if isinstance(c, dict)]
        board = frame.get('board') or {}
        controls = {c.get('id'): c for c in frame.get('controls') or () if isinstance(c, dict)}
        labels = {c.get('label_zh'): c for c in frame.get('controls') or ()
                  if isinstance(c, dict) and c.get('label_zh')}
        confirm = labels.get('出牌') or labels.get('确定')
        if confirm and confirm.get('enabled') is False:
            confirm = None
        cancel = labels.get('取消') or labels.get('不发动')
        world_view = (frame.get('state_sync') or {}).get('observable_state') or {}
        visible_timing = bool(world_view.get('current_phase') or world_view.get('current_turn_player'))

        def click(control, reason, action_kind='USE_CARD', step='SELECT_CARD',
                  total_steps=2, *, role=None, calibrated=False, expect=None,
                  structured=None, **data):
            plan = self._click_plan(frame, control, reason, action_kind, step,
                                    total_steps, role=role, calibrated=calibrated,
                                    expect=expect, **data)
            if plan.get('kind') == 'CLICK':
                if structured is None:
                    structured = self._derive_structured(
                        frame, action_kind, step, control, data, role)
                if structured:
                    plan['structured_action'] = structured
            return plan

        if action_type in ('END_PHASE', 'END_TURN'):
            end = labels.get('结束') or labels.get('结束出牌') or labels.get('弃牌')
            if end is None:
                return _wait('世界动作：结束出牌，但画面未识别到结束按钮', ['control:end'])
            return click(end, '世界动作：结束出牌阶段', 'END_PHASE', 'END_PHASE', 1)
        if action_type in ('PASS', 'SKIP', 'CANCEL', 'DECLINE'):
            if cancel is None:
                return _wait('世界动作：放弃，但画面未识别到取消/不发动按钮', ['control:cancel'])
            return click(cancel, '世界动作：放弃本次操作', 'PASS', 'PASS', 1)
        if action_type in ('KEEP_HAND', 'KEEP'):
            keep = controls.get('keep_hand')
            if keep is None:
                return _wait('世界动作：保留手牌，但画面未识别到保留手牌按钮', ['control:keep_hand'])
            return click(keep, '世界动作：保留初始手牌', 'KEEP_HAND', 'KEEP_HAND', 1)
        if action_type not in ('USE_CARD', 'USE_SKILL', 'DISCARD', 'RESPOND'):
            return _wait(f'世界动作 {action_type or "UNKNOWN"} 尚未定义界面映射', [f'action:{action_type or "UNKNOWN"}'])
        if self.pending:
            pending_plan = self._pending_plan(
                frame, click, hand=hand, board=board, confirm=confirm,
                cancel=cancel, visible_timing=visible_timing, world_view=world_view)
            if pending_plan is not None:
                return pending_plan
        name = str(result.get('action_label') or params.get('printed_name')
                   or params.get('name') or params.get('card_name') or action.get('card_name') or '')
        target_role = action.get('target_role') or result.get('target_role') \
            or self._world_target_role(frame, params.get('targets'))
        if not name and action_type != 'DISCARD':
            return _wait('世界动作未提供可匹配的牌名，等待界面动作映射', ['action:card_name'])
        targets = list(params.get('targets') or ())
        if targets and not target_role:
            # An explicit target list that cannot be mapped to a confirmed seat
            # must not degrade into a target-less click (that would guess).
            try:
                target_rule = rule_for(name).get('target') or {}
            except Exception:
                target_rule = {}
            auto_target = (target_rule.get('count') == 'AUTO'
                           or target_rule.get('population') in ('OTHER_LIVING', 'ALL')
                           or target_rule.get('self_only') is True)
            if not auto_target:
                return _wait(f'世界动作目标 {targets} 无法映射到已确认座位，禁止猜测',
                             ['target_map'])
        cards = [c for c in hand if c.get('status') == 'RECOGNIZED'
                 and c.get('name') and (not name or c.get('name') == name)]
        if not cards:
            return _wait(f'世界动作的牌“{name}”不在已确认手牌中，禁止猜测', ['hand:' + name])
        if action_type == 'DISCARD':
            selected = [c for c in hand if c.get('selected')]
            required = frame.get('discard_count')
            if isinstance(required, int) and required > 0 and len(selected) >= required and confirm:
                return click(confirm, '世界动作：已选够弃牌，确认弃牌', 'DISCARD', 'CONFIRM',
                             max(1, required) + 1)
            chosen = min(cards, key=lambda c: _clean_point(c.get('center')) or [FRAME_WIDTH, 0])
            return click(chosen, f'世界动作：选择已确认手牌 {chosen.get("name")} 弃置',
                         'DISCARD', 'SELECT_CARD', 1, card=chosen.get('name'))
        target = None
        if target_role:
            row = board.get(target_role) or {}
            if row.get('relationship') != 'ENEMY':
                return _wait(f'目标 {target_role} 关系未确认为敌方，禁止点击', ['target:' + target_role])
            if _clean_point(row.get('target')) is None:
                return _wait(f'目标 {target_role} 没有已确认的座位锚点，禁止点击', ['target:' + target_role])
            target = target_role
        card = cards[0]
        action_kind = 'RESPOND' if action_type == 'RESPOND' else 'USE_CARD'
        if card.get('selected'):
            total = 3 if target else 2
            pending = {'card_signature': signature(card), 'name': card['name'], 'target': target,
                       'before_count': sum(signature(c) == signature(card) for c in hand),
                       'before_size': len(hand), 'card_x': card['center'][0],
                       'started': time.monotonic(),
                       'step': 'CONFIRM' if target else 'WAIT_ACCEPTANCE',
                       'rule_ref': rule_for(card['name'])['id'], 'slot': None,
                       'action_kind': action_kind, 'total_steps': total}
            self._after_click(pending)
            if target:
                return click(None, f'世界动作：{card["name"]} 已选中，点击目标 {target}',
                             action_kind, 'SELECT_TARGET', total, role=target)
            if confirm:
                return click(confirm, f'世界动作：目标 无 已选，点击确定打出 {card["name"]}',
                             action_kind, 'CONFIRM', total, card=card['name'])
            return _wait('世界动作：手牌已选，但画面未识别到确定按钮', ['control:confirm'])
        reason = f'世界动作：{card["name"]}'
        if target:
            reason += f' → {target}'
        return self.select(card, target, hand, click, reason, action_kind=action_kind)

    def select(self, card, target, hand, click, reason, slot=None, action_kind='USE_CARD', score=None):
        if _clean_point(card.get('center')) is None:
            return _wait(f"手牌 {card.get('name') or '未识别'} 缺少已确认中心点，暂停点击",
                         ['card_center'])
        if target is not None and target not in TARGET_ROLES:
            return _wait(f'目标座位 {target} 不可点击，暂停点击', ['target:' + str(target)])
        total_steps = 3 if target else 2
        pending = {'card_signature': signature(card), 'name': card['name'], 'target': target,
                   'before_count': sum(signature(c) == signature(card) for c in hand),
                   'before_size': len(hand), 'card_x': card['center'][0], 'started': time.monotonic(),
                   'step': 'SELECT_TARGET' if target else 'CONFIRM',
                   'rule_ref': rule_for(card['name'])['id'],
                   'slot': slot, 'action_kind': action_kind, 'total_steps': total_steps}
        self._after_click(pending)
        return click(card, reason, action_kind, 'SELECT_CARD', total_steps,
                     card=card['name'], target=target, rule_ref=pending['rule_ref'], score=score)

    @staticmethod
    def _selected_material(pending, hand):
        return any(card.get('selected') and abs(card['center'][0] - pending['card_x']) <= 4
                   and card.get('name') in (None, pending['name']) for card in hand
                   if _clean_point(card.get('center')) is not None)

# ---- AI suggestion bridge (task-35 -> fixed click program) --------------
SUGGESTION_KIND_ALIASES = {'PLAY_CARD': 'USE_CARD', 'PLAY': 'USE_CARD',
                           'DISCARD_CARDS': 'DISCARD', 'PROMPT': 'PROMPT_RESPONSE',
                           'SKILL': 'PROMPT_RESPONSE', 'NO_CLICK': 'PASSIVE'}
_SUGGESTION_PLAN_META = {
    'USE_CARD': ('USE_CARD', 'SELECT_CARD'),
    'RESPOND': ('RESPOND', 'SELECT_CARD'),
    'DISCARD': ('DISCARD', 'SELECT_CARD'),
    'PROMPT_RESPONSE': ('SKILL', 'CONFIRM'),
    'USE_SKILL': ('SKILL', 'CONFIRM'),
}


def _suggestion_card_spec(raw):
    if isinstance(raw, str):
        raw = {'name': raw}
    if not isinstance(raw, dict) or not raw.get('name'):
        return None
    spec = {'name': raw.get('name')}
    if raw.get('suit') is not None:
        spec['suit'] = raw['suit']
    if raw.get('rank') is not None:
        spec['rank'] = raw['rank']
    return spec


def build_suggestion_plan(frame, action, *, action_id=None):
    """AI 建议动作 -> 带 structured_action 的点击计划（仅证据完整时）。

    只做格式校验与首步坐标展示；实际执行由 fixed click program 完成。
    返回 None 表示证据不完整/格式非法，调用方应回退 ui_policy 且不点击。
    """
    if not isinstance(frame, dict) or not isinstance(action, dict):
        return None
    kind = str(action.get('kind') or action.get('type') or '').upper()
    kind = SUGGESTION_KIND_ALIASES.get(kind, kind)
    hand = [card for card in (frame.get('hand') or ()) if isinstance(card, dict)]
    normalized = None
    if kind in ('PASSIVE', 'NO_CLICK'):
        skill = action.get('skill') or action.get('name')
        if isinstance(skill, dict):
            skill = skill.get('name')
        normalized = {'kind': 'PASSIVE'}
        if isinstance(skill, str) and skill:
            normalized['skill'] = skill
        return {'kind': 'WAIT', 'source': 'AI_SUGGESTION',
                'reason_zh': action.get('reason_zh') or 'AI 建议：被动/锁定技不点击',
                'structured_action': normalized}
    if kind in ('USE_CARD', 'RESPOND'):
        face = _suggestion_card_spec(action.get('card'))
        if face is None:
            return None
        if not any(card.get('status') == 'RECOGNIZED' and _face_matches(card, face)
                   for card in hand):
            return None
        normalized = {'kind': kind, 'card': face}
        if kind == 'USE_CARD':
            targets = action.get('targets') or action.get('target_seats') or []
            if not isinstance(targets, (list, tuple)):
                return None
            seats = []
            for seat in targets:
                if type(seat) is not int or not 1 <= seat <= 4:
                    return None
                seats.append(seat)
            normalized['targets'] = seats
        else:
            as_card = action.get('as_card') or action.get('as')
            skill = action.get('skill')
            if isinstance(skill, dict):
                skill = skill.get('name')
            if as_card is not None:
                if not isinstance(as_card, str) or not as_card:
                    return None
                normalized['as_card'] = as_card
            if isinstance(skill, str) and skill:
                normalized['skill'] = skill
    elif kind == 'DISCARD':
        if frame.get('stage') != 'DISCARD_SELECTION':
            return None
        raw_cards = action.get('cards') or action.get('discard_cards') or []
        if not isinstance(raw_cards, (list, tuple)):
            return None
        cards = []
        for raw in raw_cards:
            spec = _suggestion_card_spec(raw)
            if spec is None:
                return None
            cards.append(spec)
        count = action.get('count')
        try:
            count = int(count) if count is not None else None
        except (TypeError, ValueError):
            return None
        if not cards and count is None:
            return None
        normalized = {'kind': 'DISCARD', 'cards': cards, 'count': count}
    elif kind in ('SKILL', 'ACTIVE_SKILL') or (
            kind in ('PROMPT_RESPONSE', 'USE_SKILL') and str(
                action.get('skill') or '').strip()):
        # 引擎的主动技建议：如果当前是“是否发动/使用某技能”的窗口，
        # 直接按“确定/使用”按钮推进（技能 id 与界面文字不一定一致）。
        skill_raw = action.get('skill')
        skill_name = (skill_raw.get('name') if isinstance(skill_raw, dict)
                      else (skill_raw if isinstance(skill_raw, str) else None))
        if _pick_button(frame, CONFIRM_LABELS) is not None:
            normalized = {'kind': 'PROMPT_RESPONSE', 'decision': 'CONFIRM'}
            if skill_name:
                normalized['skill'] = str(skill_name)
        else:
            # 没有“是否发动”窗口时：若界面只显示一个技能按钮，就是 AI 建议的技能。
            buttons = [row for row in (frame.get('skill_buttons') or ())
                       if isinstance(row, dict)
                       and (row.get('name') or row.get('skill'))
                       and row.get('enabled') is not False]
            if len(buttons) != 1:
                return None
            only = buttons[0]
            normalized = {'kind': 'USE_SKILL',
                          'skill': str(only.get('name') or only.get('skill'))}
    elif kind in ('PROMPT_RESPONSE', 'USE_SKILL'):
        decision = str(action.get('decision') or 'CONFIRM').upper()
        if kind == 'PROMPT_RESPONSE' and decision not in ('CONFIRM', 'CANCEL'):
            return None
        labels = CONFIRM_LABELS if decision == 'CONFIRM' else CANCEL_LABELS
        if _pick_button(frame, labels) is None:
            return None
        skill = action.get('skill')
        if isinstance(skill, dict):
            skill = skill.get('name')
        normalized = {'kind': 'PROMPT_RESPONSE', 'decision': decision}
        if isinstance(skill, str) and skill:
            normalized['skill'] = skill
    else:
        return None
    try:
        if normalized['kind'] == 'DISCARD':
            point = source = None
            step = 'SELECT_CARD'
            spec = normalized['cards'][0] if normalized['cards'] else None
            if spec is not None:
                _card, point, source = find_hand_card(frame, spec)
                point = list(point)
        else:
            # 生成计划时“确定”按钮可能还没出现（选牌后才出现），
            # 不能因此丢弃 AI 建议；执行器会在选牌后轮询确定按钮。
            steps = plan_action_click(frame, normalized, allow_missing_confirm=True)
            if not steps:
                return None
            first = steps[0]
            point = list(first.point)
            source = dict(first.source)
            step = first.step
    except ActionClickRefused:
        return None
    action_kind, default_step = _SUGGESTION_PLAN_META[kind]
    step = step or default_step
    identity = action_id or f"AI:{kind}:{frame.get('number')}"
    plan = {'kind': 'CLICK', 'source': 'AI_SUGGESTION',
            'legality_authority': 'AI_SUGGESTION',
            'source_sha256': frame.get('source_sha256'),
            'reason_zh': action.get('reason_zh') or f'AI 建议：{kind}',
            'action_kind': action_kind, 'step': step,
            'expect': STEP_EXPECT.get(step, 'UNKNOWN'),
            'action_id': identity, 'object_id': f'ai:{kind}',
            'structured_action': normalized}
    if point:
        plan['point'] = point
    if source:
        source = dict(source)
        source['frame_sha256'] = frame.get('source_sha256')
        plan['point_source'] = source
    return plan
