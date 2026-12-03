"""万象·坎 技能机制。仅本文件负责该卦机制的实现。

只放参数化的执行原语与表达式；武将身份判定留在已审核的程序里。
所有“选择”都在状态变更之前完成，便于探针重放。
"""
from .core import RuleError
from .advanced_mechanisms import choose, resource_add
from .card_models import RANGES

SLASH = ('杀', '火杀', '雷杀')
DAMAGE_TRICKS = ('决斗', '火攻', '南蛮入侵', '万箭齐发')
EQUIP_CATEGORIES = ('武器', '防具', '坐骑（-1）', '坐骑（+1）')
CATEGORY_NAMES = {
    '基本牌': ['杀', '火杀', '雷杀', '闪', '桃', '酒'],
    '锦囊牌': ['万箭齐发', '乐不思蜀', '五谷丰登', '借刀杀人', '兵粮寸断', '决斗',
             '南蛮入侵', '无中生有', '无懈可击', '桃园结义', '火攻', '过河拆桥',
             '铁索连环', '闪电', '顺手牵羊'],
    '装备牌': ['仁王盾', '八卦阵', '白银狮子', '藤甲', '爪黄飞电', '的卢', '绝影',
             '骅骝', '丈八蛇矛', '古锭刀', '寒冰剑', '方天画戟', '朱雀羽扇', '诸葛连弩',
             '贯石斧', '雌雄双股剑', '青釭剑', '青龙偃月刀', '麒麟弓', '大宛', '紫骍', '赤兔'],
}
MARK_XIONGHUO = '暴戾'
MARK_QUE = '雀'


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _state(w, owner, sid):
    return w.players[owner].character.skill_state.setdefault(sid, {})


def _marks(w, pid, name):
    value = w.players[pid].character.marks.get(name, 0)
    return value if isinstance(value, int) else 0


def _in_zone(w, uid, zone):
    try:
        return w.locate(uid)[0] == zone
    except RuleError:
        return False


def _ancestor_use(w, event):
    """最近的实体用牌/打出事件（用于弃牌堆清理与结算结束类触发）。"""
    node = event
    for _ in range(8):
        parent_id = getattr(node, 'parent_event', None)
        if not parent_id:
            return None
        parent = next((e for e in w.events if e.event_id == parent_id), None)
        if parent is None:
            return None
        if parent.event_type in ('CARD_USE', 'CARD_RESPONSE'):
            return parent
        node = parent
    return None


def _turn_events(w):
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START':
            start = index
    return list(w.events)[start:]


def _phase_events(w, phase, owner):
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'PHASE_START' and item.payload.get('phase') == phase \
                and item.source == owner:
            start = index
    return list(w.events)[start:]


# ---------------------------------------------------------------- 严畯 观潮
def guanchao_choose(rt, w, ctx, sid, effect):
    options = [{'mode': 'up'}, {'mode': 'down'}]
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in ('up', 'down'):
        raise RuleError('观潮 requires an enumerated order')
    w.players[ctx['owner']].character.skill_state[sid] = {
        'mode': mode, 'phase': w.phase_state['number'], 'ranks': []}


def guanchao_active(w, ctx, args):
    if not args:
        return False
    state = w.players[args[0]].character.skill_state.get(ctx['skill_id']) or {}
    return state.get('mode') in ('up', 'down') \
        and state.get('phase') == w.phase_state['number']


def guanchao_track(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('phase') != w.phase_state['number']:
        return
    ranks = list(state.get('ranks') or [])
    view = event.payload.get('card_view') or {}
    rank = view.get('rank')
    if isinstance(rank, int):
        ranks.append(rank)
    else:
        ranks.append(None)
    state['ranks'] = ranks
    w.players[owner].character.skill_state[sid] = state
    if len(ranks) < 2 or any(item is None for item in ranks):
        return
    pairs = list(zip(ranks, ranks[1:]))
    if state.get('mode') == 'up':
        ok = all(b > a for a, b in pairs)
    else:
        ok = all(b < a for a, b in pairs)
    if ok:
        w.draw(owner, 1, reason='guanchao')


# ---------------------------------------------------------------- 严畯 逊贤
def xunxian_ready(w, ctx, args):
    owner = ctx['owner']
    event = ctx.get('event')
    if event is None or event.event_type != 'CARD_MOVE':
        return False
    payload = event.payload
    if payload.get('reason') not in ('use_cleanup', 'response_cleanup'):
        return False
    target_zone = payload.get('to') or ()
    if not target_zone or target_zone[0] != 'DISCARD_PILE':
        return False
    if w.turn_state.get('actor') == owner:
        return False
    if payload.get('source_skill') is not None:
        return False
    use = _ancestor_use(w, event)
    if use is None or use.source != owner:
        return False
    if not any(_in_zone(w, uid, 'DISCARD_PILE') for uid in payload.get('cards', [])):
        return False
    own_hand = len(w.cards_in(owner, '手牌'))
    return any(pid != owner and w.players[pid].alive
               and len(w.cards_in(pid, '手牌')) > own_hand for pid in w.players)


def xunxian_give(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    cards = [uid for uid in event.payload.get('cards', [])
             if _in_zone(w, uid, 'DISCARD_PILE')]
    if len(cards) > 1:
        answer = choose(w, ctx, sid, 'select_cards', candidates=cards,
                        min=0, max=len(cards))
        picked = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(picked, list) or not set(picked) <= set(cards):
            raise RuleError('逊贤 requires a subset of the discarded cards')
        cards = picked
    if not cards:
        return
    own_hand = len(w.cards_in(owner, '手牌'))
    candidates = [pid for pid in w.seat_order if pid != owner
                  and w.players[pid].alive
                  and len(w.cards_in(pid, '手牌')) > own_hand]
    if not candidates:
        return
    target = candidates[0] if len(candidates) == 1 else choose(
        w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('逊贤 requires an enumerated recipient')
    w.move_cards(cards, 'HAND', target, reason='give', actor=owner, source_skill=sid)


# ---------------------------------------------------------------- 刘繇 戡难
def _contest(w, ctx, sid, owner, target, subtype):
    own = list(w.cards_in(owner, '手牌'))
    theirs = list(w.cards_in(target, '手牌'))
    if not own or not theirs:
        return None
    ocard = choose(w, ctx, sid, 'contest_commit', candidates=own,
                   participants=[owner, target])
    if ocard not in own:
        raise RuleError('戡难 requires the owner hand card')
    tcard = choose(w, ctx, sid, 'contest_commit', choice_owner=target,
                   candidates=theirs, participants=[owner, target])
    if tcard not in theirs:
        raise RuleError('戡难 requires the target hand card')
    orank = w.effective(ocard, 'rank', owner, 'pindian')
    trank = w.effective(tcard, 'rank', target, 'pindian')
    if not isinstance(orank, int) or not isinstance(trank, int):
        raise RuleError('戡难 needs valid ranks')
    event = w._new('PINDIAN', source=owner, skill=sid, payload={
        'subtype': subtype, 'participants': [owner, target],
        'cards': [ocard, tcard], 'submitted_cards': [ocard, tcard],
        'committed': {owner: ocard, target: tcard},
        'ranks_by_player': {owner: orank, target: trank},
        'simultaneous': True, 'choices_visibility': 'PRIVATE_UNTIL_ALL_SUBMITTED'})
    w._stage(event, 'PINDIAN_SELECTED')
    moving = [uid for uid in (ocard, tcard) if w.locate(uid)[0] != 'PROCESSING']
    if moving:
        w.move_cards(moving, 'PROCESSING', reason='pindian_submit',
                     actor=owner, source_skill=sid)
    w._stage(event, 'PINDIAN_REVEAL')
    w._stage(event, 'PINDIAN_MODIFY')
    won = orank > trank
    event.payload.update(winner=owner if won else None,
                         result='WIN' if won else 'NOT_WIN')
    w._stage(event, 'PINDIAN_RESULT')
    rest = [uid for uid in (ocard, tcard) if w.locate(uid)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='pindian_cleanup',
                     actor=owner, source_skill=sid)
    w._stage(event, 'PINDIAN_END')
    w._end(event)
    if orank == trank:
        return None
    return 'owner' if won else 'target'


def kannan(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('戡难 requires another living target')
    state = _state(w, owner, sid)
    if state.get('phase') != w.phase_state['number']:
        state['phase'] = w.phase_state['number']
        state['partners'] = []
    partners = list(state.get('partners') or [])
    if target in partners:
        raise RuleError('戡难 target already contested this phase')
    bonus = state.get('bonus') if isinstance(state.get('bonus'), dict) else {}
    result = _contest(w, ctx, sid, owner, target, 'KANNAN')
    partners.append(target)
    state['partners'] = partners
    if result == 'owner':
        bonus[owner] = min(5, bonus.get(owner, 0) + 1)
    elif result == 'target':
        bonus[target] = min(5, bonus.get(target, 0) + 1)
    state['bonus'] = bonus


def kannan_bonus_ready(w, ctx, args):
    event = ctx.get('event')
    if event is None or event.event_type != 'DAMAGE' or event.source is None:
        return False
    view = event.payload.get('card_view') or {}
    if view.get('name') not in SLASH:
        return False
    state = w.players[ctx['owner']].character.skill_state.get(ctx['skill_id']) or {}
    bonus = state.get('bonus') or {}
    amount = bonus.get(event.source)
    return isinstance(amount, int) and amount > 0


def kannan_apply(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid) or {}
    bonus = state.get('bonus') or {}
    amount = bonus.get(event.source)
    if not isinstance(amount, int) or amount <= 0:
        return
    event.payload['amount'] = event.payload.get('amount', 0) + amount
    bonus[event.source] = 0
    state['bonus'] = bonus


# ---------------------------------------------------------------- 徐荣 凶镬
def xionghuo_init(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    if _marks(w, owner, MARK_XIONGHUO) >= 3:
        return
    resource_add(w, owner, MARK_XIONGHUO, 3, sid)


def xionghuo_ready(w, ctx, args):
    return _marks(w, args[0], MARK_XIONGHUO) > 0


def xionghuo_give(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('凶镬 requires another living target')
    if _marks(w, owner, MARK_XIONGHUO) <= 0:
        raise RuleError('凶镬 requires one mark')
    # 裁定：每名角色身上至多一个“暴戾”，不能重复叠加。
    if _marks(w, target, MARK_XIONGHUO) > 0:
        raise RuleError('凶镬 target already has the mark')
    resource_add(w, owner, MARK_XIONGHUO, -1, sid)
    resource_add(w, target, MARK_XIONGHUO, 1, sid)


def xionghuo_damage_ready(w, ctx, args):
    event = ctx.get('event')
    if event is None or event.event_type != 'DAMAGE':
        return False
    if event.source != args[0] or event.target is None:
        return False
    return _marks(w, event.target, MARK_XIONGHUO) > 0


def xionghuo_damage(rt, w, ctx, sid, effect):
    event = ctx['event']
    event.payload['amount'] = event.payload.get('amount', 0) + 1


def xionghuo_marked_play(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'PHASE_START':
        return False
    marked = event.source
    if not marked or marked == owner or not w.players[marked].alive:
        return False
    if _marks(w, marked, MARK_XIONGHUO) <= 0:
        return False
    # 同一角色同一出牌阶段只结算一次，避免多名徐荣各触发一次。
    return not w.turn_marks.get(('#xionghuo', marked, 'phase',
                                 w.phase_state['number']), 0)


def xionghuo_resolve(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    marked = ctx['event'].source
    if marked not in w.players or not w.players[marked].alive:
        return
    if _marks(w, marked, MARK_XIONGHUO) <= 0:
        return
    w.turn_marks[('#xionghuo', marked, 'phase', w.phase_state['number'])] = 1
    resource_add(w, marked, MARK_XIONGHUO, -1, sid)
    mode = w.rng.choice(('fire', 'lose', 'loot'))
    if mode == 'fire':
        # 合法简化：只执行 1 点火焰伤害；“本回合不能对你使用【杀】”
        # 缺少按目标名禁用的通用通道，见不确定清单。
        w.damage(owner, marked, amount=1, nature='FIRE', skill=sid)
    elif mode == 'lose':
        w.lose_hp(marked, 1)
        w.add_modifier(property='hand_limit', operation='ADD', value=-1,
                       player=marked, expires='TURN_END', source_skill=sid)
    else:
        hand = list(w.cards_in(marked, '手牌'))
        if hand:
            w.move_cards([w.rng.choice(hand)], 'HAND', owner,
                         reason='xionghuo', actor=owner, source_skill=sid)
        equipment = list(w.cards_in(marked, '装备区的牌'))
        if equipment:
            w.move_cards([w.rng.choice(equipment)], 'HAND', owner,
                         reason='xionghuo', actor=owner, source_skill=sid)


# ---------------------------------------------------------------- 徐荣 杀绝
def shajue_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'DYING_CHECK':
        return False
    target = event.target
    if target is None or target == owner or not w.players[target].alive:
        return False
    return _marks(w, owner, MARK_XIONGHUO) < 3


def shajue(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['event'].target
    if _marks(w, owner, MARK_XIONGHUO) < 3:
        resource_add(w, owner, MARK_XIONGHUO, 1, sid)
    if w.players[target].hp >= 0:
        # 需要两张以上【桃】/【酒】才救回时才获得致伤牌。
        return
    cause = None
    for item in reversed(list(w.events)):
        if item.event_type == 'DAMAGE' and item.target == target \
                and not item.cancelled and item.payload.get('final_amount', 0) > 0:
            cause = item
            break
    if cause is None:
        return
    cards = [uid for uid in cause.payload.get('subcards', [])
             if _in_zone(w, uid, 'DISCARD_PILE') or _in_zone(w, uid, 'PROCESSING')]
    if cards:
        w.move_cards(cards, 'HAND', owner, reason='shajue',
                     actor=owner, source_skill=sid)


# ---------------------------------------------------------------- 曹昂 慷忾
def kangkai_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'TARGET':
        return False
    if not w.players[owner].alive:
        return False
    target = event.target
    if target is None or target not in w.players or not w.players[target].alive:
        return False
    view = event.payload.get('card_view') or {}
    if view.get('name') not in SLASH:
        return False
    return w.distance(owner, target) <= 1


def kangkai(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['event'].target
    if target not in w.players or not w.players[target].alive:
        return
    w.draw(owner, 1, reason='kangkai')
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    uid = hand[0] if len(hand) == 1 else choose(
        w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('慷忾 must give one hand card')
    w.move_cards([uid], 'HAND', target, reason='give', actor=owner, source_skill=sid)
    reveal = w._new('CARD_REVEAL', source=owner, target=target,
                    payload={'cards': [uid], 'visible_to': list(w.players),
                             'hand_owner': owner}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)


# ---------------------------------------------------------------- 杨修 啖酪
DANLAO_KEY = '#danlao'


def _danlao_next(w, ctx, sid, owner):
    state = w.players[owner].character.skill_state.get(DANLAO_KEY) or {}
    queue = list(state.get('queue') or [])
    while queue:
        responder = queue.pop(0)
        state['queue'] = queue
        w.players[owner].character.skill_state[DANLAO_KEY] = state
        if responder not in w.players or not w.players[responder].alive \
                or responder == owner:
            continue
        if w.distance(responder, owner) > w.attack_range(responder):
            continue
        answer = choose(w, ctx, sid, 'choose_mode', choice_owner=responder,
                        options=[{'use': False}, {'use': True}])
        if not isinstance(answer, dict) or not answer.get('use'):
            continue
        virtual = w.virtual_card('杀', [])
        virtual.update(source_skill=sid, rank_verification='pending')
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {
            'owner': responder, 'skill_id': sid, 'name': '杀',
            'authorized_stage': 'SKILL_REQUEST', 'ignore_limit': False,
            'ignore_distance': False}
        state['pending'] = True
        w.players[owner].character.skill_state[DANLAO_KEY] = state
        try:
            w.use_card(responder, virtual, [owner])
        finally:
            w._active_skill_use_permission = previous
        return
    w.players[owner].character.skill_state.pop(DANLAO_KEY, None)


def danlao(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    count = len(_living(w))
    drawn = [uid for uid in w.draw(owner, count, reason='danlao')
             if _in_zone(w, uid, 'HAND')]
    if not drawn:
        return
    recipients = _living(w)
    if len(recipients) == 1:
        allocation = list(recipients) * len(drawn)
    else:
        allocation = choose(w, ctx, sid, 'kan_allocate',
                            cards=list(drawn), recipients=recipients,
                            public_context={'kind': 'danlao_allocate'})
    if not isinstance(allocation, list) or len(allocation) != len(drawn):
        raise RuleError('啖酪 requires one recipient per drawn card')
    received = {}
    for uid, pid in zip(drawn, allocation):
        if pid not in recipients:
            raise RuleError('啖酪 recipient must be living')
        received[pid] = received.get(pid, 0) + 1
        if pid == owner:
            continue
        w.move_cards([uid], 'HAND', pid, reason='skill_allocate',
                     actor=owner, source_skill=sid)
    queue = [pid for pid in recipients if pid != owner and not received.get(pid)]
    if not queue:
        return
    w.players[owner].character.skill_state[DANLAO_KEY] = {
        'queue': queue, 'pending': False}
    _danlao_next(w, ctx, sid, owner)


def danlao_queue(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None:
        return False
    state = w.players[owner].character.skill_state.get(DANLAO_KEY) or {}
    if not state.get('pending'):
        return False
    return (event.payload.get('card_view') or {}).get('source_skill') == ctx['skill_id']


def danlao_continue(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(DANLAO_KEY) or {}
    if not state.get('pending'):
        return
    if (ctx['event'].payload.get('card_view') or {}).get('source_skill') != sid:
        return
    state['pending'] = False
    w.players[owner].character.skill_state[DANLAO_KEY] = state
    _danlao_next(w, ctx, sid, owner)


# ---------------------------------------------------------------- 杨修 鸡肋
def jilei_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'DAMAGE':
        return False
    if event.target != owner or event.source in (None, owner):
        return False
    return event.source in w.players and w.players[event.source].alive


def jilei(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    source = ctx['event'].source
    if source not in w.players or not w.players[source].alive:
        return
    options = [{'category': name} for name in ('基本牌', '锦囊牌', '装备牌')]
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    category = answer.get('category') if isinstance(answer, dict) else None
    if category not in CATEGORY_NAMES:
        raise RuleError('鸡肋 requires an enumerated category')
    w.add_modifier(property='card_name_prohibited',
                   value={'names': list(CATEGORY_NAMES[category]),
                          'operations': ['USE', 'PLAY']},
                   player=source, expires='TARGET_NEXT_TURN_START',
                   source_skill=sid)


# ---------------------------------------------------------------- 沙摩柯 蒺藜
def jili_ready(w, ctx, args):
    owner = args[0]
    if w.turn_state.get('actor') != owner or not w.players[owner].alive:
        return False
    used = sum(1 for item in _turn_events(w)
               if item.event_type in ('CARD_USE', 'CARD_RESPONSE')
               and item.source == owner and not item.cancelled)
    return used > 0 and used == w.attack_range(owner)


def jili(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    count = w.attack_range(owner)
    if count > 0:
        w.draw(owner, count, reason='jili')


# ---------------------------------------------------------------- 沙摩柯 引弓
def yingong_ready(w, ctx, args):
    owner = args[0]
    return bool(w.players[owner].equipment_slots.get('weapon'))


def yingong(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    uid = w.players[owner].equipment_slots.get('weapon')
    if not uid:
        raise RuleError('引弓 requires an equipped weapon')
    name = w.cards[uid].printed_name
    value = RANGES.get(name)
    if value is None:
        raise RuleError('引弓 needs a configured weapon range')
    w.move_cards([uid], 'HAND', owner, reason='skill_gain',
                 actor=owner, source_skill=sid)
    w.players[owner].character.skill_state[sid] = {
        'card': uid, 'range': value, 'turn': w.turn_state['number']}


def _yingong_targets(w, owner):
    if not w.players[owner].alive:
        return []
    return [pid for pid in w.seat_order
            if pid != owner and w.players[pid].alive
            and w.distance(owner, pid) <= w.attack_range(owner)]


def yingong_trigger(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'EQUIP':
        return False
    if event.target != owner or event.payload.get('slot') != 'weapon':
        return False
    state = w.players[owner].character.skill_state.get(ctx['skill_id']) or {}
    if state.get('turn') != w.turn_state['number']:
        return False
    uid = state.get('card')
    if uid not in w.cards or not _in_zone(w, uid, 'HAND'):
        return False
    new_uid = event.card
    if new_uid is None:
        return False
    new_range = RANGES.get(w.cards[new_uid].printed_name)
    old_range = state.get('range')
    if not isinstance(new_range, int) or not isinstance(old_range, int):
        return False
    if new_range <= old_range:
        return False
    return bool(_yingong_targets(w, owner))


def yingong_use(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid) or {}
    uid = state.get('card')
    if uid not in w.cards or not _in_zone(w, uid, 'HAND'):
        return
    candidates = _yingong_targets(w, owner)
    if not candidates:
        return
    target = candidates[0] if len(candidates) == 1 else choose(
        w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('引弓 requires an enumerated target')
    w.players[owner].character.skill_state.pop(sid, None)
    virtual = w.virtual_card('杀', [uid])
    virtual.update(source_skill=sid, rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {
        'owner': owner, 'skill_id': sid, 'name': '杀',
        'authorized_stage': 'SKILL_REQUEST', 'ignore_limit': True,
        'ignore_distance': False}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


# ---------------------------------------------------------------- 糜竺 资援
def ziyuan(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    cards = list(ctx['args'].get('cards') or [])
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('资援 requires another living target')
    if not cards or any(uid not in w.cards_in(owner, '手牌') for uid in cards):
        raise RuleError('资援 requires owner hand cards')
    total = sum(w.effective(uid, 'rank', owner) or 0 for uid in cards)
    if total != 13:
        raise RuleError('资援 cards must sum to 13')
    w.move_cards(cards, 'HAND', target, reason='give', actor=owner, source_skill=sid)
    w.recover(target, 1, source=owner)


def ziyuan_options(w, owner, sid, program):
    hand = list(w.cards_in(owner, '手牌'))
    targets = [pid for pid in w.seat_order if pid != owner and w.players[pid].alive]
    if not hand or not targets:
        return []
    valid = []
    for size in range(1, len(hand) + 1):
        for cards in _combinations(hand, size):
            if sum(w.effective(uid, 'rank', owner) or 0 for uid in cards) != 13:
                continue
            for target in targets:
                valid.append({'cards': list(cards), 'target': target})
    return valid


def _combinations(items, size):
    import itertools
    return itertools.combinations(items, size)


# ---------------------------------------------------------------- 糜竺 巨贾
def jvgu_start(w, ctx, args):
    owner = args[0]
    state = w.players[owner].character.skill_state.get(ctx['skill_id'])
    return not (isinstance(state, dict) and state.get('done'))


def jvgu(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = _state(w, owner, sid)
    if state.get('done'):
        return
    state['done'] = True
    w.draw(owner, w.players[owner].max_hp, reason='jvgu')


# ---------------------------------------------------------------- 郭女王 易宠
def yichong(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    target = others[0] if len(others) == 1 else choose(
        w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('易宠 requires another living target')
    suit = choose(w, ctx, sid, 'choose_suit')
    if suit not in ('spade', 'heart', 'club', 'diamond'):
        raise RuleError('易宠 requires an enumerated suit')
    equipment = [uid for uid in w.cards_in(target, '装备区的牌')
                 if w.effective(uid, 'suit', target) == suit]
    hand = [uid for uid in w.cards_in(target, '手牌')
            if w.effective(uid, 'suit', target) == suit]
    hand_pick = None
    if hand:
        hand_pick = hand[0] if len(hand) == 1 else choose(
            w, ctx, sid, 'select_skill_card', target=target, candidates=hand)
        if hand_pick not in hand:
            raise RuleError('易宠 requires one matching hand card')
    if equipment:
        w.move_cards(equipment, 'HAND', owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    if hand_pick:
        w.move_cards([hand_pick], 'HAND', owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    for pid in w.players:
        if _marks(w, pid, MARK_QUE) > 0:
            w.players[pid].character.marks[MARK_QUE] = 0
    resource_add(w, target, MARK_QUE, 1, sid)
    state = _state(w, owner, sid)
    state['suit'] = suit
    state['target'] = target


def _que_holder(w):
    holders = [pid for pid in w.seat_order
               if w.players[pid].alive and _marks(w, pid, MARK_QUE) > 0]
    return holders[0] if holders else None


def yichong_catch_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'CARD_MOVE':
        return False
    payload = event.payload
    destination = payload.get('to') or ()
    if not destination or destination[0] != 'HAND':
        return False
    holder = destination[1]
    if holder is None or holder == owner:
        return False
    if _marks(w, holder, MARK_QUE) <= 0:
        return False
    state = w.players[owner].character.skill_state.get(ctx['skill_id']) or {}
    suit = state.get('suit')
    if suit is None or state.get('target') != holder:
        return False
    return any(w.effective(uid, 'suit', holder) == suit
               for uid in payload.get('cards', []))


def yichong_catch(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    payload = event.payload
    holder = (payload.get('to') or (None, None))[1]
    state = w.players[owner].character.skill_state.get(sid) or {}
    suit = state.get('suit')
    if holder is None or suit is None or state.get('target') != holder:
        return
    cards = [uid for uid in payload.get('cards', [])
             if _in_zone(w, uid, 'HAND') and w.effective(uid, 'suit', holder) == suit]
    if not cards:
        return
    w.move_cards(cards, 'HAND', owner, reason='skill_gain',
                 actor=owner, source_skill=sid)


def yichong_clear(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    for pid in w.players:
        if _marks(w, pid, MARK_QUE) > 0:
            w.players[pid].character.marks[MARK_QUE] = 0
    state = w.players[owner].character.skill_state.get(sid) or {}
    state.pop('suit', None)
    state.pop('target', None)
    w.players[owner].character.skill_state[sid] = state


# ---------------------------------------------------------------- 郭女王 诬诽
def wufei_source_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'DAMAGE':
        return False
    if event.source != owner:
        return False
    view = event.payload.get('card_view') or {}
    if view.get('name') not in SLASH and view.get('name') not in DAMAGE_TRICKS:
        return False
    holder = _que_holder(w)
    return bool(holder and holder != owner)


def wufei_source(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    holder = _que_holder(w)
    if not holder or holder == owner or event.source != owner:
        return
    # 裁定：此伤害无来源，因此不会触发以“伤害来源”为条件的技能。
    event.payload['damage_source_override'] = {
        'from': owner, 'to': None, 'skill': sid}
    event.source = None


def wufei_hurt_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'DAMAGE':
        return False
    if event.target != owner or event.payload.get('final_amount', 0) <= 0:
        return False
    holder = _que_holder(w)
    return bool(holder and holder != owner and w.players[holder].hp > 1)


def wufei_punish(rt, w, ctx, sid, effect):
    holder = _que_holder(w)
    if not holder or holder == ctx['owner']:
        return
    if w.players[holder].hp <= 1:
        return
    w.damage(None, holder, amount=1, skill=sid)


# ---------------------------------------------------------------- 阮慧 明察
def mingcha(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    pile = w.zones[('DRAW_PILE', None, None)]
    if not pile:
        if not w._ensure_deck():
            return
        pile = w.zones[('DRAW_PILE', None, None)]
    top = list(pile)[:2]
    if not top:
        return
    # 先亮出牌堆顶两张，再决定是否获得其中点数不大于8的牌。
    reveal = w._new('CARD_REVEAL', source=owner,
                    payload={'cards': list(top), 'visible_to': list(w.players),
                             'hand_owner': owner}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    eligible = [uid for uid in top if isinstance(w.effective(uid, 'rank', owner), int)
                and w.effective(uid, 'rank', owner) <= 8]
    if not eligible:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'gain': True}, {'gain': False}])
    gain = bool(isinstance(answer, dict) and answer.get('gain'))
    if not gain:
        return
    cards = w.take_top_cards(len(top), reason='mingcha')
    taken = [uid for uid in cards if uid in eligible]
    if taken:
        w.move_cards(taken, 'HAND', owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    rest = [uid for uid in cards if uid not in taken]
    # 亮出规则：未获得的亮出牌置入弃牌堆（不能放回牌堆顶）。
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='mingcha_rest',
                     actor=owner, source_skill=sid)
    ctx['event'].payload['phase_draw_replaced'] = True
    others = [pid for pid in _living(w) if pid != owner
              and w.cards_in_zones(pid, ['HAND', 'EQUIPMENT', 'JUDGE'])]
    if not others:
        return
    options = [{'target': pid} for pid in others] + [{'target': None}]
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    target = answer.get('target') if isinstance(answer, dict) else None
    if target not in others:
        return
    # 裁定：“其一张牌”未限定手牌，含装备区与判定区。
    pool = list(w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE']))
    w.move_cards([w.rng.choice(pool)], 'HAND', owner, reason='mingcha',
                 actor=owner, source_skill=sid)


# ---------------------------------------------------------------- 阮慧 敬重
def jingzhong_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'PHASE_END' \
            or event.payload.get('phase') != 'DISCARD':
        return False
    if event.source != owner:
        return False
    for item in _phase_events(w, 'DISCARD', owner):
        if item.event_type != 'CARD_MOVE' or item.cancelled:
            continue
        payload = item.payload
        if payload.get('reason') != 'discard':
            continue
        destination = payload.get('to') or ()
        if not destination or destination[0] != 'DISCARD_PILE':
            continue
        origins = list((payload.get('from') or {}).values())
        if not any(entry[0] == 'HAND' and entry[1] == owner for entry in origins):
            continue
        if any(w.cards[uid].printed_suit in ('spade', 'club')
               for uid in payload.get('cards', []) if uid in w.cards):
            return True
    return False


def jingzhong(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    target = others[0] if len(others) == 1 else choose(
        w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('敬重 requires another living target')
    w.players[owner].character.skill_state[sid] = {
        'target': target, 'count': 0, 'turn': w.turn_state['number']}


def jingzhong_catch_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'CARD_MOVE':
        return False
    state = w.players[owner].character.skill_state.get(ctx['skill_id']) or {}
    target = state.get('target')
    if target is None or state.get('count', 0) >= 3:
        return False
    if w.turn_state.get('actor') != target \
            or w.phase_state.get('phase') != 'PLAY':
        return False
    payload = event.payload
    if payload.get('reason') != 'use_cleanup':
        return False
    destination = payload.get('to') or ()
    if not destination or destination[0] != 'DISCARD_PILE':
        return False
    use = _ancestor_use(w, event)
    if use is None or use.source != target:
        return False
    return any(_in_zone(w, uid, 'DISCARD_PILE') for uid in payload.get('cards', []))


def jingzhong_catch(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('target') is None:
        return
    cards = [uid for uid in event.payload.get('cards', [])
             if _in_zone(w, uid, 'DISCARD_PILE')]
    if not cards:
        return
    w.move_cards(cards, 'HAND', owner, reason='skill_gain',
                 actor=owner, source_skill=sid)
    state['count'] = state.get('count', 0) + 1
    w.players[owner].character.skill_state[sid] = state


def jingzhong_clear_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    state = w.players[owner].character.skill_state.get(ctx['skill_id']) or {}
    return bool(state.get('target') and event is not None
                and event.event_type == 'TURN_END'
                and event.source == state['target'])


def jingzhong_clear(rt, w, ctx, sid, effect):
    w.players[ctx['owner']].character.skill_state.pop(sid, None)


# ---------------------------------------------------------------- 决策枚举
def choice_values(error, ref):
    """啖酪分配：只枚举少量策略候选，不是合法上限。"""
    request = error.request
    if request.get('type') != 'kan_allocate':
        return None
    cards = request.get('cards') or []
    recipients = request.get('recipients') or []
    if not cards or not recipients:
        return None
    answers = []
    for pid in recipients:
        answers.append([pid] * len(cards))
    if len(recipients) > 1:
        answers.append([recipients[index % len(recipients)]
                        for index in range(len(cards))])
        answers.append([recipients[(len(recipients) - 1 - index) % len(recipients)]
                        for index in range(len(cards))])
    unique = []
    for answer in answers:
        if answer not in unique:
            unique.append(answer)
    return unique


EFFECTS = {
    'GUANCHAO_CHOOSE': guanchao_choose,
    'GUANCHAO_TRACK': guanchao_track,
    'XUNXIAN_GIVE': xunxian_give,
    'KANNAN': kannan, 'KANNAN_APPLY': kannan_apply,
    'XIONGHUO_INIT': xionghuo_init, 'XIONGHUO_GIVE': xionghuo_give,
    'XIONGHUO_DAMAGE': xionghuo_damage, 'XIONGHUO_RESOLVE': xionghuo_resolve,
    'SHAJUE': shajue,
    'KANGKAI': kangkai,
    'DANLAO': danlao, 'DANLAO_CONTINUE': danlao_continue,
    'JILEI': jilei,
    'JILI': jili,
    'YINGONG': yingong, 'YINGONG_USE': yingong_use,
    'ZIYUAN': ziyuan,
    'JVGU': jvgu,
    'YICHONG': yichong, 'YICHONG_CATCH': yichong_catch,
    'YICHONG_CLEAR': yichong_clear,
    'WUFEI_SOURCE': wufei_source, 'WUFEI_PUNISH': wufei_punish,
    'MINGCHA': mingcha,
    'JINGZHONG': jingzhong, 'JINGZHONG_CATCH': jingzhong_catch,
    'JINGZHONG_CLEAR': jingzhong_clear,
}

EXPRESSIONS = {
    'ALWAYS': lambda w, ctx, args: True,
    'MAX_HP': lambda w, ctx, args: w.players[args[0]].max_hp,
    'GUANCHAO_ACTIVE': guanchao_active,
    'XUNXIAN_READY': xunxian_ready,
    'KANNAN_BONUS_READY': kannan_bonus_ready,
    'XIONGHUO_READY': xionghuo_ready,
    'XIONGHUO_DAMAGE_READY': xionghuo_damage_ready,
    'XIONGHUO_MARKED_PLAY': xionghuo_marked_play,
    'SHAJUE_READY': shajue_ready,
    'KANGKAI_READY': kangkai_ready,
    'DANLAO_QUEUE': danlao_queue,
    'JILEI_READY': jilei_ready,
    'JILI_READY': jili_ready,
    'YINGONG_READY': yingong_ready,
    'YINGONG_TRIGGER': yingong_trigger,
    'JVGU_START': jvgu_start,
    'YICHONG_CATCH_READY': yichong_catch_ready,
    'WUFEI_SOURCE_READY': wufei_source_ready,
    'WUFEI_HURT_READY': wufei_hurt_ready,
    'JINGZHONG_READY': jingzhong_ready,
    'JINGZHONG_CATCH_READY': jingzhong_catch_ready,
    'JINGZHONG_CLEAR_READY': jingzhong_clear_ready,
}


def active_options(w, owner, sid, program):
    if not program.get('kan_ziyuan'):
        return None
    return ziyuan_options(w, owner, sid, program)
