"""算法层输入生成（P4）：会话录屏 -> 算法输入.jsonl，逐帧一条。

设计约束：

1. 只读来源：`observations.jsonl`（含 board / situation / turn_context / card_flow
   等既有派生字段）与 `逐条日志.txt` / `逐条日志_合并版.txt` / `session.json`；
   不读帧图、不做 OCR。
2. 未知字段一律 ``null`` 并在 ``unknown`` 中给出原因，禁止默认填充；跨帧沿用
   的来源记为 ``CARRIED``，由体力推存活记为 ``HP_INFERRED``。
3. 每条记录字段固定（见 ``文档资料/算法输入契约.md`` 与 ``SCHEMA_VERSION``）。
4. 坐次映射：board 的角色是相对位置（TOP/LEFT/RIGHT/SELF），用 own_seat 映射到
   1..4 号位：TOP=+2、LEFT=-1、RIGHT=+1、SELF=0（模 4）。
5. 目标：优先使用 situation 行内已回填/更正的目标，其次日志“对 N号位”
   （含“更正：”行）；无证据时 ``targets=[]`` 并写 unknown 原因。

本模块不修改 worker / situation / recognition，只在离线侧读取它们的产物。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA_VERSION = 'sgs-algorithm-feed/1.0'
DEFAULT_FEED_NAME = '算法输入.jsonl'

# 与 `脚本/audit_algorithm_feed.py` 的“对局帧”粗口径一致：这些阶段不是对局内输入。
EXCLUDED_STAGES = frozenset({'MATCH_RESULT', 'SELECT_GENERAL', 'HUMAN_ROOM', 'MULLIGAN'})
# 本闸门默认分母：对局有效帧 = 首个日志事件前 1s 到末个日志事件后 3s 之间的非排除阶段帧。
MATCH_WINDOW_PAD_BEFORE_SEC = 1.0
MATCH_WINDOW_PAD_AFTER_SEC = 3.0
# 体力/手牌数跨帧沿用上限（秒）：超过则该值视为过期，回到 null。
CARRY_LIMIT_SEC = 60.0

ROLE_OFFSET = {'TOP': 2, 'LEFT': -1, 'RIGHT': 1, 'SELF': 0}
ROLE_NAMES = tuple(ROLE_OFFSET)
PHASE_EN = {'准备': 'PREPARE', '判定': 'JUDGE', '摸牌': 'DRAW',
            '出牌': 'PLAY', '弃牌': 'DISCARD', '结束': 'FINISH'}
STAGE_WINDOW = {
    'PLAY': 'PLAY', 'SELECT_TARGET': 'SELECT_TARGET', 'CARD_PICK': 'CARD_PICK',
    'PROMPT_PANEL': 'PROMPT_PANEL', 'SKILL_PROMPT': 'SKILL_PROMPT',
    'DISCARD_SELECTION': 'DISCARD_SELECTION', 'MULLIGAN': 'MULLIGAN',
    'SELECT_GENERAL': 'SELECT_GENERAL', 'MATCH_RESULT': 'MATCH_RESULT',
    'DEAD_SPECTATING': 'DEAD_SPECTATING', 'UNKNOWN': 'UNKNOWN',
}
SUIT_ZH = {'spade': '♠', 'heart': '♥', 'club': '♣', 'diamond': '♦'}
SUIT_EN = {value: key for key, value in SUIT_ZH.items()}
RANK_TEXT = {1: 'A', 11: 'J', 12: 'Q', 13: 'K'}

# 需要目标的牌名（AOE / 自标 / 装备 / 对全体的牌另算）。目标完整率的分母。
TARGET_CARDS = frozenset({
    '杀', '火杀', '雷杀', '决斗', '过河拆桥', '顺手牵羊', '借刀杀人', '火攻',
    '乐不思蜀', '兵粮寸断',
})
# 明确不需要单体目标的牌：不计入目标分母。
NON_TARGET_CARDS = frozenset({
    '无中生有', '桃', '酒', '铁索连环', '闪电', '五谷丰登', '桃园结义',
    '南蛮入侵', '万箭齐发', '无懈可击',
})

SOURCE_OBSERVATION = 'OBSERVATION'
SOURCE_SITUATION = 'SITUATION'
SOURCE_LOG = 'LOG'
SOURCE_CARRIED = 'CARRIED'
SOURCE_HP_INFERRED = 'HP_INFERRED'
SOURCE_DEATH_EVENT = 'DEATH_EVENT'

LOG_LINE_RE = re.compile(
    r'^(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})\s*'
    r'\[第(?P<round>\d+)轮·(?P<phase>准备|判定|摸牌|出牌|弃牌|结束)阶段\]\s*'
    r'(?P<text>.*)$')
SEAT_RE = re.compile(r'([1-4])号位')
SEAT_GENERAL_RE = re.compile(r'([1-4])号位·([^\s，。；【]+)')
TARGET_RE = re.compile(r'对\s*([1-4])号位')
AOE_RE = re.compile(r'对所有其他角色')
CARD_RE = re.compile(r'【([^【】]+)】')
CARD_PARTS_RE = re.compile(r'^(?P<name>.+?)(?P<suit>[♠♥♣♦])?(?P<rank>\d{1,2}|A|J|Q|K)?$')
OWN_SEAT_RE = re.compile(rb'"own_seat"\s*:\s*([1-4])')
OBSERVED_RE = re.compile(rb'"observed_at"\s*:\s*"([^"]+)"')


def seat_for_role(own_seat, role):
    """相对位置 + 自己座次 -> 1..4 号位；own_seat 未知时返回 None。"""
    if own_seat is None or role not in ROLE_OFFSET:
        return None
    return ((int(own_seat) - 1 + ROLE_OFFSET[role]) % 4) + 1


def role_for_seat(own_seat, seat):
    if own_seat is None or seat is None:
        return None
    delta = (int(seat) - int(own_seat)) % 4
    for role, offset in ROLE_OFFSET.items():
        if offset % 4 == delta:
            return role
    return None


def parse_card(token):
    """“雷杀♣5” / “杀” -> {name, suit, rank}；无法解析返回 None。"""
    if not isinstance(token, str) or not token:
        return None
    match = CARD_PARTS_RE.match(token.strip())
    if not match:
        return None
    rank_text = match.group('rank')
    rank = None
    if rank_text:
        if rank_text.isdigit():
            rank = int(rank_text)
        elif rank_text in ('A', 'J', 'Q', 'K'):
            rank = {'A': 1, 'J': 11, 'Q': 12, 'K': 13}[rank_text]
    return {'name': match.group('name'),
            'suit': SUIT_EN.get(match.group('suit')) if match.group('suit') else None,
            'rank': rank}


def format_card(card):
    if not card:
        return None
    suit = SUIT_ZH.get(card.get('suit') or '', '')
    rank = card.get('rank')
    rank_text = RANK_TEXT.get(rank, str(rank)) if rank is not None else ''
    return f"{card.get('name') or ''}{suit}{rank_text}"


class LogEvent:
    __slots__ = ('sec', 'round', 'phase', 'text', 'raw', 'seat', 'general',
                 'general_inferred', 'kind', 'card', 'target', 'aoe',
                 'target_pending', 'correction', 'resolved_target')

    def __init__(self, **kwargs):
        for name in self.__slots__:
            setattr(self, name, kwargs.get(name))

    def __repr__(self):
        return (f'LogEvent({self.sec}, {self.kind}, seat={self.seat}, '
                f'card={format_card(self.card)}, target={self.resolved_target})')


def _event_kind(text):
    if '游戏开始' in text:
        return 'MATCH_START'
    if '回合开始' in text:
        return 'TURN_START'
    if any(token in text for token in ('· 准备阶段', '· 判定阶段', '· 摸牌阶段',
                                       '· 出牌阶段', '· 弃牌阶段', '· 结束阶段')):
        return 'PHASE'
    if '阵亡' in text:
        return 'DEATH'
    if '受到' in text and '伤害' in text:
        return 'DAMAGE'
    if '使用【' in text:
        return 'USE_CARD'
    if '打出【' in text:
        return 'PLAY_CARD'
    if '装备【' in text:
        return 'EQUIP'
    if '重铸【' in text:
        return 'RECAST'
    if '判定区出现【' in text or '判定区（推断）有【' in text:
        return 'JUDGE_ZONE_ADD'
    if '【判定】' in text:
        return 'JUDGMENT'
    if '摸了' in text:
        return 'DRAW'
    if '弃置【' in text:
        return 'DISCARD'
    if '获得' in text:
        return 'GAIN'
    if '亮出【' in text:
        return 'REVEAL'
    if '忽略疑似重复' in text:
        return 'DUPLICATE'
    if '失去' in text and '手牌' in text:
        return 'HAND_LOSS'
    return 'OTHER'


def event_from_text(text, sec, round_no, phase):
    """把一行“逐条日志”解析成 LogEvent；解析失败也保留原文与时间。"""
    raw = text
    correction = False
    if text.startswith('更正：'):
        correction = True
        text = text[len('更正：'):]
    seat = None
    match = SEAT_RE.search(text)
    if match:
        seat = int(match.group(1))
    general = None
    inferred = False
    match = SEAT_GENERAL_RE.search(text)
    if match:
        seat = int(match.group(1))
        general = match.group(2)
        if general.endswith('（推断）'):
            general = general[:-len('（推断）')]
            inferred = True
    target = None
    match = TARGET_RE.search(text)
    if match:
        target = int(match.group(1))
    card = None
    match = CARD_RE.search(text)
    if match:
        card = parse_card(match.group(1))
    return LogEvent(sec=sec, round=round_no, phase=phase, text=text, raw=raw,
                    seat=seat, general=general or None, general_inferred=inferred,
                    kind=_event_kind(text), card=card, target=target,
                    aoe=bool(AOE_RE.search(text)),
                    target_pending='目标待确认' in text,
                    correction=correction, resolved_target=target)


def parse_log_lines(lines, day):
    """逐条日志行 -> 按时间排序的 LogEvent 列表；day 为本地日期 00:00。"""
    events = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        match = LOG_LINE_RE.match(line)
        if not match:
            continue
        moment = day + timedelta(hours=int(match.group('h')),
                                 minutes=int(match.group('m')),
                                 seconds=int(match.group('s')))
        events.append(event_from_text(match.group('text'),
                                      (moment - day).total_seconds(),
                                      int(match.group('round')),
                                      PHASE_EN[match.group('phase')]))
    events.sort(key=lambda item: item.sec)
    return events


def merge_corrections(events):
    """“更正：”行回填到原事件：同牌面、±60s 内、原事件无目标时。

    只写 ``resolved_target``，不改事件顺序，也不新增事件。
    """
    actions = [item for item in events
               if item.kind in ('USE_CARD', 'PLAY_CARD') and item.card]
    for action in actions:
        if action.resolved_target is not None:
            continue
        for other in events:
            if other is action or other.target is None or not other.card:
                continue
            if abs(other.sec - action.sec) > 60:
                continue
            if other.card.get('name') != action.card.get('name'):
                continue
            if other.card.get('suit') and action.card.get('suit') \
                    and other.card.get('suit') != action.card.get('suit'):
                continue
            if other.card.get('rank') is not None and action.card.get('rank') is not None \
                    and other.card.get('rank') != action.card.get('rank'):
                continue
            action.resolved_target = other.target
            break
    return events


def _read_lines(path):
    path = Path(path)
    if not path.exists():
        return []
    return [line for line in path.read_text(encoding='utf-8-sig', errors='replace').splitlines()
            if line.strip()]


def detect_session_clock(session_dir):
    """快速探测 (本地日零点, own_seat, 首个 observed_at, 末个 observed_at)。

    只做原始字节扫描，不逐行 json 解析（会话文件可达数百 MB）。
    """
    session_dir = Path(session_dir)
    session = {}
    session_path = session_dir / 'session.json'
    if session_path.exists():
        try:
            session = json.loads(session_path.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            session = {}
    observed = session_dir / 'observations.jsonl'
    if not observed.exists():
        raise ValueError(f'{session_dir}: 缺少 observations.jsonl')
    own_seat = None
    first = last = None
    carry = b''
    with observed.open('rb') as stream:
        first_line = stream.readline()
        match = OBSERVED_RE.search(first_line)
        if match:
            first = match.group(1).decode('utf-8')
        while own_seat is None:
            chunk = stream.read(4 * 1024 * 1024)
            if not chunk:
                break
            data = carry + chunk
            match = OWN_SEAT_RE.search(data)
            if match:
                own_seat = int(match.group(1))
            carry = data[-64:]
        # 末尾 observed_at
        stream.seek(0, 2)
        size = stream.tell()
        stream.seek(max(0, size - 4 * 1024 * 1024))
        tail = stream.read()
        matches = OBSERVED_RE.findall(tail)
        if matches:
            last = matches[-1].decode('utf-8')
    started = session.get('started_at')
    if started:
        day = datetime.fromisoformat(started)
    elif first:
        day = datetime.fromisoformat(first).astimezone(timezone(timedelta(hours=8)))
    else:
        raise ValueError(f'{session_dir}: 没有可用时间基准')
    if day.tzinfo is None:
        day = day.replace(tzinfo=timezone(timedelta(hours=8)))
    day = day.astimezone(timezone(timedelta(hours=8))).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return day, own_seat, first, last


def _norm_general(name):
    if not name:
        return None
    name = str(name).strip()
    if name.endswith('（推断）'):
        name = name[:-len('（推断）')]
    return name or None


def _slots_to_list(slots):
    result = []
    if not isinstance(slots, dict):
        return result
    for slot, card in slots.items():
        if not isinstance(card, dict):
            continue
        result.append({'name': card.get('name'), 'slot': slot})
    return result


def _board_equipment(entries):
    result = []
    for entry in entries or []:
        if isinstance(entry, dict):
            result.append({'name': entry.get('name'), 'slot': entry.get('slot')})
        elif isinstance(entry, str):
            result.append({'name': entry, 'slot': None})
    return result


class FrameContext:
    """一帧内可见的派生结构（situation / turn_context / board 等）。"""

    __slots__ = ('raw', 'stage', 'situation', 'rows', 'equipment', 'judgment',
                 'turn', 'card_flow', 'flow_hand', 'subrequest')

    def __init__(self, raw):
        self.raw = raw
        self.stage = raw.get('stage') or 'UNKNOWN'
        situation = raw.get('situation')
        self.situation = situation if isinstance(situation, dict) else {}
        self.rows = self.situation.get('rows') or []
        self.equipment = {}
        equipment = self.situation.get('equipment')
        if isinstance(equipment, dict):
            self.equipment.update(equipment)
        extra = raw.get('situation_equipment')
        if isinstance(extra, dict):
            for role, slots in extra.items():
                if slots and role not in self.equipment:
                    self.equipment[role] = slots
        panel = raw.get('judgment_panel')
        self.judgment = panel if isinstance(panel, dict) else {}
        turn = raw.get('turn_context')
        self.turn = turn if isinstance(turn, dict) else {}
        flow = raw.get('card_flow')
        self.card_flow = flow if isinstance(flow, dict) else {}
        hands = raw.get('flow_hand')
        self.flow_hand = hands if isinstance(hands, list) else []
        subrequest = raw.get('subrequest')
        self.subrequest = subrequest if isinstance(subrequest, dict) else {}


class SessionFeedBuilder:
    def __init__(self, session_dir, events=None, own_seat=None, day=None):
        self.session_dir = Path(session_dir)
        self.tz = timezone(timedelta(hours=8))
        detected_day, detected_seat, first, last = detect_session_clock(self.session_dir)
        self.day = day or detected_day
        self.own_seat = own_seat if own_seat is not None else detected_seat
        self.first_observed = first
        self.last_observed = last
        self.log_events = merge_corrections(list(events)) if events is not None else []
        self._log_secs = [item.sec for item in self.log_events]
        # 技能事件流（识别确认的技能内容）：逐帧直接输出给算法层
        self._skill_live = self._load_skill_live()
        self._skill_cursor = 0
        # 牌面(如“杀♥10”) -> 目标座位：日志更正行 + situation 回填行共同提供。
        # 这是“合并版/更正后”的离线解析，契约中标记为 MERGED/CORRECTED。
        self._face_targets = {}
        for event in self.log_events:
            if event.kind not in ('USE_CARD', 'PLAY_CARD') or not event.card:
                continue
            if event.resolved_target is None:
                continue
            face = format_card(event.card)
            if face:
                self._face_targets.setdefault(face, int(event.resolved_target))
        self._generals = {}
        self._general_sources = {}
        self._hp = {}
        self._hp_at = {}
        self._max_hp = {}
        self._max_hp_at = {}
        self._hand_count = {}
        self._hand_count_at = {}
        self._equipment = {}
        self._equipment_source = {}
        self._judge = {}
        self._judge_source = {}
        self._alive = {}
        self._alive_source = {}
        self._dead = set()
        self._match_started = False
        self._event_cursor = 0

    # ------------------------------------------------------------------ log
    def events_at(self, sec):
        end = 0
        while end < len(self._log_secs) and self._log_secs[end] <= sec + 1e-6:
            end += 1
        return self.log_events[:end]

    def apply_events_upto(self, sec):
        while self._event_cursor < len(self._log_secs) \
                and self._log_secs[self._event_cursor] <= sec + 1e-6:
            self._apply_log_event(self.log_events[self._event_cursor])
            self._event_cursor += 1

    def _reset_match_state(self):
        for name in ('_generals', '_general_sources', '_hp', '_hp_at', '_max_hp',
                     '_max_hp_at', '_hand_count', '_hand_count_at', '_equipment',
                     '_equipment_source', '_judge', '_judge_source', '_alive',
                     '_alive_source'):
            getattr(self, name).clear()
        self._dead.clear()

    def _apply_log_event(self, event):
        if event.kind == 'MATCH_START':
            if self._match_started:
                self._reset_match_state()
            self._match_started = True
            return
        if event.seat is not None and event.general:
            self._generals[event.seat] = event.general
            self._general_sources[event.seat] = (
                'LOG_TEXT_INFERRED' if event.general_inferred else 'LOG_TEXT')
        if event.kind == 'DEATH' and event.seat is not None:
            self._dead.add(event.seat)
            self._alive[event.seat] = False
            self._alive_source[event.seat] = SOURCE_DEATH_EVENT
        if event.kind == 'EQUIP' and event.seat is not None and event.card:
            entries = list(self._equipment.get(event.seat) or [])
            entries.append({'name': event.card.get('name'), 'slot': None})
            self._equipment[event.seat] = entries
            self._equipment_source[event.seat] = SOURCE_LOG
        if event.kind == 'JUDGE_ZONE_ADD' and event.seat is not None and event.card:
            entries = list(self._judge.get(event.seat) or [])
            entries.append({'name': event.card.get('name')})
            self._judge[event.seat] = entries
            self._judge_source[event.seat] = SOURCE_LOG

    # -------------------------------------------------------------- helpers
    def _situation_events(self, ctx):
        result = []
        for row in ctx.rows[-12:]:
            if not isinstance(row, dict):
                continue
            text = row.get('text') or ''
            target_role = row.get('target')
            target = seat_for_role(self.own_seat, target_role) \
                if isinstance(target_role, str) else None
            if target is None and isinstance(target_role, int):
                target = target_role
            seat_role = row.get('seat')
            seat = seat_for_role(self.own_seat, seat_role) \
                if isinstance(seat_role, str) else None
            if seat is None:
                # 没有角色字段时才退回文本；文本里可能同时出现行动者与目标，
                # 取第一个“N号位”（行动者），不能把目标位当成 seat。
                match = SEAT_RE.search(text) or SEAT_GENERAL_RE.search(text)
                if match:
                    seat = int(match.group(1))
            card = parse_card(row.get('face')) if row.get('face') else None
            if card is None and row.get('card'):
                card = {'name': row['card'], 'suit': None, 'rank': None}
            face = row.get('face')
            if face and target is not None and '使用【' in text:
                self._face_targets.setdefault(face, target)
            result.append({
                'kind': row.get('kind') or _event_kind(text),
                'seat': seat,
                'card': card,
                'target': target,
                'target_source': row.get('target_source'),
                'text': text,
                'round': row.get('round'),
                'phase': row.get('phase'),
                'evidence_frame': row.get('target_frame'),
                'source': SOURCE_SITUATION,
            })
        return result

    def _log_event_dicts(self, sec, limit=12):
        wanted = ('USE_CARD', 'PLAY_CARD', 'DAMAGE', 'DEATH', 'EQUIP', 'DRAW',
                  'JUDGE_ZONE_ADD', 'JUDGMENT', 'RECAST', 'REVEAL', 'GAIN', 'DISCARD')
        rows = []
        for item in [event for event in self.events_at(sec) if event.kind in wanted][-limit:]:
            rows.append({
                'kind': item.kind,
                'seat': item.seat,
                'card': item.card,
                'target': item.resolved_target,
                'target_source': ('MERGED_CORRECTION' if item.resolved_target is not None
                                  and item.target is None else None),
                'text': item.raw,
                'round': item.round,
                'phase': item.phase,
                'evidence_frame': None,
                'source': SOURCE_LOG,
            })
        return rows

    def _latest_round_phase_turn(self, ctx, sec):
        round_no = phase = turn_seat = None
        turn = ctx.turn or {}
        if turn.get('round') is not None:
            round_no = turn['round']
        if turn.get('current_phase'):
            phase = turn['current_phase']
        role = turn.get('turn_seat_role')
        if isinstance(role, str):
            turn_seat = seat_for_role(self.own_seat, role)
        if round_no is None or phase is None:
            for row in reversed(ctx.rows):
                if not isinstance(row, dict):
                    continue
                if round_no is None and row.get('round') is not None:
                    round_no = row['round']
                if phase is None and row.get('phase'):
                    phase = row['phase']
                if round_no is not None and phase is not None:
                    break
        if turn_seat is None:
            actor = ctx.situation.get('actor')
            if isinstance(actor, str):
                turn_seat = seat_for_role(self.own_seat, actor)
        if round_no is None or phase is None or turn_seat is None:
            latest_phase = latest_turn = None
            for event in self.events_at(sec)[-400:]:
                if event.phase and (latest_phase is None or event.sec >= latest_phase.sec):
                    latest_phase = event
                if event.kind == 'TURN_START' and event.seat is not None:
                    if latest_turn is None or event.sec >= latest_turn.sec:
                        latest_turn = event
            if round_no is None and latest_phase is not None:
                round_no = latest_phase.round
            if phase is None and latest_phase is not None:
                phase = latest_phase.phase
            if turn_seat is None and latest_turn is not None:
                turn_seat = latest_turn.seat
        return round_no, phase, turn_seat

    def _generals_for_frame(self, ctx, board, role_map):
        by_seat = dict(self._generals)
        sources = dict(self._general_sources)
        for text in [ctx.situation.get('header') or ''] + [
                row.get('text') or '' for row in ctx.rows[-6:] if isinstance(row, dict)]:
            for match in SEAT_GENERAL_RE.finditer(text):
                seat = int(match.group(1))
                name = _norm_general(match.group(2))
                if name:
                    by_seat[seat] = name
                    sources[seat] = 'SITUATION_TEXT'
        for role, seat in role_map.items():
            if seat is None:
                continue
            entry = board.get(role) or {}
            name = _norm_general(entry.get('general_name'))
            if name:
                by_seat[seat] = name
                sources[seat] = entry.get('general_source') or 'OBSERVATION_TEMPLATE'
        for seat, name in by_seat.items():
            if name and seat not in self._generals:
                self._generals[seat] = name
                self._general_sources[seat] = sources.get(seat) or SOURCE_CARRIED
        return by_seat, sources

    def _equipment_for_seat(self, seat, role, ctx, board):
        entry = board.get(role) or {}
        if entry.get('equipment') is not None:
            items = _board_equipment(entry['equipment'])
            self._equipment[seat] = items
            self._equipment_source[seat] = SOURCE_OBSERVATION
            return list(items), SOURCE_OBSERVATION
        role_equipment = ctx.equipment.get(role)
        if role_equipment:
            items = _slots_to_list(role_equipment)
            if items:
                self._equipment[seat] = items
                self._equipment_source[seat] = SOURCE_SITUATION
                return list(items), SOURCE_SITUATION
        if seat in self._equipment:
            return list(self._equipment[seat]), SOURCE_CARRIED
        return None, None

    def _judge_for_seat(self, seat, role, ctx, board):
        entry = board.get(role) or {}
        if entry.get('judge_zone') is not None:
            items = []
            for item in entry['judge_zone']:
                if isinstance(item, dict):
                    items.append({'name': item.get('name')})
                else:
                    items.append({'name': str(item)})
            self._judge[seat] = items
            self._judge_source[seat] = SOURCE_OBSERVATION
            return list(items), SOURCE_OBSERVATION
        if entry.get('judge_unknown') is False:
            self._judge[seat] = []
            self._judge_source[seat] = SOURCE_OBSERVATION
            return [], SOURCE_OBSERVATION
        panel = ctx.judgment or {}
        if panel.get('panel_visible') and panel.get('seat_role') == role \
                and panel.get('result_card'):
            items = list(self._judge.get(seat) or [])
            items.append({'name': panel['result_card'].get('name')})
            self._judge[seat] = items
            self._judge_source[seat] = SOURCE_SITUATION
            return list(items), SOURCE_SITUATION
        if seat in self._judge:
            return list(self._judge[seat]), SOURCE_CARRIED
        return None, None

    def _alive_for_seat(self, seat, board, role, hp):
        entry = board.get(role) or {}
        if entry.get('alive') is not None:
            value = bool(entry['alive'])
            self._alive[seat] = value
            self._alive_source[seat] = SOURCE_OBSERVATION
            if not value:
                self._dead.add(seat)
            return value, SOURCE_OBSERVATION
        if seat in self._dead:
            return False, SOURCE_DEATH_EVENT
        if hp is not None:
            return int(hp) > 0, SOURCE_HP_INFERRED
        if seat in self._alive:
            return self._alive[seat], SOURCE_CARRIED
        return None, None

    def _resolve_targets(self, ctx, sec):
        rows = [row for row in ctx.rows if isinstance(row, dict)]
        action_row = None
        for row in reversed(rows):
            text = row.get('text') or ''
            card = row.get('card') or (parse_card(row.get('face')) or {}).get('name')
            if card not in TARGET_CARDS:
                continue
            # 只把主动使用（“使用【”）计入目标分母；响应里打出的杀/闪不算目标动作。
            if '使用【' not in text or '响应' in text:
                continue
            action_row = row
            break
        if action_row is None:
            for item in reversed(self.events_at(sec)[-12:]):
                if item.kind != 'USE_CARD' or not item.card:
                    continue
                if item.card.get('name') not in TARGET_CARDS:
                    continue
                if item.aoe:
                    return [], False, None
                if item.resolved_target is not None:
                    return [item.resolved_target], True, None
                face = format_card(item.card)
                if face and face in self._face_targets:
                    return [self._face_targets[face]], True, 'MERGED_CORRECTION'
                if sec - item.sec <= 12:
                    return [], True, 'TARGET_PENDING:LOG_NO_TARGET'
                break
            return [], False, None
        face = action_row.get('face')
        target_role = action_row.get('target')
        target = seat_for_role(self.own_seat, target_role) \
            if isinstance(target_role, str) else None
        if target is None and face:
            for row in rows:
                if row.get('face') == face and isinstance(row.get('target'), str):
                    target = seat_for_role(self.own_seat, row['target'])
                    if target is not None:
                        break
        if target is None and face and face in self._face_targets:
            # 合并版/更正行的离线回填（可能晚于当前帧，来源标记 MERGED）。
            return [self._face_targets[face]], True, 'MERGED_CORRECTION'
        if target is None:
            reason = 'TARGET_PENDING:' + str(action_row.get('target_source')
                                             or action_row.get('target_reason')
                                             or 'NO_EVIDENCE')
            return [], True, reason
        return [target], True, None

    def _situation_window(self, ctx):
        window = (ctx.situation or {}).get('window')
        if isinstance(window, dict) and window.get('kind'):
            return str(window['kind'])
        kind = (ctx.subrequest or {}).get('kind')
        if isinstance(kind, str) and kind not in ('', 'NONE'):
            return kind
        return STAGE_WINDOW.get(ctx.stage, ctx.stage)

    def _own_hand(self, ctx):
        raw = ctx.raw
        hand = []
        for card in raw.get('hand') or []:
            if isinstance(card, dict):
                hand.append({'name': card.get('name'), 'suit': card.get('suit'),
                             'rank': card.get('rank'),
                             'selected': bool(card.get('selected'))})
        complete = bool(raw.get('hand_complete'))
        if not hand and ctx.flow_hand:
            for card in ctx.flow_hand:
                if card.get('owner') != 'SELF' or card.get('zone') != 'HAND':
                    continue
                hand.append({'name': card.get('name'), 'suit': card.get('suit'),
                             'rank': card.get('rank'),
                             'selected': bool(card.get('selected'))})
        flow = ctx.card_flow or {}
        if not complete and flow.get('hand_complete'):
            expected = flow.get('hand_expected')
            if hand and (expected is None or len(hand) == expected):
                complete = True
        return hand, complete

    # ---------------------------------------------------------------- build
    def build_record(self, raw):
        ctx = FrameContext(raw)
        local = datetime.fromisoformat(raw['observed_at']).astimezone(self.tz)
        sec = (local - self.day).total_seconds()
        self.apply_events_upto(sec)
        board = raw.get('board') if isinstance(raw.get('board'), dict) else {}
        own_seat = raw.get('own_seat')
        own_seat = int(own_seat) if own_seat is not None else self.own_seat
        role_map = {role: seat_for_role(own_seat, role) for role in ROLE_NAMES}
        round_no, phase, turn_seat = self._latest_round_phase_turn(ctx, sec)
        generals, general_sources = self._generals_for_frame(ctx, board, role_map)
        seats = {}
        unknown = []
        for role in ROLE_NAMES:
            seat = role_map[role]
            if seat is None:
                unknown.append({'field': f'seats.{role}.seat', 'reason': 'OWN_SEAT_UNKNOWN'})
                unknown.append({'field': f'seats.{role}.general',
                                'reason': 'OWN_SEAT_UNKNOWN'})
                continue
            entry = board.get(role) or {}
            hp = entry.get('hp')
            max_hp = entry.get('max_hp')
            hand_count = entry.get('hand_count')
            if hp is not None:
                self._hp[seat] = int(hp)
                self._hp_at[seat] = sec
            elif seat in self._hp and sec - self._hp_at.get(seat, -1e9) <= CARRY_LIMIT_SEC:
                hp = self._hp[seat]
            if max_hp is not None:
                self._max_hp[seat] = int(max_hp)
                self._max_hp_at[seat] = sec
            elif seat in self._max_hp \
                    and sec - self._max_hp_at.get(seat, -1e9) <= CARRY_LIMIT_SEC:
                max_hp = self._max_hp[seat]
            if hand_count is not None:
                self._hand_count[seat] = int(hand_count)
                self._hand_count_at[seat] = sec
            elif seat in self._hand_count \
                    and sec - self._hand_count_at.get(seat, -1e9) <= CARRY_LIMIT_SEC:
                hand_count = self._hand_count[seat]
            general = generals.get(seat)
            general_source = general_sources.get(seat)
            if general is None:
                # 身份块兜底：worker 输出的 identity/identity_roles（头像/选将确认）
                ident_seat = raw.get('identity') or {}
                ident_roles = raw.get('identity_roles') or {}
                own_seat = raw.get('own_seat')
                row = ident_seat.get(str(seat)) or {}
                if row.get('name'):
                    general = row['name']
                    general_source = row.get('source') or 'IDENTITY_BLOCK'
                elif ident_roles and own_seat:
                    idx = (seat - int(own_seat)) % 4
                    role = ('SELF', 'RIGHT', 'TOP', 'LEFT')[idx]
                    row = ident_roles.get(role) or {}
                    if row.get('name'):
                        general = row['name']
                        general_source = row.get('source') or 'IDENTITY_ROLES'
            equipment, equipment_source = self._equipment_for_seat(seat, role, ctx, board)
            judge, judge_source = self._judge_for_seat(seat, role, ctx, board)
            alive, alive_source = self._alive_for_seat(seat, board, role, hp)
            seats[str(seat)] = {
                'general': general,
                'general_source': general_source,
                'hp': hp,
                'max_hp': max_hp,
                'hand_count': hand_count,
                'equipment': equipment,
                'judge': judge,
                'alive': alive,
                'alive_source': alive_source,
            }
            prefix = f'seats.{seat}'
            if general is None:
                unknown.append({'field': f'{prefix}.general',
                                'reason': 'GENERAL_NOT_IDENTIFIED'})
            if hp is None:
                unknown.append({'field': f'{prefix}.hp', 'reason': 'NO_HP_EVIDENCE'})
            if hand_count is None:
                unknown.append({'field': f'{prefix}.hand_count',
                                'reason': 'NO_HAND_COUNT_EVIDENCE'})
            if equipment is None:
                unknown.append({'field': f'{prefix}.equipment',
                                'reason': 'EQUIPMENT_ZONE_NOT_OBSERVED'})
            if judge is None:
                unknown.append({'field': f'{prefix}.judge',
                                'reason': 'JUDGE_ZONE_NOT_OBSERVED'})
            if alive is None:
                unknown.append({'field': f'{prefix}.alive',
                                'reason': 'NO_ALIVE_EVIDENCE'})
        hand, hand_complete = self._own_hand(ctx)
        own_general = generals.get(own_seat) if own_seat is not None else None
        own_hand_count = raw.get('own_hand_count_badge')
        if own_hand_count is None and hand_complete:
            own_hand_count = len(hand)
        own = {
            'seat': own_seat,
            'general': own_general,
            'hand': hand,
            'hand_complete': hand_complete,
            'hand_count': int(own_hand_count) if own_hand_count is not None else None,
        }
        if own_seat is None:
            unknown.append({'field': 'own.seat', 'reason': 'OWN_SEAT_UNKNOWN'})
        if own_general is None:
            unknown.append({'field': 'own.general',
                            'reason': 'OWN_GENERAL_NOT_IDENTIFIED'})
        if not hand_complete:
            unknown.append({'field': 'own.hand_complete',
                            'reason': f'HAND_PANEL_NOT_COMPLETE:stage={ctx.stage}'})
        event_rows = self._situation_events(ctx) or self._log_event_dicts(sec)
        try:
            event_rows = list(event_rows or []) + self._skill_event_rows(int(raw['number']))
        except Exception:
            pass
        targets, target_expected, target_reason = self._resolve_targets(ctx, sec)
        if not targets and target_expected:
            selected = raw.get('selected_targets')
            if isinstance(selected, list) and selected:
                mapped = [seat_for_role(self.own_seat, role) for role in selected
                          if isinstance(role, str)]
                mapped = [seat for seat in mapped if seat is not None]
                if mapped:
                    targets = mapped
                    target_reason = None
        if round_no is None:
            unknown.append({'field': 'round', 'reason': 'NO_ROUND_EVIDENCE'})
        if phase is None:
            unknown.append({'field': 'phase', 'reason': 'NO_PHASE_EVIDENCE'})
        if turn_seat is None:
            unknown.append({'field': 'turn_seat', 'reason': 'NO_TURN_EVIDENCE'})
        if target_expected and not targets:
            unknown.append({'field': 'targets', 'reason': target_reason or 'TARGET_UNRESOLVED'})
        return {
            'schema': SCHEMA_VERSION,
            'frame': f'frame-{int(raw["number"]):06d}',
            'number': int(raw['number']),
            'observed_at': raw.get('observed_at'),
            'stage': ctx.stage,
            'round': round_no,
            'phase': phase,
            'turn_seat': turn_seat,
            'window': self._situation_window(ctx),
            'seats': seats,
            'own': own,
            'targets': targets,
            'events': event_rows,
            'unknown': unknown,
        }

    def _load_skill_live(self):
        path = self.session_dir / '技能_live.jsonl'
        if not path.exists():
            return []
        rows, seen = [], set()
        try:
            with path.open(encoding='utf-8') as stream:
                for line in stream:
                    if not line.strip():
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    ev = (row or {}).get('event') or {}
                    if (ev.get('status') or '').upper() != 'CONFIRMED':
                        continue
                    if ev.get('event') not in ('SKILL_USE', 'CONVERSION', 'SKILL_REDIRECT',
                                               'SKILL_RESULT', 'SKILL_KNOWN'):
                        continue
                    num = row.get('frame') or (ev.get('evidence') or {}).get('frame')
                    if num is None:
                        continue
                    key = (num, ev.get('event'), ev.get('skill'), ev.get('sequence'))
                    if key in seen:
                        continue
                    seen.add(key)
                    rows.append({'num': int(num), 'row': row})
        except OSError:
            return []
        rows.sort(key=lambda item: item['num'])
        return rows

    def _skill_event_rows(self, number):
        out = []
        while self._skill_cursor < len(self._skill_live) \
                and self._skill_live[self._skill_cursor]['num'] <= number:
            item = self._skill_live[self._skill_cursor]
            self._skill_cursor += 1
            row = item['row']
            ev = row.get('event') or {}
            payload = ev.get('payload') or {}
            skill_name = ev.get('skill')
            if ev.get('event') == 'SKILL_KNOWN':
                skill_name = None
            out.append({
                'kind': 'SKILL',
                'screen_event': ev.get('event'),
                'skill': skill_name,
                'seat': row.get('seat') or (ev.get('payload') or {}).get('seat'),
                'actor': ev.get('actor'),
                'cost_type': payload.get('cost_type'),
                'cost_cards': (payload.get('cards') or payload.get('cost_cards')),
                'virtual': payload.get('virtual'),
                'materials': payload.get('materials'),
                'status': ev.get('status'),
                'source': ev.get('source') or 'PROMPT_TEXT',
                'evidence_frame': (ev.get('evidence') or {}).get('frame') or row.get('frame'),
            })
        return out

    def records(self):
        with (self.session_dir / 'observations.jsonl').open(encoding='utf-8') as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                except ValueError:
                    continue
                yield self.build_record(raw)


def load_session(session_dir):
    session_dir = Path(session_dir)
    day, own_seat, first, last = detect_session_clock(session_dir)
    log_path = session_dir / '逐条日志.txt'
    if not log_path.exists():
        log_path = session_dir / '逐条日志_合并版.txt'
    events = parse_log_lines(_read_lines(log_path), day)
    return SessionFeedBuilder(session_dir, events=events, own_seat=own_seat, day=day)


def build_session_feed(session_dir, output=DEFAULT_FEED_NAME):
    """生成 <session>/算法输入.jsonl，返回统计摘要。"""
    session_dir = Path(session_dir)
    builder = load_session(session_dir)
    target = session_dir / output
    count = 0
    relevant = 0
    stage_counts = {}
    with target.open('w', encoding='utf-8') as stream:
        for record in builder.records():
            stream.write(json.dumps(record, ensure_ascii=False) + '\n')
            count += 1
            stage = record['stage']
            stage_counts[stage] = stage_counts.get(stage, 0) + 1
            if stage not in EXCLUDED_STAGES:
                relevant += 1
    return {
        'session': session_dir.name,
        'output': str(target),
        'records': count,
        'relevantFrames': relevant,
        'logEvents': len(builder.log_events),
        'stageCounts': stage_counts,
    }


def load_feed(path):
    with Path(path).open(encoding='utf-8') as stream:
        for line in stream:
            line = line.strip()
            if line:
                yield json.loads(line)


__all__ = [
    'SCHEMA_VERSION', 'DEFAULT_FEED_NAME', 'EXCLUDED_STAGES', 'TARGET_CARDS',
    'NON_TARGET_CARDS', 'SOURCE_OBSERVATION', 'SOURCE_SITUATION', 'SOURCE_LOG',
    'SOURCE_CARRIED', 'SOURCE_HP_INFERRED', 'SOURCE_DEATH_EVENT',
    'seat_for_role', 'role_for_seat', 'parse_card', 'format_card',
    'parse_log_lines', 'merge_corrections', 'detect_session_clock',
    'SessionFeedBuilder', 'build_session_feed', 'load_session', 'load_feed',
]
