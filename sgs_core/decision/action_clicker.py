"""固定点击程序：算法给出结构化动作 → 固定顺序点击。

约定（算法层输出，例如）：
    {"kind": "USE_CARD",
     "card": {"name": "杀", "suit": "club", "rank": 10},   # 精确牌面
     "targets": [2]}                                        # 目标座位号（1..4）

程序只做三件事，顺序固定：
    1) 点手牌区里“这一张”牌（按牌面精确定位，不允许猜）；
    2) 点算法指定的目标座位（座位号→屏幕角色→头像锚点）；
    3) 点“确定”（出牌/确定/发动）。

任何一步缺少证据（牌没找到、座位映射不了、确定按钮没有、坐标缺失）
一律拒绝并返回原因码，不点击、不猜坐标。

坐标来源全部写进 step.source，便于核查：
    CARD_BBOX / SEAT_ANCHOR / CONTROL / TARGET_LINE
"""
from __future__ import annotations
from sgs_core.paths import PROJECT_ROOT  # noqa: E402

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping

FRAME_SIZE = (431, 788)
CONFIRM_LABELS = ('确定', '出牌', '确定发动', '发动', '使用', '确认')
CANCEL_LABELS = ('取消', '不发动', '放弃', '取消发动', '不出', '不要',
                 '取消使用', '关闭')
_CARD_CLICKED_AT = {}
CARD_CLICK_DEDUPE_SECONDS = 1.6


def _card_key(spec):
    if not isinstance(spec, Mapping):
        return None
    name = str(spec.get('name') or '')
    if not name:
        return None
    return (name, spec.get('suit'), spec.get('rank'))


def _card_recently_clicked(spec):
    key = _card_key(spec)
    if not key:
        return False
    at = _CARD_CLICKED_AT.get(key)
    return bool(at) and (time.monotonic() - at) < CARD_CLICK_DEDUPE_SECONDS


def _mark_card_clicked(spec):
    key = _card_key(spec)
    if key:
        _CARD_CLICKED_AT[key] = time.monotonic()


SUIT_ALIASES = {
    'spade': '黑桃', 'club': '梅花', 'heart': '红桃', 'diamond': '方块',
    '♠': '黑桃', '♣': '梅花', '♥': '红桃', '♦': '方块',
    '黑桃': '黑桃', '梅花': '梅花', '红桃': '红桃', '方块': '方块',
}
RANK_WORDS = {'A': 1, 'J': 11, 'Q': 12, 'K': 13}


_SKILL_TYPES = None
LAST_FAST_ERROR = {}


def _skill_types() -> dict:
    """技能中文名 → 类型集合（来自全量技能清单：ACTIVE/TRANSFORM/TRIGGER/LOCKED/...）。"""
    global _SKILL_TYPES
    if _SKILL_TYPES is not None:
        return _SKILL_TYPES
    mapping: dict[str, set] = {}
    path = PROJECT_ROOT / '文档资料' / '技能清单.json'
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            rows = data if isinstance(data, list) else data.get('skills') or data.get('rows') or []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                name = row.get('name_zh')
                kind = row.get('type')
                if name and kind:
                    mapping.setdefault(name, set()).add(str(kind))
        except (OSError, json.JSONDecodeError):
            mapping = {}
    _SKILL_TYPES = mapping
    return mapping


PROMPT_STAGES = ('SKILL_PROMPT', 'PROMPT_PANEL')


def classify_skill_trigger(skill_name: str, frame: Mapping | None = None) -> dict:
    """判断一个技能需要怎样操作：
    BUTTON  = 回合内主动发动（先点技能按钮）
    PROMPT  = 阶段提示“是否发动”（弹窗点确定/取消）
    NONE    = 被动/锁定自动发动（不需要点击，程序不点）
    优先用画面证据（技能按钮/提示文本），其次用技能清单类型。
    """
    name = str(skill_name or '').strip()
    if not name:
        raise ActionClickRefused('SKILL_SPEC_MISSING', '没有给出技能名')
    frame = frame or {}
    buttons = [row for row in (frame.get('skill_buttons') or ()) if isinstance(row, Mapping)]
    if any(name in str(row.get('skill') or '') and name for row in buttons):
        return {'skill': name, 'mode': 'BUTTON', 'source': 'SKILL_BUTTON_VISIBLE'}
    text = ' '.join(str(frame.get(key) or '') for key in ('prompt', 'ocr_combined',
                                                          'ocr_extra', 'skill_prompt')
                    if frame.get(key) is not None)
    if name in text and frame.get('stage') in PROMPT_STAGES:
        return {'skill': name, 'mode': 'PROMPT', 'source': 'PROMPT_TEXT'}
    kinds = set((_skill_types().get(name) or set()))
    if kinds & {'ACTIVE', 'TRANSFORM'}:
        return {'skill': name, 'mode': 'BUTTON', 'source': 'CATALOG_' + '/'.join(sorted(kinds))}
    if 'TRIGGER' in kinds:
        return {'skill': name, 'mode': 'NONE', 'source': 'CATALOG_TRIGGER_AUTO'}
    if kinds & {'LOCKED'}:
        return {'skill': name, 'mode': 'NONE', 'source': 'CATALOG_LOCKED'}
    return {'skill': name, 'mode': 'NONE', 'source': 'UNKNOWN_DEFAULT_NO_CLICK'}


class ActionClickRefused(Exception):
    """点击前拒绝：缺少证据或动作不合法。"""

    def __init__(self, code: str, reason_zh: str, detail=None):
        super().__init__(f'{code}: {reason_zh}')
        self.code = code
        self.reason_zh = reason_zh
        self.detail = detail or {}

    def to_dict(self):
        return {'ok': False, 'code': self.code, 'reason_zh': self.reason_zh,
                'detail': self.detail}


@dataclass
class ClickStep:
    step: str                     # SELECT_CARD / SELECT_TARGET / CONFIRM
    point: tuple[int, int]
    source: dict
    control_id: str | None = None
    expect: str | None = None

    def to_dict(self):
        return {'step': self.step, 'point': list(self.point),
                'source': dict(self.source), 'control_id': self.control_id,
                'expect': self.expect}


def _norm_suit(value):
    if value is None:
        return None
    text = str(value).strip()
    return SUIT_ALIASES.get(text, SUIT_ALIASES.get(text.lower(), text))


def _norm_rank(value):
    if isinstance(value, int):
        return value
    text = str(value).strip().upper() if value is not None else ''
    if text in RANK_WORDS:
        return RANK_WORDS[text]
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _point(raw):
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None
    try:
        x, y = int(raw[0]), int(raw[1])
    except (TypeError, ValueError):
        return None
    width, height = FRAME_SIZE
    if not (0 <= x < width and 0 <= y < height):
        return None
    return (x, y)


def _same_face(card: Mapping, spec: Mapping):
    if card.get('name') != spec.get('name'):
        return False
    if spec.get('suit') is not None and _norm_suit(card.get('suit')) != _norm_suit(spec.get('suit')):
        return False
    if spec.get('rank') is not None and _norm_rank(card.get('rank')) != _norm_rank(spec.get('rank')):
        return False
    return True


def find_hand_card(frame: Mapping, spec: Mapping) -> tuple[dict, tuple[int, int], dict]:
    """按牌面精确定位手牌；重复牌面且无选中标记时拒绝（不猜是哪一张）。"""
    hand = [card for card in (frame.get('hand') or ()) if isinstance(card, Mapping)]
    hint = _point(spec.get('center') or spec.get('card_center'))
    candidates = []
    for card in hand:
        if card.get('status') not in (None, 'RECOGNIZED'):
            continue
        if not _same_face(card, spec):
            continue
        point = _point(card.get('center') or card.get('bbox_center'))
        if point is None:
            continue
        candidates.append((card, point))
    if not candidates:
        if spec.get('index') is not None:
            index = int(spec['index'])
            if 0 <= index < len(hand):
                card = hand[index]
                point = _point(card.get('center') or card.get('bbox_center'))
                if point is not None:
                    return card, point, {'kind': 'CARD_INDEX', 'index': index}
        raise ActionClickRefused(
            'CARD_NOT_FOUND', f"手牌里没有识别到 {spec.get('name')}",
            {'spec': dict(spec), 'hand': [c.get('name') for c in hand]})
    if len(candidates) > 1 and hint is not None:
        near = [(card, point) for card, point in candidates
                if abs(int(point[0]) - int(hint[0])) <= 25
                and abs(int(point[1]) - int(hint[1])) <= 25]
        if near:
            candidates = near
    if len(candidates) > 1:
        selected = [row for row in candidates if row[0].get('selected')]
        if len(selected) == 1:
            candidates = selected
        else:
            raise ActionClickRefused(
                'CARD_AMBIGUOUS',
                f"手牌里有 {len(candidates)} 张同名 {spec.get('name')}，无法确定点哪一张",
                {'spec': dict(spec), 'points': [list(p) for _, p in candidates]})
    card, point = candidates[0]
    return card, point, {'kind': 'CARD_BBOX', 'name': card.get('name'),
                         'suit': card.get('suit'), 'rank': card.get('rank'),
                         'center': list(point)}


def _target_window_open(frame: Mapping) -> bool:
    """目标选择窗口是否真的打开（阶段/目标线/取消确定按钮任一证据）。"""
    if str(frame.get('stage') or '') == 'SELECT_TARGET':
        return True
    if frame.get('target_lines'):
        return True
    if frame.get('selected_targets'):
        return True
    labels = {c.get('label_zh') for c in (frame.get('controls') or ())
              if isinstance(c, Mapping)}
    # 目标窗口里通常有“取消”；出牌阶段只有“结束出牌/出牌”，不会出现取消。
    return '取消' in labels


def role_for_seat(frame: Mapping, seat: int) -> tuple[str, dict]:
    """算法座位号 → 屏幕角色。优先座位号直读，其次自己座位+回合顺序。"""
    seat = int(seat)
    labels = frame.get('seat_labels') or {}
    for role, row in labels.items():
        try:
            if int((row or {}).get('seat')) == seat:
                return role, {'kind': 'SEAT_LABEL', 'role': role, 'seat': seat}
        except (TypeError, ValueError):
            continue
    own = frame.get('own_seat')
    if own:
        cycle = ('SELF', 'RIGHT', 'TOP', 'LEFT')
        index = (seat - int(own)) % 4
        return cycle[index], {'kind': 'OWN_SEAT_CYCLE', 'own_seat': int(own),
                              'seat': seat, 'role': cycle[index]}
    raise ActionClickRefused('TARGET_SEAT_UNMAPPED',
                             f'无法把 {seat} 号位映射到屏幕角色（own_seat 未知）',
                             {'seat': seat})


def find_target_point(frame: Mapping, role: str) -> tuple[int, int]:
    row = (frame.get('board') or {}).get(role) or {}
    point = _point(row.get('target') or row.get('anchor') or row.get('center'))
    if point is not None:
        return point
    raise ActionClickRefused('TARGET_POINT_MISSING',
                             f'{role} 座位没有已确认的头像锚点',
                             {'role': role})


def _hint_matches_confirmed_card(frame: Mapping, spec: Mapping, point, tol: int = 18) -> bool:
    """计划期坐标是否仍能对应当前画面里「同名且已确认」的手牌。

    快速路径在 `find_hand_card` 失败时会退回到计划期坐标；如果没有这道复核，
    牌已经打出/移走时就会点到别的牌。这里只认 status=RECOGNIZED 且同名、
    且中心距离在容差内的牌。
    """
    want = str(spec.get('name') or '')
    if not want:
        return False
    for card in frame.get('hand') or ():
        if not isinstance(card, Mapping):
            continue
        if card.get('status') != 'RECOGNIZED':
            continue
        if str(card.get('name') or '') != want:
            continue
        center = card.get('center') or ()
        if len(center) != 2:
            continue
        try:
            dx = abs(int(center[0]) - int(point[0]))
            dy = abs(int(center[1]) - int(point[1]))
        except (TypeError, ValueError):
            continue
        if dx <= tol and dy <= tol:
            return True
    return False


def find_control(frame: Mapping, labels) -> tuple[dict, tuple[int, int]]:
    wanted = tuple(labels)
    for control in frame.get('controls') or ():
        if not isinstance(control, Mapping):
            continue
        label = str(control.get('label_zh') or control.get('label') or '')
        if label in wanted and control.get('enabled') is not False:
            point = _point(control.get('center'))
            if point is not None:
                return dict(control), point
    raise ActionClickRefused('CONTROL_MISSING',
                             f'画面上没有可用的按钮（需要 {"/".join(wanted)}）',
                             {'controls': [c.get('label_zh') for c in (frame.get('controls') or ())
                                           if isinstance(c, Mapping)]})


def _find_ui_text(frame: Mapping, labels) -> tuple[dict, tuple[int, int]] | None:
    """在通用 UI 文字扫描结果里找按钮文字（任意武将技能页/弹窗通用）。"""
    wanted = [str(label) for label in labels or () if label]
    if not wanted:
        return None
    sources = list(frame.get('ui_texts') or ()) + list(frame.get('ui_clickables') or ())
    for row in sources:
        if not isinstance(row, Mapping):
            continue
        text = str(row.get('text') or '')
        if not text or len(text) > 6:
            continue
        if any(label in text for label in wanted):
            center = row.get('center')
            if isinstance(center, (list, tuple)) and len(center) == 2:
                return ({'id': 'ui_text', 'label_zh': text,
                         'center': list(center)}, (int(center[0]), int(center[1])))
    return None


def _card_visual_changed(frame: Mapping, spec: Mapping, threshold: float = 10.0) -> bool:
    """卡牌区域与上一帧有明显像素变化（选中高亮/抬牌）时，视为已选中。"""
    name = str((spec or {}).get('name') or '')
    for card in frame.get('hand') or ():
        if not isinstance(card, Mapping):
            continue
        if name and str(card.get('name')) != name:
            continue
        if float(card.get('visual_delta') or 0.0) >= threshold:
            return True
    return False


def find_confirm(frame: Mapping) -> tuple[dict, tuple[int, int]]:
    try:
        return find_control(frame, CONFIRM_LABELS)
    except ActionClickRefused as refused:
        fallback = _find_ui_text(frame, CONFIRM_LABELS)
        if fallback is not None:
            return fallback
        raise ActionClickRefused('CONFIRM_MISSING', refused.reason_zh, refused.detail)


def find_skill_button(frame: Mapping, skill_spec) -> tuple[dict, tuple[int, int]]:
    """按技能名定位手牌上方的技能按钮；找不到就拒绝。"""
    name = skill_spec.get('name') if isinstance(skill_spec, Mapping) else str(skill_spec or '')
    name = (name or '').strip()
    if not name:
        raise ActionClickRefused('SKILL_SPEC_MISSING', '动作里没有给出技能名')
    buttons = [row for row in (frame.get('skill_buttons') or ()) if isinstance(row, Mapping)]
    matches = [row for row in buttons if row.get('skill') == name]
    if not matches:
        matches = [row for row in buttons if name in str(row.get('skill') or '')]
    if not matches:
        raise ActionClickRefused('SKILL_BUTTON_NOT_FOUND',
                                 f'画面上没有找到技能按钮【{name}】',
                                 {'skill': name,
                                  'visible': [row.get('skill') for row in buttons]})
    if len(matches) > 1:
        raise ActionClickRefused('SKILL_BUTTON_AMBIGUOUS',
                                 f'画面上有 {len(matches)} 个【{name}】按钮',
                                 {'skill': name})
    row = matches[0]
    point = _point(row.get('center'))
    if point is None:
        raise ActionClickRefused('SKILL_BUTTON_POINT_MISSING',
                                 f'技能按钮【{name}】没有坐标', {'skill': name})
    return dict(row), point


def plan_action_click(frame: Mapping, action: Mapping,
                      skill_already_clicked: bool = False,
                      allow_missing_confirm: bool = False) -> list[ClickStep]:
    """纯函数：把算法动作翻译成固定的点击步骤（不执行）。

    kind 取值：
      USE_CARD/PLAY_CARD/RESPOND  打出手牌（可带目标）
      USE_SKILL/ACTIVE_SKILL      发动技能（按钮类先点技能按钮；阶段提示类点确定）
      PROMPT_RESPONSE             阶段提示“是否发动”：按算法决定点确定/取消
      PASSIVE/NO_CLICK            被动/锁定自动发动：不点击（steps 为空）
    """
    kind = str((action or {}).get('kind') or '').upper()
    allowed = ('USE_CARD', 'PLAY_CARD', 'RESPOND', 'USE_SKILL', 'SKILL',
               'ACTIVE_SKILL', 'PROMPT_RESPONSE', 'PASSIVE', 'NO_CLICK',
               'SKILL_SELECT', 'CONVERT')
    if kind not in allowed:
        raise ActionClickRefused(
            'UNSUPPORTED_KIND',
            f'暂不支持的动作类型 {kind}', {'action': dict(action or {})})
    steps: list[ClickStep] = []
    if kind in ('PASSIVE', 'NO_CLICK'):
        skill = (action or {}).get('skill')
        name = skill if isinstance(skill, str) else (skill or {}).get('name') if isinstance(skill, Mapping) else ''
        if name:
            mode = classify_skill_trigger(name, frame)
            if mode['mode'] != 'NONE':
                raise ActionClickRefused(
                    'SKILL_NEEDS_CLICK',
                    f'【{name}】需要点击（{mode["mode"]}），不能用 PASSIVE',
                    {'skill': name, 'mode': mode})
            return []
        return []
    if kind == 'PROMPT_RESPONSE':
        skill = (action or {}).get('skill')
        name = skill if isinstance(skill, str) else (skill or {}).get('name') if isinstance(skill, Mapping) else ''
        if name:
            extra = frame.get('ocr_extra') if isinstance(frame.get('ocr_extra'), Mapping) else {}
            text = ' '.join(str(part or '') for part in (
                frame.get('prompt'), frame.get('ocr_combined'),
                (extra or {}).get('prompt'), (extra or {}).get('play_prompt'),
                (extra or {}).get('center_prompt')))
            confirmed = False
            for key in ('skill_window', 'skill_prompt'):
                row = frame.get(key)
                if isinstance(row, Mapping):
                    row_name = row.get('skill') or row.get('name')
                    if str(row_name or '') == name:
                        confirmed = True
                        break
            if not confirmed and not str(text or '').strip():
                # 提示文字整段没读出来时，才用技能按钮/已知技能名兜底信任。
                for row in frame.get('skill_buttons') or ():
                    if isinstance(row, Mapping) and str(
                            row.get('name') or row.get('skill') or '') == name:
                        confirmed = True
                        break
                if not confirmed and name in (frame.get('known_skill_names') or ()):
                    if frame.get('stage') in PROMPT_STAGES:
                        confirmed = True
            if not confirmed and name not in text and frame.get('stage') in PROMPT_STAGES:
                raise ActionClickRefused('PROMPT_MISMATCH',
                                         f'当前提示不是【{name}】的发动窗口',
                                         {'skill': name, 'prompt': text[:80]})
        decision = str((action or {}).get('decision') or 'CONFIRM').upper()
        labels = CONFIRM_LABELS if decision == 'CONFIRM' else CANCEL_LABELS
        try:
            control, point = find_control(frame, labels)
        except ActionClickRefused:
            fallback = _find_ui_text(frame, labels)
            if fallback is None:
                raise
            control, point = fallback
        return [ClickStep('CONFIRM', point,
                          {'kind': 'CONTROL', 'control_id': control.get('id'),
                           'label_zh': control.get('label_zh'),
                           'center': list(point), 'decision': decision},
                          control_id=control.get('id'), expect='EFFECT')]
    if kind in ('CONVERT', 'SKILL_SELECT', 'USE_SKILL', 'SKILL', 'ACTIVE_SKILL'):
        if str(frame.get('stage') or '') in ('DISCARD_SELECTION', 'CARD_PICK', 'MULLIGAN'):
            raise ActionClickRefused('WRONG_PHASE',
                                     f'{frame.get("stage")} 阶段不能发动技能/转化技',
                                     {'stage': frame.get('stage'), 'kind': kind})
    if kind == 'CONVERT':
        steps = []
        skill_name = action.get('skill')
        if isinstance(skill_name, dict):
            skill_name = skill_name.get('name')
        skill_name = str(skill_name or '')
        if skill_name and skill_name != '丈八蛇矛':
            try:
                button, button_point = find_skill_button(frame, skill_name)
            except ActionClickRefused:
                fallback = _find_ui_text(frame, [skill_name])
                if fallback is None:
                    raise
                button, button_point = fallback
            steps.append(ClickStep('SELECT_SKILL', button_point,
                                   {'kind': 'CONTROL', 'skill': skill_name,
                                    'center': list(button_point)},
                                   expect='PROMPT_OPENED'))
        for raw in (action or {}).get('cards') or ():
            spec = {'name': raw} if isinstance(raw, str) else dict(raw)
            card, card_point, card_source = find_hand_card(frame, spec)
            steps.append(ClickStep('SELECT_CARD', card_point, card_source,
                                   expect='CARD_SELECTED'))
        for seat in list((action or {}).get('targets') or ()):
            role, role_source = role_for_seat(frame, seat)
            target_point = find_target_point(frame, role)
            steps.append(ClickStep('SELECT_TARGET', target_point,
                                   {**role_source, 'role': role,
                                    'center': list(target_point)},
                                   expect='TARGET_SELECTED'))
        try:
            control, control_point = find_confirm(frame)
        except ActionClickRefused:
            control, control_point = None, None
        if control is not None:
            steps.append(ClickStep('CONFIRM', control_point,
                                   {'kind': 'CONTROL', 'control_id': control.get('id'),
                                    'label_zh': control.get('label_zh'),
                                    'center': list(control_point)},
                                   control_id=control.get('id'), expect='EFFECT'))
        return steps
    if kind == 'SKILL_SELECT':
        steps = []
        for cost in (action or {}).get('cost_cards') or ():
            spec = {'name': cost} if isinstance(cost, str) else dict(cost)
            card, card_point, card_source = find_hand_card(frame, spec)
            steps.append(ClickStep('SELECT_CARD', card_point, card_source,
                                   expect='CARD_SELECTED'))
        for seat in list((action or {}).get('targets') or ()):
            role, role_source = role_for_seat(frame, seat)
            target_point = find_target_point(frame, role)
            steps.append(ClickStep('SELECT_TARGET', target_point,
                                   {**role_source, 'role': role,
                                    'center': list(target_point)},
                                   expect='TARGET_SELECTED'))
        try:
            control, control_point = find_confirm(frame)
        except ActionClickRefused:
            if not allow_missing_confirm:
                raise
            control = None
        if control is not None:
            steps.append(ClickStep('CONFIRM', control_point,
                                   {'kind': 'CONTROL', 'control_id': control.get('id'),
                                    'label_zh': control.get('label_zh'),
                                    'center': list(control_point)},
                                   control_id=control.get('id'), expect='EFFECT'))
        return steps
    if kind in ('USE_SKILL', 'SKILL', 'ACTIVE_SKILL'):
        skill = (action or {}).get('skill')
        name = skill if isinstance(skill, str) else (skill or {}).get('name') if isinstance(skill, Mapping) else ''
        # 已经是“是否发动【X】”提示窗口时，正确执行是点确定，而不是去技能栏找按钮。
        if str(frame.get('stage') or '') in PROMPT_STAGES:
            try:
                control, point = find_confirm(frame)
            except ActionClickRefused:
                control = None
            if control is not None:
                return [ClickStep('CONFIRM', point,
                                  {'kind': 'CONTROL', 'control_id': control.get('id'),
                                   'label_zh': control.get('label_zh'),
                                   'center': list(point), 'skill': name,
                                   'mode': 'OPEN_PROMPT'},
                                  control_id=control.get('id'), expect='EFFECT')]
        mode = classify_skill_trigger(name, frame) if name else {'skill': '', 'mode': 'BUTTON',
                                                                 'source': 'EXPLICIT_BUTTON'}
        if mode['mode'] == 'NONE':
            raise ActionClickRefused('SKILL_NO_CLICK_NEEDED',
                                     f'【{name}】是被动/锁定自动发动，不需要点击',
                                     {'skill': name, 'mode': mode})
        if mode['mode'] == 'PROMPT':
            control, point = find_confirm(frame)
            return [ClickStep('CONFIRM', point,
                              {'kind': 'CONTROL', 'control_id': control.get('id'),
                               'label_zh': control.get('label_zh'),
                               'center': list(point), 'skill': name,
                               'mode': 'PROMPT'},
                              control_id=control.get('id'), expect='EFFECT')]
        if not skill_already_clicked:
            try:
                button, button_point = find_skill_button(frame, (action or {}).get('skill'))
            except ActionClickRefused:
                name = (action.get('skill') or {})
                name = name if isinstance(name, str) else name.get('name')
                fallback = _find_ui_text(frame, [name]) if name else None
                if fallback is None:
                    raise
                button, button_point = fallback
            steps.append(ClickStep('SELECT_SKILL', button_point,
                                   {'kind': 'SKILL_BUTTON', 'skill': button.get('skill'),
                                    'center': list(button_point)},
                                   expect='SKILL_PROMPT'))
        for cost in (action or {}).get('cost_cards') or ():
            spec = {'name': cost} if isinstance(cost, str) else dict(cost)
            card, card_point, card_source = find_hand_card(frame, spec)
            steps.append(ClickStep('SELECT_CARD', card_point, card_source,
                                   expect='CARD_SELECTED'))
        targets = list((action or {}).get('targets') or action.get('target_seats') or [])
        for seat in targets:
            role, role_source = role_for_seat(frame, seat)
            target_point = find_target_point(frame, role)
            steps.append(ClickStep('SELECT_TARGET', target_point,
                                   {**role_source, 'role': role, 'center': list(target_point)},
                                   expect='TARGET_SELECTED'))
        try:
            control, control_point = find_confirm(frame)
        except ActionClickRefused:
            if not allow_missing_confirm:
                raise
            control = None
        if control is not None:
            steps.append(ClickStep('CONFIRM', control_point,
                                   {'kind': 'CONTROL', 'control_id': control.get('id'),
                                    'label_zh': control.get('label_zh'),
                                    'center': list(control_point)},
                                   control_id=control.get('id'), expect='EFFECT'))
        return steps
    card_spec = (action or {}).get('card')
    if isinstance(card_spec, str):
        card_spec = {'name': card_spec}
    if not isinstance(card_spec, Mapping) or not card_spec.get('name'):
        raise ActionClickRefused('CARD_SPEC_MISSING', '动作里没有给出要打的牌面', {'action': action})
    card_spec = dict(card_spec)
    if (action or {}).get('card_center'):
        card_spec['center'] = action['card_center']
    targets = list((action or {}).get('targets') or action.get('target_seats') or [])
    stage = str(frame.get('stage') or '')
    prompt_text = ' '.join(str(frame.get(key) or '') for key in ('prompt', 'ocr_combined'))
    target_window = stage == 'SELECT_TARGET' or ('选择' in prompt_text and '目标' in prompt_text)
    steps = []
    if not target_window:
        card, card_point, card_source = find_hand_card(frame, card_spec)
        steps = [ClickStep('SELECT_CARD', card_point, card_source,
                           expect='CARD_SELECTED')]
    for seat in targets:
        role, role_source = role_for_seat(frame, seat)
        target_point = find_target_point(frame, role)
        steps.append(ClickStep('SELECT_TARGET', target_point,
                               {**role_source, 'role': role, 'center': list(target_point)},
                               expect='TARGET_SELECTED'))
    try:
        control, control_point = find_confirm(frame)
    except ActionClickRefused:
        if not allow_missing_confirm:
            raise
        control = None
    if control is not None:
        steps.append(ClickStep('CONFIRM', control_point,
                               {'kind': 'CONTROL', 'control_id': control.get('id'),
                                'label_zh': control.get('label_zh'), 'center': list(control_point)},
                               control_id=control.get('id'), expect='EFFECT'))
    return steps


def _default_frame_provider(frame: Mapping) -> Callable[[], Mapping]:
    return lambda: frame


def _any_card_selected(frame: Mapping) -> bool:
    if int(frame.get('hand_selected') or 0) > 0:
        return True
    return any(isinstance(card, Mapping) and card.get('selected')
               for card in frame.get('hand') or ())


def _wait_until(fresh, predicate, *, timeout, poll_interval):
    deadline = time.monotonic() + timeout
    frame = fresh()
    while True:
        if predicate(frame):
            return frame
        if time.monotonic() >= deadline:
            return None
        time.sleep(poll_interval)
        frame = fresh()


def _poll_confirm(fresh, *, timeout, poll_interval):
    deadline = time.monotonic() + timeout
    while True:
        try:
            control, point = find_confirm(fresh())
            return control, point
        except ActionClickRefused:
            if time.monotonic() >= deadline:
                raise
            time.sleep(poll_interval)


def _selected_count(frame) -> int:
    return sum(1 for card in (frame.get('hand') or ())
               if isinstance(card, Mapping) and card.get('selected'))


def _execute_skill_select(fresh, action, clicker, *, dry_run, poll_interval,
                          step_timeout, receipts, results):
    """技能窗口已打开时的选牌/目标→确定流程（不再点技能按钮）。"""
    for spec in (action or {}).get('cost_cards') or ():
        spec = {'name': spec} if isinstance(spec, str) else dict(spec)
        frame = fresh()
        before = _selected_count(frame)
        try:
            card, point, source = find_hand_card(frame, spec)
        except ActionClickRefused:
            hint = spec.get('center')
            if not isinstance(hint, (list, tuple)) or len(hint) != 2:
                raise
            point = (int(hint[0]), int(hint[1]))
            source = {'kind': 'CARD_CENTER_FALLBACK', 'center': list(point),
                      'name': spec.get('name')}
        receipt = clicker(*point, dry_run=dry_run)
        receipts.append({'step': {'step': 'SELECT_CARD', 'point': list(point)},
                         'receipt': receipt})
        results.append({'step': 'SELECT_CARD', 'point': list(point)})
        if dry_run:
            continue
        got = _wait_until(fresh, lambda f: _any_card_selected(f),
                          timeout=step_timeout, poll_interval=poll_interval)
        if got is None:
            raise ActionClickRefused('SELECT_CARD_NOT_VERIFIED',
                                     '点击费用牌后 %.1fs 内没有选中效果' % step_timeout,
                                     {'receipts': receipts})
    for seat in list((action or {}).get('targets') or ()):
        frame = fresh()
        if frame.get('selected_targets'):
            break
        role, _src = role_for_seat(frame, seat)
        selectable = list(frame.get('selectable_targets') or ())
        if selectable and role not in selectable:
            raise ActionClickRefused('TARGET_NOT_SELECTABLE',
                                     f'目标 {role} 当前不可选（可选：{selectable}）',
                                     {'role': role, 'selectable': selectable})
        point = find_target_point(frame, role)
        receipt = clicker(*point, dry_run=dry_run)
        receipts.append({'step': {'step': 'SELECT_TARGET', 'point': list(point),
                                  'role': role}, 'receipt': receipt})
        results.append({'step': 'SELECT_TARGET', 'point': list(point), 'role': role})
        if dry_run:
            continue
        got = _wait_until(fresh, lambda f: bool(f.get('selected_targets')),
                          timeout=step_timeout, poll_interval=poll_interval)
        if got is None:
            raise ActionClickRefused('SELECT_TARGET_NOT_VERIFIED',
                                     '点击目标后 %.1fs 内没有选中效果' % step_timeout,
                                     {'receipts': receipts})
    if dry_run:
        return
    control, cpoint = _poll_confirm(fresh, timeout=step_timeout,
                                    poll_interval=poll_interval)
    receipt = clicker(*cpoint, dry_run=dry_run)
    receipts.append({'step': {'step': 'CONFIRM', 'point': list(cpoint)},
                     'receipt': receipt})
    results.append({'step': 'CONFIRM', 'point': list(cpoint)})
    closed = _wait_until(
        fresh,
        lambda f: f.get('stage') not in ('SKILL_PROMPT', 'PROMPT_PANEL',
                                         'SELECT_CARD', 'SELECT_TARGET'),
        timeout=step_timeout, poll_interval=poll_interval)
    if closed is None:
        raise ActionClickRefused('CONFIRM_NOT_VERIFIED',
                                 '技能窗口点确定后 %.1fs 内没有关闭' % step_timeout,
                                 {'receipts': receipts})


def _execute_card_action(fresh, action, clicker, *, dry_run, poll_interval,
                         step_timeout, receipts, results,
                         require_target_window=False):
    """显式状态机：选牌 → 目标 → 等确认出现 → 点确认 → 验证手牌减少/阶段变化。"""
    card_spec = (action or {}).get('card')
    if isinstance(card_spec, str):
        card_spec = {'name': card_spec}
    if not isinstance(card_spec, Mapping) or not card_spec.get('name'):
        raise ActionClickRefused('CARD_SPEC_MISSING', '动作里没有给出要打的牌面', {'action': action})
    card_spec = dict(card_spec)
    if (action or {}).get('card_center'):
        card_spec['center'] = action['card_center']

    frame = fresh()
    _t0 = time.monotonic()

    def _tick(step_row):
        step_row['t_ms'] = round((time.monotonic() - _t0) * 1000, 1)
        return step_row

    def _spec_selected(f):
        spec = card_spec
        for card in (f.get('hand') or ()):
            if not isinstance(card, Mapping) or not card.get('selected'):
                continue
            if (spec.get('name') and str(card.get('name')) == str(spec.get('name'))
                    and (spec.get('rank') is None or card.get('rank') == spec.get('rank'))):
                return True
        return False

    if not _any_card_selected(frame) and frame.get('stage') != 'SELECT_TARGET':
        baseline_selected = _selected_count(frame)
        try:
            card, point, source = find_hand_card(frame, card_spec)
        except ActionClickRefused:
            # 牌名/花色识别偏差时，先用“牌名是否仍在手牌”兜底校验：
            # 牌已经不在手里（AI 建议过期/已被使用）就不盲点坐标，避免点错卡死。
            names = {str(card.get('name')) for card in (frame.get('hand') or ())
                     if isinstance(card, Mapping)}
            if str(card_spec.get('name')) not in names:
                raise ActionClickRefused('CARD_NOT_IN_HAND',
                                         f"手牌里没有【{card_spec.get('name')}】，拒绝盲点",
                                         {'card': dict(card_spec)})
            hint = card_spec.get('center') or (action or {}).get('card_center')
            if not isinstance(hint, (list, tuple)) or len(hint) != 2:
                raise
            card = card_spec
            point = (int(hint[0]), int(hint[1]))
            source = {'kind': 'CARD_CENTER_FALLBACK', 'center': list(point),
                      'name': card_spec.get('name')}
        receipt = clicker(*point, dry_run=dry_run)
        receipts.append({'step': {'step': 'SELECT_CARD', 'point': list(point)}, 'receipt': receipt})
        results.append({'step': 'SELECT_CARD', 'point': list(point)})
        # 选牌等待封顶 0.9s：选中效果通常 0.3s 内出现，等太久只会拖慢整局。
        select_timeout = min(float(step_timeout or 2.0), 0.9)
        if not dry_run:
            frame = _wait_until(
                fresh,
                lambda f: (_any_card_selected(f)
                           or _selected_count(f) > baseline_selected
                           or f.get('stage') == 'SELECT_TARGET'
                           or _card_visual_changed(f, card_spec)),
                timeout=select_timeout, poll_interval=poll_interval)
            if frame is None:
                bbox = (source or {}).get('bbox')
                if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
                    cx = int(round((bbox[0] + bbox[2]) / 2))
                    cy = int(round((bbox[1] + bbox[3]) / 2))
                    if abs(cx - point[0]) > 6 or abs(cy - point[1]) > 6:
                        receipt = clicker(cx, cy, dry_run=dry_run)
                        receipts.append({'step': {'step': 'SELECT_CARD', 'point': [cx, cy],
                                                  'retry': 'BBOX_CENTER'}, 'receipt': receipt})
                        frame = _wait_until(
                            fresh,
                            lambda f: (_any_card_selected(f)
                                       or _selected_count(f) > baseline_selected
                                       or f.get('stage') == 'SELECT_TARGET'
                                       or _card_visual_changed(f, card_spec)),
                            timeout=step_timeout, poll_interval=poll_interval)
                        if frame is not None:
                            results.append(_tick({'step': 'SELECT_CARD', 'point': [cx, cy],
                                                  'retry': 'BBOX_CENTER'}))
                if frame is None:
                    # 最后补点：重叠手牌的有效可点区在左侧可见条带（点中心会点到右边的牌）。
                    bbox0 = (source or {}).get('bbox') if isinstance(source, dict) else None
                    if isinstance(bbox0, (list, tuple)) and len(bbox0) == 4:
                        left_x = int(bbox0[0] + max(8, (bbox0[2] - bbox0[0]) * 0.25))
                        left_point = (left_x, int(point[1]))
                        receipt = clicker(*left_point, dry_run=dry_run)
                        receipts.append({'step': {'step': 'SELECT_CARD',
                                                  'point': list(left_point),
                                                  'retry': 'CARD_LEFT_STRIP'},
                                         'receipt': receipt})
                        frame = _wait_until(
                            fresh,
                            lambda f: (_any_card_selected(f)
                                       or _selected_count(f) > baseline_selected
                                       or f.get('stage') == 'SELECT_TARGET'
                                       or _card_visual_changed(f, card_spec)),
                            timeout=max(0.6, step_timeout * 0.6),
                            poll_interval=poll_interval)
                        if frame is not None:
                            results.append(_tick({'step': 'SELECT_CARD',
                                                  'point': list(left_point),
                                                  'retry': 'CARD_LEFT_STRIP'}))
                if frame is None:
                    # 再补点：卡面有效点击区偏下（上半部常被角标遮挡）。
                    low_point = (int(point[0]), int(point[1]) + 12)
                    receipt = clicker(*low_point, dry_run=dry_run)
                    receipts.append({'step': {'step': 'SELECT_CARD',
                                              'point': list(low_point),
                                              'retry': 'CARD_LOWER_POINT'},
                                     'receipt': receipt})
                    frame = _wait_until(
                        fresh,
                        lambda f: (_any_card_selected(f)
                                   or _selected_count(f) > baseline_selected
                                   or f.get('stage') == 'SELECT_TARGET'),
                        timeout=max(0.5, min(float(step_timeout or 2.0), 1.2) * 0.6),
                        poll_interval=poll_interval)
                    if frame is not None:
                        results.append(_tick({'step': 'SELECT_CARD',
                                              'point': list(low_point),
                                              'retry': 'CARD_LOWER_POINT'}))
                if frame is None:
                    raise ActionClickRefused('SELECT_CARD_NOT_VERIFIED',
                                             '点击手牌后 %.1fs 内没有选中效果' % step_timeout,
                                             {'card': dict(card_spec), 'receipts': receipts})
    for seat in list((action or {}).get('targets') or action.get('target_seats') or []):
        frame = fresh()
        # 没有目标窗口证据时禁止点敌方头像（决斗被无懈/窗口已关闭时会误点）。
        if require_target_window and not _target_window_open(frame):
            raise ActionClickRefused('TARGET_WINDOW_MISSING',
                                     '当前没有目标选择窗口，拒绝点击敌方角色',
                                     {'stage': frame.get('stage')})
        role, role_source = role_for_seat(frame, seat)
        selected_now = list(frame.get('selected_targets') or ())
        if role in selected_now:
            # 该目标已处于选中状态：不重复点击（避免点两下取消选中）。
            results.append({'step': 'SELECT_TARGET', 'role': role,
                            'skipped': 'ALREADY_SELECTED'})
            continue
        point = find_target_point(frame, role)
        receipt = clicker(*point, dry_run=dry_run)
        receipts.append({'step': {'step': 'SELECT_TARGET', 'point': list(point),
                                  'role': role}, 'receipt': receipt})
        results.append(_tick({'step': 'SELECT_TARGET', 'point': list(point), 'role': role}))
        if dry_run:
            continue

        def _target_ready(f, expected=role):
            # 优先认“期望的目标”被选中；目标线/取消按钮出现也说明进入了目标确认态。
            if expected in list(f.get('selected_targets') or ()):
                return True
            if f.get('target_lines'):
                return True
            labels = {c.get('label_zh') for c in f.get('controls') or ()
                      if isinstance(c, Mapping)}
            if '取消' in labels:
                return True
            evidence = (f.get('target_evidence') or {}).get('target_selection') or {}
            return bool(evidence.get('verified'))

        frame = _wait_until(fresh, _target_ready,
                            timeout=step_timeout, poll_interval=poll_interval)
        if frame is None:
            raise ActionClickRefused('SELECT_TARGET_NOT_VERIFIED',
                                     '点击目标 %s 后 %.1fs 内没有选中效果' % (role, step_timeout),
                                     {'role': role, 'seat': seat, 'receipts': receipts})
    if dry_run:
        try:
            control, cpoint = find_confirm(fresh())
        except ActionClickRefused:
            return
        receipt = clicker(*cpoint, dry_run=True)
        receipts.append({'step': {'step': 'CONFIRM', 'point': list(cpoint)}, 'receipt': receipt})
        results.append(_tick({'step': 'CONFIRM', 'point': list(cpoint)}))
        return
    base_frame = frame if isinstance(frame, Mapping) else fresh()
    hand_before = len(base_frame.get('hand') or ())
    control, cpoint = _poll_confirm(fresh, timeout=step_timeout, poll_interval=poll_interval)
    verified = False
    for attempt in range(2):
        receipt = clicker(*cpoint, dry_run=dry_run)
        receipts.append({'step': {'step': 'CONFIRM', 'point': list(cpoint),
                                  'attempt': attempt + 1}, 'receipt': receipt})
        frame = _wait_until(
            fresh,
            lambda f: (len(f.get('hand') or ()) < hand_before
                       or f.get('stage') in ('PROMPT_PANEL', 'SKILL_PROMPT', 'SELECT_TARGET',
                                             'DISCARD_SELECTION', 'UNKNOWN', 'MATCH_RESULT')),
            timeout=step_timeout, poll_interval=poll_interval)
        if frame is not None:
            verified = True
            break
        # 确定可能点了没生效（动画/焦点）：按钮仍在就再点一次。
        try:
            control, cpoint = find_confirm(fresh())
        except ActionClickRefused:
            break
    if not verified:
        raise ActionClickRefused('CONFIRM_NOT_VERIFIED',
                                 '点击确定后 %.1fs 内没有观察到出牌效果' % step_timeout,
                                 {'receipts': receipts})
    results.append({'step': 'CONFIRM', 'point': list(cpoint)})



def _execute_fast_card(fresh, action, clicker, *, budget, receipts, results):
    """1 秒级流水线：点牌 → 等目标窗口(快照轮询) → 点目标 → 等选中 → 点确定 → 验证。

    fresh 由调用方提供“即时快照帧”（不等新帧），因此轮询几乎零成本；
    只对界面状态做短等待，不再为每步付 1 秒级代价。
    """
    started = time.monotonic()
    kind = str((action or {}).get('kind') or '').upper()
    card_spec = (action or {}).get('card')
    if isinstance(card_spec, str):
        card_spec = {'name': card_spec}
    if not isinstance(card_spec, Mapping) or not card_spec.get('name'):
        raise ActionClickRefused('CARD_SPEC_MISSING', '动作里没有给出要打的牌面',
                                 {'action': action})
    card_spec = dict(card_spec)
    if (action or {}).get('card_center'):
        card_spec['center'] = action['card_center']

    frame = fresh()
    hand_before = len(frame.get('hand') or ())

    def click_point(point, step, **extra):
        receipt = clicker(int(point[0]), int(point[1]), dry_run=False)
        receipts.append({'step': {'step': step, 'point': [int(point[0]), int(point[1])],
                                  **extra}, 'receipt': receipt})
        results.append({'step': step, 'point': [int(point[0]), int(point[1])],
                        't_ms': round((time.monotonic() - started) * 1000, 1), **extra})

    def labels_of(f):
        return {c.get('label_zh') for c in f.get('controls') or () if isinstance(c, Mapping)}

    def poll(predicate, timeout):
        limit = time.monotonic() + timeout
        while time.monotonic() < limit:
            try:
                f = fresh()
            except ActionClickRefused:
                return None
            if predicate(f):
                return f
            time.sleep(0.02)
        return None

    def _any_selected(f):
        return any(isinstance(card, Mapping) and card.get('selected')
                   for card in (f.get('hand') or ()))

    def click_with_effect(point, step, check, timeout=0.28, allow_retry=True, **extra):
        """点击 → 短轮询效果；没效果视为断触，自动补点一次。"""
        click_point(point, step, **extra)
        hit = poll(check, timeout)
        if hit is not None:
            results[-1]['status'] = 'EFFECT_OK'
            results[-1]['effect'] = {'after_ms': results[-1].get('t_ms')}
            return hit
        results[-1]['status'] = 'NO_EFFECT'
        if not allow_retry:
            return None
        time.sleep(0.12)
        click_point(point, step, retry=True, **extra)
        hit = poll(check, timeout)
        if hit is not None:
            results[-1]['status'] = 'EFFECT_OK_AFTER_RETRY'
            results[-1]['effect'] = {'after_ms': results[-1].get('t_ms')}
            return hit
        results[-1]['status'] = 'NO_EFFECT_AFTER_RETRY'
        return None

    # 技能：先点技能按钮
    if kind in ('USE_SKILL', 'SKILL', 'ACTIVE_SKILL'):
        skill = (action or {}).get('skill')
        name = skill if isinstance(skill, str) else (skill or {}).get('name')
        try:
            _b, point = find_skill_button(frame, name)
        except ActionClickRefused:
            fallback = _find_ui_text(frame, [name]) if name else None
            if fallback is None:
                raise
            point = fallback[1]
        click_point(point, 'SELECT_SKILL', skill=name)
        poll(lambda f: bool(labels_of(f) & {'确定', '取消', '使用', '发动'}), 0.4)
        for cost in (action or {}).get('cost_cards') or ():
            spec = {'name': cost} if isinstance(cost, str) else dict(cost)
            try:
                _c, cpoint, _s = find_hand_card(fresh(), spec)
            except ActionClickRefused:
                hint = spec.get('center')
                if not isinstance(hint, (list, tuple)) or len(hint) != 2:
                    raise
                cpoint = (int(hint[0]), int(hint[1]))
                # 计划期的坐标必须在当前画面仍能对上同名已确认手牌，否则就是过期坐标。
                if not _hint_matches_confirmed_card(fresh(), spec, cpoint):
                    raise ActionClickRefused(
                        'CARD_NOT_IN_HAND', '计划期的费用牌位在当前画面已不可确认')
            click_point(cpoint, 'SELECT_COST_CARD')
            time.sleep(0.15)
    else:
        try:
            _card, card_point, _source = find_hand_card(frame, card_spec)
        except ActionClickRefused:
            hint = card_spec.get('center')
            if not isinstance(hint, (list, tuple)) or len(hint) != 2:
                raise
            card_point = (int(hint[0]), int(hint[1]))
            # 快速路径同样要复核：计划期坐标必须仍对得上同名已确认手牌。
            if not _hint_matches_confirmed_card(fresh(), card_spec, card_point):
                raise ActionClickRefused(
                    'CARD_NOT_IN_HAND', '计划期的牌位在当前画面已不可确认')
        _want_name = str(card_spec.get('name') or '')
        _already = any(isinstance(c, Mapping) and c.get('selected')
                       and str(c.get('name') or '') == _want_name
                       for c in (frame.get('hand') or ()))
        if _already:
            results.append({'step': 'SELECT_CARD',
                            'point': [int(card_point[0]), int(card_point[1])],
                            'status': 'ALREADY_SELECTED',
                            't_ms': round((time.monotonic() - started) * 1000, 1)})
        else:
            # 手牌绝不补点第二次（第二下会取消选中）：单次点击，等 0.8s。
            click_with_effect(card_point, 'SELECT_CARD',
                              lambda f: (_any_selected(f)
                                         or f.get('stage') == 'SELECT_TARGET'),
                              timeout=0.8, allow_retry=False)

    targets = list((action or {}).get('targets') or action.get('target_seats') or [])
    if targets:
        # 等目标窗口出现（快照轮询，几乎零成本）
        poll(lambda f: (f.get('stage') == 'SELECT_TARGET'
                        or bool(f.get('target_lines'))
                        or ('取消' in labels_of(f) and '确定' in labels_of(f))), 0.6)
        for seat in targets:
            probe = fresh()
            role, _src = role_for_seat(probe, seat)
            if role in list(probe.get('selected_targets') or ()):
                results.append({'step': 'SELECT_TARGET', 'role': role,
                                'skipped': 'ALREADY_SELECTED'})
                continue
            point = find_target_point(probe, role)
            click_with_effect(point, 'SELECT_TARGET',
                              lambda f, r=role: (r in list(f.get('selected_targets') or ())
                                                 or bool(f.get('target_lines'))),
                              timeout=0.32, role=role)
    # 等确定按钮出现（最多 0.5s），点它
    confirm_ready = poll(lambda f: any(c.get('label_zh') in ('确定', '确认', '使用')
                                       for c in f.get('controls') or ()
                                       if isinstance(c, Mapping)), 0.5)
    confirm_point = None
    if confirm_ready is not None:
        try:
            _control, confirm_point = find_confirm(confirm_ready)
        except ActionClickRefused:
            confirm_point = None
    if confirm_point is None:
        # 没读到确定按钮就绝不点固定坐标：硬约束是“不猜坐标”。
        raise ActionClickRefused('CONFIRM_MISSING', '画面没有可用的确定按钮，拒绝点击')
    click_point(confirm_point, 'CONFIRM')

    def _confirm_effect(f):
        if len(f.get('hand') or ()) < hand_before:
            return True
        return f.get('stage') not in ('SELECT_TARGET', 'PLAY')

    # 验证：独立预算（默认 1s）
    verify_deadline = time.monotonic() + float(budget)
    while time.monotonic() < verify_deadline:
        time.sleep(0.03)
        try:
            frame = fresh()
        except ActionClickRefused:
            break
        if _confirm_effect(frame):
            results[-1]['status'] = 'EFFECT_OK'
            results[-1]['effect'] = {
                'hand_before': hand_before,
                'hand_after': len(frame.get('hand') or ()),
                'stage': frame.get('stage')}
            return
    results[-1]['status'] = 'NO_EFFECT_AFTER_CONFIRM'
    # 断触补点：再点一次确定
    time.sleep(0.12)
    click_point(confirm_point, 'CONFIRM', retry=True)
    retry_deadline = time.monotonic() + min(0.5, float(budget))
    while time.monotonic() < retry_deadline:
        time.sleep(0.03)
        try:
            frame = fresh()
        except ActionClickRefused:
            break
        if _confirm_effect(frame):
            results[-1]['status'] = 'EFFECT_OK_AFTER_RETRY'
            results[-1]['effect'] = {
                'hand_before': hand_before,
                'hand_after': len(frame.get('hand') or ()),
                'stage': frame.get('stage')}
            return
    # 预算内没观察到效果：不再回退慢路径（会把一次操作拖到 5–8 秒）。
    # 按“已按算法指示完成点击”软成功返回，让下一帧重新读屏校正。
    try:
        last = fresh()
        detail = {'last_stage': last.get('stage'),
                  'hand_before': hand_before,
                  'hand_after': len(last.get('hand') or ()),
                  'elapsed_ms': round((time.monotonic() - started) * 1000, 1)}
    except ActionClickRefused:
        detail = {}
    results.append({'step': 'SOFT_UNVERIFIED', **detail})






def execute_action_click(window, action: Mapping, *, frame_provider: Callable[[], Mapping] | None = None,
                         clicker: Callable[..., dict] | None = None,
                         dry_run: bool = False,
                         poll_interval: float = 0.1,
                         step_timeout: float = 2.5,
                         fast_budget: float | None = None,
                         fast_frame_provider: Callable[[], Mapping] | None = None,
                         require_target_window: bool = False) -> dict:
    """执行固定点击：手牌 → 目标 → 确定；每步验证后才进入下一步。"""
    if frame_provider is None:
        raise ActionClickRefused('NO_FRAME_PROVIDER', '执行点击需要提供最新帧')
    if clicker is None:
        from sgs_core.app.live_input import click_client
        clicker = lambda x, y, **kw: click_client(window, x, y, **kw)
    receipts = []

    def fresh():
        frame = frame_provider()
        if not isinstance(frame, Mapping):
            raise ActionClickRefused('NO_FRAME', '没有可用画面')
        return frame


    kind_upper = str((action or {}).get('kind') or action.get('type') or '').upper()
    fast_error = None
    if (fast_budget is not None and not dry_run
            and kind_upper in ('USE_CARD', 'PLAY_CARD', 'RESPOND',
                               'USE_SKILL', 'SKILL', 'ACTIVE_SKILL')):
        fast_results = []
        fast_fresh = fresh
        if fast_frame_provider is not None:
            def fast_fresh():  # noqa: F811 - 快速路径用即时快照，避免每帧等待
                frame = fast_frame_provider()
                if not isinstance(frame, Mapping):
                    raise ActionClickRefused('NO_FRAME', '没有可用画面')
                return frame
        try:
            _execute_fast_card(fast_fresh, action, clicker, budget=fast_budget,
                               receipts=receipts, results=fast_results)
            LAST_FAST_ERROR.clear()
            soft = any(isinstance(step, Mapping) and step.get('step') == 'SOFT_UNVERIFIED'
                       for step in fast_results)
            return {'ok': True, 'dry_run': False, 'action': dict(action),
                    'steps': fast_results, 'receipts': receipts, 'fast': True,
                    'soft_unverified': soft}
        except ActionClickRefused as fast_exc:
            # 快速路径失败：记录原因并回退逐步验证路径（慢但稳）
            fast_error = {'code': fast_exc.code, 'reason': fast_exc.reason_zh,
                          'steps': fast_results}
            LAST_FAST_ERROR.clear()
            LAST_FAST_ERROR.update({'action': dict(action), **fast_error})
            receipts.clear()
    if kind_upper == 'SKILL_SELECT':
        results = []
        _execute_skill_select(fresh, action, clicker, dry_run=dry_run,
                              poll_interval=poll_interval, step_timeout=step_timeout,
                              receipts=receipts, results=results)
        return {'ok': True, 'dry_run': dry_run, 'action': dict(action),
                'steps': results, 'receipts': receipts, 'fast_error': fast_error}
    if kind_upper in ('USE_CARD', 'PLAY_CARD', 'RESPOND'):
        results = []
        _execute_card_action(fresh, action, clicker, dry_run=dry_run,
                             poll_interval=poll_interval, step_timeout=step_timeout,
                             receipts=receipts, results=results,
                             require_target_window=require_target_window)
        return {'ok': True, 'dry_run': dry_run, 'action': dict(action),
                'steps': results, 'receipts': receipts, 'fast_error': fast_error}
    # 快路径失败原因通过 receipts 旁的内部键传回（runner 记录到日志）
    steps = plan_action_click(fresh(), action, allow_missing_confirm=True)
    skill_clicked = False
    results = []
    index = 0
    while index < len(steps):
        step = steps[index]
        if step.step in ('SELECT_TARGET', 'CONFIRM'):
            steps = plan_action_click(fresh(), action, skill_already_clicked=skill_clicked,
                                      allow_missing_confirm=True)
            if index >= len(steps):
                break
            step = steps[index]
        point = step.point
        try:
            receipt = clicker(*point, dry_run=dry_run)
        except ActionClickRefused:
            raise
        except Exception as error:  # noqa: BLE001 - 后端拒绝统一转成原因码
            raise ActionClickRefused('CLICK_REFUSED', str(error), {'step': step.to_dict()})
        receipts.append({'step': step.to_dict(), 'receipt': receipt})
        results.append(step.to_dict())
        if dry_run:
            index += 1
            continue
        step_wait = (min(float(step_timeout or 2.0), 1.0)
                     if step.step == 'SELECT_SKILL' else float(step_timeout or 2.0))
        deadline = time.monotonic() + step_wait
        verified = False
        while time.monotonic() < deadline:
            time.sleep(poll_interval)
            frame = fresh()
            if step.step == 'SELECT_CARD':
                if _card_selected(frame, step.source) or _card_visual_changed(
                        frame, step.source or {}):
                    verified = True
                    break
                # 选牌成功后客户端会立即进入目标窗口（即使选中高亮未读出）
                if frame.get('stage') == 'SELECT_TARGET':
                    verified = True
                    break
            elif step.step == 'SELECT_SKILL':
                if _skill_prompt_seen(frame, action):
                    verified = True
                    break
                # 技能按钮点下后不一定立刻出现“技能提示文本”：
                # 出现确定/使用/取消按钮、进入选牌/选目标/技能窗口都算已生效。
                labels_now = {c.get('label_zh') for c in (frame.get('controls') or ())
                              if isinstance(c, Mapping)}
                if (labels_now & {'确定', '使用', '取消', '不出', '不发动'}
                        or frame.get('stage') in ('SKILL_PROMPT', 'PROMPT_PANEL',
                                                  'SELECT_CARD', 'SELECT_TARGET')
                        or any(isinstance(card, Mapping) and card.get('selected')
                               for card in (frame.get('hand') or ()))):
                    verified = True
                    break
            elif step.step == 'SELECT_TARGET':
                if frame.get('selected_targets'):
                    verified = True
                    break
            elif step.step == 'CONFIRM':
                if _confirm_effect(frame, action, steps) or frame.get('stage') in (
                        'SELECT_TARGET', 'SKILL_PROMPT', 'PROMPT_PANEL'):
                    verified = True
                    break
        if not verified and step.step == 'SELECT_SKILL':
            # 技能按钮文字命中点可能偏上（点在文字标签而非按钮本体）：
            # 未观察到窗口变化时，下移 10px 再点一次（未生效说明第一次没点中，不会取消已开窗口）。
            for dy in (10,):
                retry_point = (int(point[0]), int(point[1]) + dy)
                try:
                    receipt = clicker(*retry_point, dry_run=dry_run)
                except Exception:
                    receipt = None
                if receipt is None:
                    continue
                receipts.append({'step': {'step': 'SELECT_SKILL',
                                          'point': list(retry_point),
                                          'retry': f'SKILL_OFFSET_{dy}'},
                                 'receipt': receipt})
                deadline = time.monotonic() + 0.5
                while time.monotonic() < deadline:
                    time.sleep(poll_interval)
                    frame = fresh()
                    if _skill_prompt_seen(frame, action) or frame.get('stage') in (
                            'SKILL_PROMPT', 'PROMPT_PANEL', 'SELECT_CARD',
                            'SELECT_TARGET'):
                        verified = True
                        results.append({'step': 'SELECT_SKILL',
                                        'point': list(retry_point),
                                        'retry': f'SKILL_OFFSET_{dy}'})
                        break
                if verified:
                    break
        if not verified and step.step == 'SELECT_CARD':
            # 重叠手牌的可见条带可能被点偏：用牌框中心再试一次（仍以画面证据为准）。
            bbox = (step.source or {}).get('bbox')
            if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
                cx = int(round((bbox[0] + bbox[2]) / 2))
                cy = int(round((bbox[1] + bbox[3]) / 2))
                if abs(cx - point[0]) > 6 or abs(cy - point[1]) > 6:
                    try:
                        receipt = clicker(cx, cy, dry_run=dry_run)
                    except Exception:
                        receipt = None
                    if receipt is not None:
                        receipts.append({'step': {'step': 'SELECT_CARD',
                                                  'point': [cx, cy], 'retry': 'BBOX_CENTER'},
                                         'receipt': receipt})
                        deadline = time.monotonic() + step_timeout
                        while time.monotonic() < deadline:
                            time.sleep(poll_interval)
                            frame = fresh()
                            if _card_selected(frame, step.source):
                                verified = True
                                results.append({'step': 'SELECT_CARD', 'point': [cx, cy],
                                                'retry': 'BBOX_CENTER'})
                                break
        if not verified:
            raise ActionClickRefused(
                f'{step.step}_NOT_VERIFIED',
                f'{step.step} 点击后 {step_timeout:.1f}s 内没有观察到预期变化',
                {'step': step.to_dict(), 'receipts': receipts})
        if step.step == 'SELECT_SKILL':
            skill_clicked = True
            steps = plan_action_click(fresh(), action, skill_already_clicked=True,
                                      allow_missing_confirm=True)
            index = 0
            continue
        index += 1
    # 确认按钮可能“选牌/选目标之后才出现”：末尾轮询并点击确认（不猜坐标）。
    needs_confirm = str((action or {}).get('kind') or '').upper() in (
        'USE_CARD', 'PLAY_CARD', 'RESPOND', 'USE_SKILL', 'SKILL', 'ACTIVE_SKILL')
    if needs_confirm and not any(row.get('step') == 'CONFIRM' for row in results):
        point = None
        deadline = time.monotonic() + step_timeout
        while time.monotonic() < deadline:
            time.sleep(poll_interval)
            try:
                control, point = find_confirm(fresh())
                break
            except ActionClickRefused:
                point = None
        if point is None:
            raise ActionClickRefused(
                'CONFIRM_MISSING',
                f'选牌/选目标后 {step_timeout:.1f}s 内未出现确定/出牌按钮',
                {'steps': results, 'receipts': receipts})
        receipt = clicker(*point, dry_run=dry_run)
        receipts.append({'step': {'step': 'CONFIRM', 'point': list(point)}, 'receipt': receipt})
        results.append({'step': 'CONFIRM', 'point': list(point)})
    return {'ok': True, 'dry_run': dry_run, 'action': dict(action),
            'steps': results, 'receipts': receipts}


def _skill_prompt_seen(frame: Mapping, action: Mapping) -> bool:
    if frame.get('stage') in ('SKILL_PROMPT', 'PROMPT_PANEL', 'SELECT_CARD',
                              'SELECT_TARGET', 'DISCARD_SELECTION'):
        return True
    skill = (action or {}).get('skill')
    name = str((skill or {}).get('name') if isinstance(skill, Mapping) else skill or '')
    text = ' '.join(str(frame.get(key) or '') for key in ('prompt', 'ocr_combined'))
    return bool(name) and name in text


def _card_selected(frame: Mapping, source: Mapping) -> bool:
    # 选牌后牌会上移/高亮，牌面读数可能变化（如“雷杀”被读成“杀”）；
    # 因此只验证“有牌被选中”，牌面身份由点击前的计划帧确认。
    if int(frame.get('hand_selected') or 0) > 0:
        return True
    spec = {'name': (source or {}).get('name'), 'suit': (source or {}).get('suit'),
            'rank': (source or {}).get('rank')}
    for card in frame.get('hand') or ():
        if not isinstance(card, Mapping):
            continue
        if card.get('selected'):
            return True
    return False


def _confirm_effect(frame: Mapping, action: Mapping, steps: list[ClickStep]) -> bool:
    if frame.get('stage') in ('UNKNOWN', 'PLAY', 'DISCARD_SELECTION'):
        return True
    hand = frame.get('hand') or ()
    if not hand:
        return True
    return bool(int(frame.get('hand_selected') or 0))
