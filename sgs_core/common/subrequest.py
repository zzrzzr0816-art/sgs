"""此刻界面在等玩家做什么：结构化子请求 + 可直接喂 ltk 的输入包。

设计约束（重要）：
* 游戏日志由新月 ltk 模拟器产出；本模块只做“辅助确认与补正”。因此这里
  只描述**画面已确认的**请求与选项，不推测引擎内部状态、不替玩家决策。
* 每个选项都必须带画面证据（控件中心/牌 bbox/头像锚点/提示文字 OCR），
  没有证据就不给选项，无法判断时输出 ``kind='NONE'`` + ``reason``。
* ``input``（输入包）只在“选择已出现在画面上”时给出：选中的牌、选中的
  目标、选中的技能、点亮的按钮。它表示“若此刻按确定，将提交什么”，
  由 ltk 侧 ``submit_input`` 消费，格式与 ``ltk引擎/service.lua`` 一致：
  ``card``/``skill``/``choice``/``button``/``cancel``。

对外接口：
    frame['subrequest'] = build_subrequest(frame, image=None)
    feed_line(subrequest, frame) -> dict | None   # shadow --subrequest-file 行
"""
from __future__ import annotations

import re

SCHEMA_VERSION = 'screen-subrequest/1.0'
KINDS = ('SELECT_CARD', 'SELECT_TARGET', 'RESPONSE_CARD', 'SKILL_PROMPT',
         'CHOICE', 'CONFIRM', 'BUTTONS', 'NONE')
# 非对局界面（不是 ltk 子请求）。
IDLE_STAGES = {'HUMAN_ROOM': '房间界面', 'SELECT_GENERAL': '选将界面',
               'MATCH_RESULT': '对局结算', 'DEAD_SPECTATING': '阵亡观战'}
# 提示词到请求类型的判定词表（只认明确界面用语，不做语义猜测）。
_TARGET_WORDS = ('选目标', '选择目标', '请选目标', '选择一名', '选一名',
                 '选择角色', '选择目标角色', '请选择目标', '目标一')
_CARD_WORDS = ('选择一张', '请选择一张', '选一张', '弃一张', '弃1张', '弃牌',
               '选择牌', '请选择牌', '请弃牌', '选择一张牌',
               '选择1张', '请选择1张', '选1张', '弃2张', '弃3张')
# “请选择1张牌 / 弃1张 / 选择2张”这类带数字的选牌请求（技能支付、火攻弃牌）。
_CARD_REQUEST_RE = re.compile(r'(选|弃|选择|弃置).{0,3}[0-9一二三四五六七八九十]+张')
_SKILL_WORDS = ('发动', '是否使用技能', '是否发动', '视为', '当作', '转化为', '当成')
_RESPONSE_WORDS = ('请出', '打出', '请使用', '响应', '需要一张', '需要一张【',
                   '无懈', '是否无懈', '即将生效')
_CONFIRM_WORDS = ('是否', '即将生效', '确认', '确定要', '要使用')
# 按钮 → ltk button 值的保守映射（ltk 侧 queue_reply 原样回灌 value）。
BUTTON_VALUES = {'确定': 'OK', '确认': 'OK', '取消': 'Cancel',
                 '结束出牌': 'End', '保留手牌': 'Keep', '更换手牌': 'Change',
                 '不发动': 'Cancel'}
# 牌名 → 是否作为“响应/使用”牌；用于把选中手牌归到响应请求。
_RESPONSE_SHORT = {'杀', '闪', '桃', '酒', '无懈可击', '火杀', '雷杀'}


def _prompt_texts(frame):
    texts = []
    for source in (frame.get('prompt_text'), frame.get('prompt'),
                   (frame.get('ocr_extra') or {}).get('play_prompt'),
                   (frame.get('ocr_extra') or {}).get('center_prompt'),
                   (frame.get('ocr_extra') or {}).get('center_title')):
        if isinstance(source, str) and source.strip() and source not in texts:
            texts.append(source.strip())
    return texts


def _prompt_join(frame):
    return ' '.join(_prompt_texts(frame))


def _controls(frame):
    rows = []
    for control in frame.get('controls') or ():
        label = (control.get('label_zh') or '').strip()
        if not label:
            continue
        rows.append({'id': control.get('id'), 'label': label,
                     'center': list(control.get('center') or ()),
                     'enabled': control.get('enabled'),
                     'score': control.get('score'),
                     'source': control.get('source') or 'TEMPLATE'})
    return rows


def _commit_affordance(frame, buttons):
    """画面是否给出可提交入口（确定/取消/结束出牌等）。

    仅有“某张牌被选中”不足以说明玩家已决定提交：选牌过程中用户会来回改，
    因此输入包必须同时看到提交/取消入口，才把它当作一次可喂的选择。
    """
    if buttons:
        return True
    return any((row.get('label') or '') in
               ('确定', '确认', '取消', '结束出牌', '不发动')
               for row in frame.get('controls') or ())


def _buttons(frame):
    return [row for row in _controls(frame)
            if row['label'] in BUTTON_VALUES]


def _confirmed_hand(frame):
    """只把识别状态 RECOGNIZED 的手牌当选项；未识别的牌不给名字。"""
    cards = []
    for index, card in enumerate(frame.get('hand') or ()):
        if card.get('status') != 'RECOGNIZED' or not card.get('name'):
            continue
        cards.append({'name': card['name'], 'suit': card.get('suit'),
                      'number': card.get('rank'), 'rank': card.get('rank'),
                      'left': card.get('left'), 'top': card.get('top'),
                      'selected': bool(card.get('selected') or card.get('raised')),
                      'bbox': card.get('bbox'),
                      'index': index,
                      'world_candidates': list(card.get('world_candidates') or ())})
    return cards


def _selected_cards(cards):
    return [card for card in cards if card['selected']]


def _seat_numbers(frame):
    """座位号：以 own_seat 为基准；缺失时退回固定 2v2 方位约定。"""
    own = frame.get('own_seat')
    if isinstance(own, int) and 1 <= own <= 4:
        return {'SELF': own, 'RIGHT': own % 4 + 1,
                'TOP': (own + 1) % 4 + 1, 'LEFT': (own + 2) % 4 + 1}
    return {'SELF': 1, 'RIGHT': 2, 'TOP': 3, 'LEFT': 4}


def _target_options(frame):
    seats = _seat_numbers(frame)
    board = frame.get('board') or {}
    options = []
    for role in ('TOP', 'LEFT', 'RIGHT', 'SELF'):
        row = board.get(role) or {}
        center = row.get('target')
        if not (isinstance(center, list) and len(center) == 2):
            continue
        if row.get('alive') is False:
            continue
        # 自己是否可作目标取决于牌（桃/酒/无中生有等），画面不判断，交给规则层过滤。
        options.append({'target': seats[role], 'role': role,
                        'relationship': row.get('relationship'),
                        'general': row.get('general_name'),
                        'center': list(center),
                        'evidence': {'kind': 'PORTRAIT_ANCHOR',
                                     'frame': frame.get('number')}})
    return options


def _visual_targets(frame, image=None):
    """目标线/头像高亮 → 已选目标座位（没有证据返回空）。

    worker 每帧已经把指向线/头像描边算进 ``frame['target_signals']``；这里优先
    复用，避免在 subrequest 里再跑一遍完整检测（实机 ~70ms/帧）。
    """
    seats = _seat_numbers(frame)
    board = frame.get('board') or {}
    found = []
    for role in frame.get('selected_targets') or ():
        if role in seats:
            found.append(seats[role])
    signals = frame.get('target_signals')
    if not isinstance(signals, dict) and image is not None:
        try:
            from sgs_core.vision.target_line import read_target_signals
            signals = read_target_signals(image)
        except Exception:
            signals = {'lines': [], 'rings': []}
    if isinstance(signals, dict):
        centers = {}
        for role, row in board.items():
            point = (row or {}).get('target')
            if isinstance(point, list) and len(point) == 2:
                centers[role] = point
        card_points = []
        for card in frame.get('public_cards') or ():
            center = card.get('center')
            if isinstance(center, list) and len(center) == 2:
                card_points.append(center)
        for card in _selected_cards(_confirmed_hand(frame)):
            if isinstance(card.get('left'), (int, float)) and isinstance(card.get('top'), (int, float)):
                card_points.append([card['left'] + 25, card['top'] + 30])
        for signal in signals.get('rings') or ():
            seat = signal.get('seat')
            if seat in seats:
                found.append(seats[seat])
        for line in signals.get('lines') or ():
            ends = (line.get('from'), line.get('to'))
            if not all(isinstance(point, (list, tuple)) and len(point) == 2
                       for point in ends):
                continue
            near_card = any(((end[0] - point[0]) ** 2 + (end[1] - point[1]) ** 2) ** .5 <= 150
                            for end in ends for point in card_points)
            if not near_card:
                continue
            for end in ends:
                for role, point in centers.items():
                    if role == 'SELF':
                        continue
                    if ((end[0] - point[0]) ** 2 + (end[1] - point[1]) ** 2) ** .5 <= 95:
                        found.append(seats[role])
    unique = []
    for seat in found:
        if seat not in unique:
            unique.append(seat)
    return unique


def _skill_name(frame):
    prompt = frame.get('skill_prompt') or {}
    name = prompt.get('name') if isinstance(prompt, dict) else None
    status = prompt.get('status') if isinstance(prompt, dict) else None
    if name:
        return name, status or 'CANDIDATE', 'SKILL_BADGE'
    window = frame.get('skill_window') or {}
    skill = window.get('skill') if isinstance(window, dict) else None
    if skill:
        return skill, 'CANDIDATE', 'SKILL_WINDOW'
    return None, None, None


def _card_descriptor(card):
    """ltk 侧 card_matches_spec 认的牌描述：name + suit(spade/club/heart/diamond)
    + number(1~13，A=1)。"""
    return {'name': card.get('name'), 'suit': card.get('suit'),
            'number': card.get('number', card.get('rank'))}


def _evidence(frame, prompt, extra=None):
    evidence = {'frame': frame.get('number'),
                'sha256': frame.get('source_sha256'),
                'stage': frame.get('stage'),
                'prompt': prompt,
                'source': 'SCREEN'}
    if extra:
        evidence.update(extra)
    return evidence


def _base(kind, *, options=None, selected=None, evidence, confidence,
          reason=None, input_package=None):
    return {'schema_version': SCHEMA_VERSION,
            'kind': kind,
            'prompt_text': evidence.get('prompt') or '',
            'options': options or [],
            'selected': selected or [],
            'evidence': evidence,
            'confidence': round(float(confidence), 3),
            'source': 'SCREEN',
            'reason': reason,
            'input': input_package}


def _none(frame, prompt, reason, confidence=0.0):
    return _base('NONE', evidence=_evidence(frame, prompt), confidence=confidence,
                 reason=reason)


def _input_card(cards, targets):
    if not cards:
        return None
    first = _card_descriptor(cards[0])
    payload = {'reply': 'card', 'card': first,
               'targets': list(targets or ()), 'evidence_frame': None}
    if len(cards) > 1:
        payload['cards'] = [_card_descriptor(card) for card in cards]
    return payload


def _input_skill(skill, cards, targets):
    if not skill:
        return None
    payload = {'reply': 'skill', 'skill': skill,
               'cards': [_card_descriptor(card) for card in cards],
               'targets': list(targets or ()), 'evidence_frame': None}
    return payload


def _response_cards(frame):
    requested = [name for name in (frame.get('requested_response') or ()) if name]
    prompt = _prompt_join(frame)
    if not requested:
        if any(word in prompt for word in ('无懈',)):
            requested = ['无懈可击']
        elif any(word in prompt for word in _RESPONSE_WORDS):
            requested = [name for name in _RESPONSE_SHORT if name in prompt]
    return requested


def _request_kind(frame):
    """按“界面证据优先级”判定请求类型；顺序即优先级。"""
    stage = frame.get('stage') or 'UNKNOWN'
    if stage in IDLE_STAGES:
        return 'NONE', IDLE_STAGES[stage] + '：不是对局内输入请求'
    prompt = _prompt_join(frame)
    controls = _controls(frame)
    buttons = _buttons(frame)
    selected = _selected_cards(_confirmed_hand(frame))
    requested = _response_cards(frame)
    skill, skill_status, _skill_source = _skill_name(frame)
    selected_targets = _visual_targets(frame)
    if stage == 'MULLIGAN' or any(row['label'] in ('保留手牌', '更换手牌')
                                  for row in controls):
        return 'BUTTONS', '换牌按钮：保留手牌/更换手牌'
    if requested:
        return 'RESPONSE_CARD', '画面要求响应牌：%s' % '、'.join(requested)
    if (stage == 'DISCARD_SELECTION'
            or any(word in prompt for word in _CARD_WORDS)
            or _CARD_REQUEST_RE.search(prompt)):
        return 'SELECT_CARD', '选牌/弃牌请求'
    if (stage == 'SKILL_PROMPT' and not skill
            and (selected or not prompt)):
        # 技能支付/火攻确认的“选1张牌”阶段：只看到选牌，没有技能名。
        return 'SELECT_CARD', '技能支付/确认选牌（未见技能名）'
    if stage == 'SKILL_PROMPT' and (
            skill or any(word in prompt for word in _SKILL_WORDS)):
        return 'SKILL_PROMPT', '技能/转化提示'
    if stage == 'SKILL_PROMPT' and not skill and (selected or not prompt):
        return 'SELECT_CARD', '技能支付/确认选牌（未见技能名）'
    if (stage == 'SELECT_TARGET' or any(word in prompt for word in _TARGET_WORDS)
            or ('目标' in prompt and ('选' in prompt or '弃掉目标' in prompt))):
        return 'SELECT_TARGET', '选择目标请求'
    if skill or stage == 'SKILL_PROMPT' or any(word in prompt for word in _SKILL_WORDS):
        return 'SKILL_PROMPT', '技能/转化提示'
    if stage == 'CARD_PICK' or any(word in prompt for word in ('明牌', '五谷', '亮出')):
        return 'SELECT_CARD', '明牌/五谷选牌请求'
    if stage == 'PLAY' and frame.get('self_turn') and _confirmed_hand(frame) and not (
            any(word in prompt for word in ('是否', '确认'))):
        # 自身出牌阶段（AskForUseCard 窗口）：手牌/技能/结束出牌都是可选项。
        return 'CHOICE', '自身出牌阶段：手牌/技能/结束出牌可见'
    if buttons:
        if any(word in prompt for word in _CONFIRM_WORDS):
            return 'CONFIRM', '确认面板：%s' % prompt
        return 'BUTTONS', '按钮面板：%s' % '、'.join(row['label'] for row in buttons)
    return 'NONE', '画面没有可确认的输入请求证据'


def build_subrequest(frame, image=None):
    """把一帧画面帧转成 subrequest。纯函数：只读 frame/image，不改 frame。"""
    stage = frame.get('stage') or 'UNKNOWN'
    kind, reason = _request_kind(frame)
    prompt = _prompt_join(frame)
    if kind == 'NONE':
        return _none(frame, prompt, reason)
    controls = _controls(frame)
    buttons = _buttons(frame)
    hand = _confirmed_hand(frame)
    selected = _selected_cards(hand)
    seats = _seat_numbers(frame)
    targets_selected = _visual_targets(frame, image)
    target_options = _target_options(frame)
    if kind == 'BUTTONS':
        labels = [row['label'] for row in controls]
        options = [{'button': row['label'], 'center': row['center'],
                    'enabled': row['enabled'], 'evidence': {'kind': 'CONTROL',
                                                            'id': row.get('id')}}
                   for row in controls]
        if not options:
            return _none(frame, prompt, '按钮面板但未读到按钮标签')
        return _base('BUTTONS', options=options,
                     evidence=_evidence(frame, prompt, {'controls': labels}),
                     confidence=0.85 if buttons else 0.6, reason=reason)
    if kind == 'RESPONSE_CARD':
        requested = _response_cards(frame)
        candidates = [card for card in hand
                      if not requested or card['name'] in requested]
        chosen = [card for card in candidates if card['selected']] or selected
        chosen = [card for card in chosen if card in candidates]
        options = [{'card': _card_descriptor(card), 'selected': card['selected'],
                    'left': card.get('left'), 'evidence': {'kind': 'HAND_CARD',
                                                           'frame': frame.get('number')}}
                   for card in candidates]
        if not options:
            return _none(frame, prompt, '要求响应但手牌里没有可确认的响应牌',
                         confidence=0.2)
        package = None
        # 响应牌：提示点名的牌被选中（强证据）；否则要看到提交按钮才算已决定。
        named_match = chosen and any(card['name'] in requested for card in chosen)
        commit = _commit_affordance(frame, buttons)
        if chosen and (named_match or commit):
            package = _input_card(chosen, [])
            package['evidence_frame'] = frame.get('number')
            # 没有提交/取消按钮时，只能说明“当前高亮了这张牌”，玩家仍可能取消：
            # 标 tentative，消费方按引擎是否真的在等这个请求决定是否喂。
            package['tentative'] = not commit
        return _base('RESPONSE_CARD', options=options,
                     selected=[_card_descriptor(card) for card in chosen],
                     evidence=_evidence(frame, prompt,
                                        {'requested': requested,
                                         'buttons': [row['label'] for row in buttons]}),
                     confidence=0.9 if chosen else 0.7, reason=reason,
                     input_package=package)
    if kind == 'SELECT_CARD':
        need = frame.get('discard_count')
        if not isinstance(need, int):
            need = None
        chosen = [card for card in selected]
        options = [{'card': _card_descriptor(card), 'selected': card['selected'],
                    'left': card.get('left'), 'evidence': {'kind': 'HAND_CARD',
                                                           'frame': frame.get('number')}}
                   for card in hand]
        pool = frame.get('public_cards') or ()
        for card in pool:
            if not card.get('name'):
                continue
            options.append({'card': _card_descriptor({'name': card['name'],
                                                     'suit': card.get('suit'),
                                                     'number': card.get('rank')}),
                            'selected': bool(card.get('selected')),
                            'center': list(card.get('center') or ()),
                            'evidence': {'kind': 'PUBLIC_CARD',
                                         'frame': frame.get('number')}})
        if not options:
            return _none(frame, prompt, '选牌请求但手牌/亮牌都没有可确认的牌',
                         confidence=0.2)
        package = None
        # 只有“选中数正好等于请求张数”且画面有提交按钮时，才给输入包；
        # 多选/少选都是未完成的界面状态，不能当成一次可提交的选择。
        committed = bool(chosen) and (
            len(chosen) == need if need is not None else len(chosen) == 1)
        # 张数正好等于请求张数已是强证据；张数未知时必须看到提交按钮。
        # 技能支付/火攻亮牌的“选1张牌”即使有确定按钮，玩家也常来回改选，
        # 这里不把当前高亮当成已提交（避免误喂），只给选项。
        strong = bool(need is not None and committed)
        if (committed and (strong or _commit_affordance(frame, buttons))
                and not (need is None and stage == 'SKILL_PROMPT')):
            package = _input_card(chosen, [])
            if package is not None:
                package['evidence_frame'] = frame.get('number')
                package['tentative'] = False
        selected_list = [_card_descriptor(card) for card in chosen]
        return _base('SELECT_CARD', options=options, selected=selected_list,
                     evidence=_evidence(frame, prompt, {'discard_count': need}),
                     confidence=0.9 if chosen else 0.7, reason=reason,
                     input_package=package)
    if kind == 'SELECT_TARGET':
        chosen_seats = targets_selected
        options = [{'target': row['target'], 'role': row['role'],
                    'general': row.get('general'), 'center': row['center'],
                    'selected': row['target'] in chosen_seats,
                    'evidence': row['evidence']}
                   for row in target_options]
        if not options:
            return _none(frame, prompt, '选目标请求但头像锚点未确认', confidence=0.2)
        card = None
        for candidate in frame.get('public_cards') or ():
            if candidate.get('name'):
                card = {'name': candidate['name'], 'suit': candidate.get('suit'),
                        'number': candidate.get('rank')}
                break
        if card is None and selected:
            card = _card_descriptor(selected[0])
        package = None
        if card is not None and chosen_seats:
            package = {'reply': 'card', 'card': card,
                       'targets': list(chosen_seats),
                       'evidence_frame': frame.get('number')}
        return _base('SELECT_TARGET', options=options,
                     selected=[{'target': seat} for seat in chosen_seats],
                     evidence=_evidence(frame, prompt,
                                        {'target_anchors': len(target_options)}),
                     confidence=0.85 if chosen_seats else 0.7, reason=reason,
                     input_package=package)
    if kind == 'SKILL_PROMPT':
        skill, skill_status, skill_source = _skill_name(frame)
        chosen_cards = selected
        options = []
        if skill:
            options.append({'skill': skill, 'status': skill_status,
                            'source': skill_source,
                            'evidence': {'kind': 'SKILL_BADGE',
                                         'frame': frame.get('number')}})
        for row in buttons:
            options.append({'button': row['label'], 'center': row['center'],
                            'evidence': {'kind': 'CONTROL', 'id': row.get('id')}})
        if not options:
            return _none(frame, prompt, '技能提示但没有可确认技能名/按钮',
                         confidence=0.2)
        package = None
        if skill and (skill_status == 'CONFIRMED' or skill in prompt):
            package = _input_skill(skill, chosen_cards, targets_selected)
            package['evidence_frame'] = frame.get('number')
        return _base('SKILL_PROMPT', options=options,
                     selected=[_card_descriptor(card) for card in chosen_cards],
                     evidence=_evidence(frame, prompt,
                                        {'skill': skill, 'skill_status': skill_status,
                                         'buttons': [row['label'] for row in buttons]}),
                     confidence=0.8 if skill else 0.6, reason=reason,
                     input_package=package)
    if kind == 'CONFIRM':
        options = [{'button': row['label'], 'center': row['center'],
                    'enabled': row['enabled'],
                    'evidence': {'kind': 'CONTROL', 'id': row.get('id')}}
                   for row in buttons]
        return _base('CONFIRM', options=options, evidence=_evidence(frame, prompt),
                     confidence=0.8, reason=reason)
    # CHOICE：自身出牌阶段，可选项=手牌+结束出牌/按钮。选中一张牌时给 card 包。
    chosen_cards = selected
    options = [{'card': _card_descriptor(card), 'selected': card['selected'],
                'left': card.get('left'),
                'evidence': {'kind': 'HAND_CARD', 'frame': frame.get('number')}}
               for card in hand]
    options.extend({'button': row['label'], 'center': row['center'],
                    'enabled': row['enabled'],
                    'evidence': {'kind': 'CONTROL', 'id': row.get('id')}}
                   for row in buttons)
    package = None
    if len(chosen_cards) == 1 and _commit_affordance(frame, buttons):
        # 出牌阶段同时高亮多张牌通常是“待选/可弃”状态，不是已确定的出牌。
        package = _input_card(chosen_cards, targets_selected)
        package['evidence_frame'] = frame.get('number')
    return _base('CHOICE', options=options,
                 selected=[_card_descriptor(card) for card in chosen_cards],
                 evidence=_evidence(frame, prompt,
                                    {'self_turn': bool(frame.get('self_turn')),
                                     'hand_count': len(hand)}),
                 confidence=0.75, reason=reason, input_package=package)


def build_panel_subrequest(report):
    """recognition.py 的轻量路径：只有阶段/提示/控件，没有手牌与头像。

    作为“未接线时也有 frame['subrequest']”的兜底；完整版（含手牌/目标/技能
    证据）由 worker 在读完手牌/board 后调用 build_subrequest(frame) 得到。
    """
    stage = report.get('stage') or 'UNKNOWN'
    prompt = report.get('prompt_text') or ''
    controls = [{'id': row.get('id'), 'label_zh': row.get('label_zh'),
                 'center': row.get('center')} for row in (report.get('controls') or ())]
    pseudo = {'stage': stage, 'controls': controls, 'prompt_text': prompt,
              'number': None, 'source_sha256': report.get('source_sha256'),
              'size': report.get('size')}
    if stage in ('SELECT_TARGET', 'SELECT_CARD', 'SKILL_PROMPT', 'PROMPT_PANEL'):
        kind, reason = _request_kind(pseudo)
        if kind in ('SELECT_TARGET', 'SELECT_CARD', 'SKILL_PROMPT'):
            options = [{'button': row['label_zh'], 'center': row.get('center'),
                        'evidence': {'kind': 'CONTROL', 'id': row.get('id')}}
                       for row in (report.get('controls') or ())
                       if row.get('label_zh')]
            return _base(kind, options=options,
                         evidence=_evidence(pseudo, prompt,
                                            {'panel_only': True}),
                         confidence=0.45,
                         reason='仅识别到提示面板（未读手牌/头像）：%s' % reason)
    return _none(pseudo, prompt, '面板级识别：没有完整输入证据')


def feed_line(subrequest, frame=None):
    """shadow --subrequest-file 行：{frame, seat, kind, input}；无输入包返回 None。"""
    if not subrequest or subrequest.get('kind') == 'NONE':
        return None
    package = subrequest.get('input')
    if not package:
        return None
    source = frame or {}
    return {'frame': (subrequest.get('evidence') or {}).get('frame'),
            'seat': source.get('own_seat') or _seat_numbers(source).get('SELF'),
            'kind': subrequest.get('kind'),
            'input': package,
            'confidence': subrequest.get('confidence'),
            'prompt_text': subrequest.get('prompt_text')}
