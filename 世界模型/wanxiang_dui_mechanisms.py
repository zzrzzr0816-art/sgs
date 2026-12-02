"""万象·兑 技能机制。仅本文件负责该卦机制的实现。"""
from .core import RuleError
from .advanced_mechanisms import choose, resource_add

SLASH = ('杀', '火杀', '雷杀')
EQUIP_SLOTS = {'武器': 'weapon', '防具': 'armor',
               '坐骑（-1）': 'offensive_mount', '坐骑（+1）': 'defensive_mount'}
EQUIP_CATEGORIES = tuple(EQUIP_SLOTS)
MEIYING = '梅影'


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _others(w, owner):
    return [pid for pid in _living(w) if pid != owner]


def _state(w, player, sid):
    value = w.players[player].character.skill_state.get(sid)
    return value if isinstance(value, dict) else {}


def _set_state(w, player, sid, value):
    w.players[player].character.skill_state[sid] = value


def _clear_state(w, player, sid):
    w.players[player].character.skill_state.pop(sid, None)


def _pick_player(w, ctx, sid, candidates, choice_owner=None):
    if not candidates:
        return None
    target = choose(w, ctx, sid, 'select_player', choice_owner=choice_owner,
                    candidates=list(candidates))
    if target not in candidates:
        raise RuleError('技能需要一名候选角色')
    return target


def _pick_card(w, ctx, sid, candidates, choice_owner=None):
    if not candidates:
        return None
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=choice_owner,
                 candidates=list(candidates))
    if uid not in candidates:
        raise RuleError('技能需要一张候选牌')
    return uid


def _reveal(w, source, cards, visible):
    if not cards:
        return
    event = w._new('CARD_REVEAL', source=source,
                   payload={'cards': list(cards), 'visible_to': list(visible)})
    w._stage(event, 'CARD_REVEALED')
    w._end(event)


def _damage_dealt_by_owner_this_turn(w, owner):
    start = 0
    for index, event in enumerate(w.events):
        if event.event_type == 'TURN_START':
            start = index
    return sum(1 for event in w.events[start:]
               if event.event_type == 'DAMAGE' and not event.cancelled
               and event.source == owner and event.payload.get('final_amount', 0) > 0)


def _lost_equipment_total(w, owner):
    total = 0
    for event in w.events:
        if event.event_type != 'CARD_MOVE' or event.cancelled:
            continue
        destination = tuple(event.payload.get('to') or ())
        for _, origin in (event.payload.get('from') or {}).items():
            if origin[0] == 'EQUIPMENT' and origin[1] == owner and destination != tuple(origin):
                total += 1
    return total


def _used_damage(w, use_id):
    if not use_id:
        return False
    return any(event.event_type == 'DAMAGE' and not event.cancelled
               and event.payload.get('card_use') == use_id
               and event.payload.get('final_amount', 0) > 0 for event in w.events)


def _pindian(w, ctx, sid, owner, target):
    """共享拼点：双方各提交一张手牌，点数大者获胜。"""
    own = list(w.cards_in(owner, '手牌'))
    theirs = list(w.cards_in(target, '手牌'))
    if not own or not theirs:
        return None
    ocard = _pick_card(w, ctx, sid, own)
    tcard = _pick_card(w, ctx, sid, theirs, choice_owner=target)
    orank = w.effective(ocard, 'rank', owner, 'pindian')
    trank = w.effective(tcard, 'rank', target, 'pindian')
    if orank is None or trank is None:
        raise RuleError('拼点需要有效点数')
    event = w._new('PINDIAN', source=owner, skill=sid, payload={
        'subtype': 'MYRIAD_DUI', 'participants': [owner, target],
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
    return {'won': won, 'owner_card': ocard, 'target_card': tcard}


def _virtual_use(w, owner, sid, effect, name, targets, category):
    virtual = w.virtual_card(name, [])
    virtual.update(source_skill=sid, category=category, rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {
        'owner': owner, 'skill_id': sid, 'name': name,
        'authorized_stage': 'SKILL_REQUEST',
        'ignore_limit': bool(effect.get('ignore_limit')),
        'ignore_distance': True, 'ignore_armor': bool(effect.get('ignore_armor'))}
    try:
        return w.use_card(owner, virtual, list(targets))
    finally:
        w._active_skill_use_permission = previous


# ---------------------------------------------------------------- 司马师 景略
def jinglue(rt, w, ctx, sid, effect):
    """观看一名角色手牌，标记其中一张作为“死士”。"""
    owner = ctx['owner']
    candidates = [pid for pid in _living(w) if w.cards_in(pid, '手牌')]
    if not candidates:
        return
    target = _pick_player(w, ctx, sid, candidates)
    hand = list(w.cards_in(target, '手牌'))
    if target != owner:
        view = w._new('PRIVATE_VIEW', source=target, skill=sid,
                      payload={'cards': list(hand), 'visible_to': [owner]})
        w._stage(view, 'PRIVATE_VIEW')
        w._end(view)
    uid = _pick_card(w, ctx, sid, hand)
    _set_state(w, owner, sid, {'uid': uid, 'holder': target,
                               'turn': w.turn_state['number']})


def jinglue_negate(rt, w, ctx, sid, effect):
    """死士牌被持有者使用时令之无效。"""
    owner = ctx['owner']
    event = ctx['event']
    state = _state(w, owner, sid)
    if not state.get('uid'):
        return
    event.cancelled = True
    event.payload['voided_by'] = sid
    _clear_state(w, owner, sid)


def jinglue_gain(rt, w, ctx, sid, effect):
    """死士牌非因使用进入弃牌堆或回合结束仍在区域内：展示并获得之。"""
    owner = ctx['owner']
    state = _state(w, owner, sid)
    uid = state.get('uid')
    if not uid or uid not in w.cards:
        _clear_state(w, owner, sid)
        return
    _clear_state(w, owner, sid)
    _reveal(w, owner, [uid], list(w.players))
    zone, holder, _ = w.locate(uid)
    if zone != 'HAND' or holder != owner:
        w.move_cards([uid], 'HAND', owner, reason='jinglue',
                     actor=owner, source_skill=sid)


# ---------------------------------------------------------------- 孙乾 谦雅
def qianya(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    others = _others(w, owner)
    hand = list(w.cards_in(owner, '手牌'))
    if not others or not hand:
        return
    # 只能交手牌；可以全部交出，锦囊结算时若无牌可选则直接落空（由牌规则跳过）。
    capacity = len(hand)
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=1, max=capacity)
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or not 1 <= len(cards) <= capacity:
        raise RuleError('谦雅需要选择至少一张手牌')
    if any(uid not in hand for uid in cards):
        raise RuleError('谦雅只能交出自己手牌')
    target = _pick_player(w, ctx, sid, others)
    w.move_cards(cards, 'HAND', target, reason='qianya',
                 actor=owner, source_skill=sid)


# ---------------------------------------------------------------- 孙乾 说盟
def shuomeng(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    candidates = [pid for pid in _others(w, owner) if w.cards_in(pid, '手牌')]
    if not candidates or not w.cards_in(owner, '手牌'):
        return
    target = _pick_player(w, ctx, sid, candidates)
    result = _pindian(w, ctx, sid, owner, target)
    if result is None:
        return
    if result['won']:
        _virtual_use(w, owner, sid, {}, '无中生有', [owner], '锦囊牌')
        return
    if target not in w.players or not w.players[target].alive:
        return
    if not w.cards_in_zones(owner, ['HAND', 'EQUIPMENT', 'JUDGE']):
        return
    _virtual_use(w, target, sid, {}, '过河拆桥', [owner], '锦囊牌')


# ---------------------------------------------------------------- 张恭 遣信
def qianxin(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    others = _others(w, owner)
    if not cards:
        return
    if len(others) < len(cards):
        raise RuleError('遣信需要等量其他角色')
    recipients = []
    pool = list(others)
    for _ in cards:
        pick = _pick_player(w, ctx, sid, pool)
        recipients.append(pick)
        pool.remove(pick)
    w.rng.shuffle(recipients)
    for uid, pid in zip(cards, recipients):
        previous = _state(w, pid, sid)
        if previous.get('letter'):
            _clear_state(w, pid, sid)
        w.move_cards([uid], 'HAND', pid, reason='qianxin',
                     actor=owner, source_skill=sid)
        _set_state(w, pid, sid, {'letter': uid, 'from': owner,
                                 'turn': w.turn_state['number']})


def qianxin_resolve(rt, w, ctx, sid, effect):
    """信的下个准备阶段：持有者选择令原主摸两张或本回合手牌上限-2。"""
    owner = ctx['owner']
    event = ctx['event']
    holder = event.source
    if holder not in w.players:
        return
    state = _state(w, holder, sid)
    uid = state.get('letter')
    if not uid:
        _clear_state(w, holder, sid)
        return
    if uid not in w.cards or w.locate(uid)[1] != holder:
        _clear_state(w, holder, sid)
        return
    options = [{'mode': 'draw'}, {'mode': 'limit'}]
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=holder, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    _clear_state(w, holder, sid)
    if mode == 'draw':
        if owner in w.players and w.players[owner].alive:
            w.draw(owner, 2, reason='qianxin')
    elif mode == 'limit':
        w.add_modifier(property='hand_limit', operation='ADD', value=-2,
                       player=holder, expires='TURN_END', source_skill=sid)
    else:
        raise RuleError('遣信需要选择摸牌或减手牌上限')


# ---------------------------------------------------------------- 张恭 镇行
def zhenxing(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = list(w.take_top_cards(3))
    if not cards:
        return
    view = w._new('PRIVATE_VIEW', source=owner, skill=sid,
                  payload={'cards': list(cards), 'visible_to': [owner]})
    w._stage(view, 'PRIVATE_VIEW')
    w._end(view)
    suits = [w.effective(uid, 'suit', owner) for uid in cards]
    unique = [uid for uid, suit in zip(cards, suits) if suits.count(suit) == 1]
    if unique:
        picked = choose(w, ctx, sid, 'juzhan_gain_card', options=list(unique))
        if picked not in unique:
            raise RuleError('镇行需要选择花色唯一的一张牌')
        w.move_cards([picked], 'HAND', owner, reason='zhenxing',
                     actor=owner, source_skill=sid)
    rest = [uid for uid in cards if w.locate(uid)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DRAW_PILE', top=True, reason='zhenxing_return')


# ---------------------------------------------------------------- 星魏延 孤厉
def guli_use(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = list(w.cards_in(owner, '手牌'))
    candidates = _others(w, owner)
    if not cards or not candidates:
        return
    slash_limit = w._numeric_rule('slash_limit', 1, owner)
    slash_used = w.usage_counter.get(
        (owner, 'slash', 'phase', w.phase_state['number']), 0)
    if slash_limit is not None and slash_used >= slash_limit:
        return
    target = _pick_player(w, ctx, sid, candidates)
    virtual = w.virtual_card('杀', cards)
    virtual.update(source_skill=sid, rank_verification='pending',
                   distance_unlimited=True)
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {
        'owner': owner, 'skill_id': sid, 'name': '杀',
        'authorized_stage': 'SKILL_REQUEST',
        'ignore_limit': False, 'ignore_distance': True, 'ignore_armor': True}
    try:
        try:
            use_id = w.use_card(owner, virtual, [target])
        except RuleError:
            return
    finally:
        w._active_skill_use_permission = previous
    _set_state(w, owner, sid, {'use': use_id, 'turn': w.turn_state['number']})


def guli_after(rt, w, ctx, sid, effect):
    """此杀结算结束后：可摸至体力值张数；未造成伤害则失去1点体力。"""
    owner = ctx['owner']
    state = _state(w, owner, sid)
    use_id = state.get('use')
    damaged = _used_damage(w, use_id)
    if not w.players[owner].alive:
        _clear_state(w, owner, sid)
        return
    missing = max(0, w.players[owner].hp - len(w.cards_in(owner, '手牌')))
    draw = False
    if missing > 0:
        options = [{'mode': 'draw'}, {'mode': 'pass'}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        draw = (answer.get('mode') if isinstance(answer, dict) else None) == 'draw'
    _clear_state(w, owner, sid)
    if draw:
        w.draw(owner, missing, reason='guli')
    if not damaged and w.players[owner].alive:
        w.lose_hp(owner, 1, source=owner)


# ---------------------------------------------------------------- 星魏延 骜肆
def aosi(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if event.source != owner or target == owner or target not in w.players:
        return
    if not w.players[target].alive or w.phase_state.get('phase') != 'PLAY':
        return
    if w.distance(owner, target) > w.attack_range(owner):
        return
    first = _damage_dealt_by_owner_this_turn(w, owner) == 1
    w.add_modifier(property='card_use_overrides', operation='SET',
                   value={'target': target, 'quota_unlimited': True},
                   player=owner, expires='PHASE_END', source_skill=sid)
    if first and w.players[owner].alive:
        w.recover(owner, 1, source=owner)


# ---------------------------------------------------------------- 曹纯 缮甲
def shanjia(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    w.draw(owner, 3, reason='shanjia')
    lost = _lost_equipment_total(w, owner)
    count = max(0, 3 - lost)
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    take = min(count, len(pool))
    non_equipment = False
    discarded = []
    if take > 0:
        answer = choose(w, ctx, sid, 'select_cards', candidates=pool,
                        min=take, max=take)
        discarded = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(discarded, list) or len(discarded) != take:
            raise RuleError('缮甲需要弃置指定数量的牌')
        non_equipment = any(w.effective(uid, 'category', owner) not in EQUIP_CATEGORIES
                            for uid in discarded)
        w.move_cards(discarded, 'DISCARD_PILE', reason='discard',
                     actor=owner, source_skill=sid)
    # 原文：弃置的牌中没有非装备牌时，才可以视为使用无距离无次数的【杀】。
    if non_equipment:
        return
    candidates = _others(w, owner)
    if not candidates:
        return
    options = [{'mode': 'slash'}, {'mode': 'pass'}]
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'slash':
        return
    target = _pick_player(w, ctx, sid, candidates)
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, rank_verification='pending',
                   distance_unlimited=True)
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {
        'owner': owner, 'skill_id': sid, 'name': '杀',
        'authorized_stage': 'SKILL_REQUEST',
        'ignore_limit': True, 'ignore_distance': True}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


# ---------------------------------------------------------------- 杨阜 借兵
def jiebing(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    source = event.source
    candidates = []
    for pid in _others(w, owner):
        if pid == source:
            continue
        if w.cards_in_zones(pid, ['HAND', 'EQUIPMENT', 'JUDGE']):
            candidates.append(pid)
    if not candidates:
        return
    target = _pick_player(w, ctx, sid, candidates)
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
    if not pool:
        return
    uid = _pick_card(w, ctx, sid, pool)
    w.move_cards([uid], 'HAND', owner, reason='jiebing',
                 actor=owner, source_skill=sid)
    _reveal(w, owner, [uid], list(w.players))
    category = w.effective(uid, 'category', owner)
    slot = EQUIP_SLOTS.get(category)
    if slot and slot not in w.disabled_slots(owner):
        w.equip(owner, uid)


# ---------------------------------------------------------------- 杨阜 扞难
def hannan(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('扞难需要一名其他角色')
    result = _pindian(w, ctx, sid, owner, target)
    if result is None:
        return
    winner = owner if result['won'] else target
    loser = target if result['won'] else owner
    if not w.players[winner].alive or not w.players[loser].alive:
        return
    w.damage(winner, loser, 1, skill=sid)


# ---------------------------------------------------------------- 步骘 弘德
def hongde(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    candidates = _others(w, owner)
    if not candidates:
        return
    target = _pick_player(w, ctx, sid, candidates)
    w.draw(target, 1, reason='hongde')


# ---------------------------------------------------------------- 步骘 定叛
def dingpan(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        raise RuleError('定叛需要一名存活角色')
    w.draw(target, 1, reason='dingpan')
    options = [{'mode': 1}, {'mode': 2}]
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        pool = w.cards_in_zones(target, ['EQUIPMENT'])
        if not pool:
            raise RuleError('定叛选项一需要弃置其装备牌')
        uid = _pick_card(w, ctx, sid, pool)
        w.move_cards([uid], 'DISCARD_PILE', reason='dingpan',
                     actor=owner, source_skill=sid)
    elif mode == 2:
        pool = w.cards_in_zones(target, ['EQUIPMENT'])
        if pool:
            w.move_cards(pool, 'HAND', target, reason='dingpan',
                         actor=target, source_skill=sid)
        if w.players[target].alive:
            w.damage(owner, target, 1, skill=sid)
    else:
        raise RuleError('定叛需要选择一项')


# ---------------------------------------------------------------- 赵襄 芳魂
def fanghun_mark(rt, w, ctx, sid, effect):
    resource_add(w, ctx['owner'], MEIYING, 1, sid)


# ---------------------------------------------------------------- 赵襄 扶汉
def fuhan(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    marks = w.players[owner].character.marks.get(MEIYING, 0)
    amount = min(5, marks)
    if marks:
        resource_add(w, owner, MEIYING, -marks, sid)
    if amount and w.players[owner].alive:
        w.draw(owner, amount, reason='fuhan')
    if not w.players[owner].alive:
        return
    lowest = all(w.players[pid].hp >= w.players[owner].hp
                 for pid in _others(w, owner))
    if lowest:
        w.recover(owner, 1, source=owner)
    # 裁定：限定技，选择一名角色并获得其全部技能（不是替换武将）。
    pool = w.faction_pool('蜀', exclude=w.players[owner].character.template_id)
    from .runtime_compiler import load_character
    executable = []
    for cid in pool:
        try:
            tpl = load_character(w.model_root, cid, False, w.authoring)
        except (OSError, ValueError):
            continue
        if tpl.get('execution_status') == 'EXECUTABLE':
            executable.append(cid)
    if not executable:
        return
    w.rng.shuffle(executable)
    sample = executable[:5]
    options = [{'template': cid} for cid in sample]
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    pick = answer.get('template') if isinstance(answer, dict) else None
    if pick not in sample:
        raise RuleError('扶汉 requires one of the viewed characters')
    template = load_character(w.model_root, pick, w.strict, w.authoring)
    for skill in template['skills']:
        if skill.get('status') == 'EXECUTABLE':
            w.acquire_skill(owner, pick, skill['skill_id'])


# ---------------------------------------------------------------- 表达式
def jinglue_none(w, ctx, args):
    state = _state(w, args[0], ctx['skill_id'])
    uid = state.get('uid')
    if not uid or uid not in w.cards:
        return True
    return w.locate(uid)[1] != state.get('holder')


def jinglue_use(w, ctx, args):
    event = ctx['event']
    state = _state(w, args[0], ctx['skill_id'])
    uid = state.get('uid')
    if not uid or event is None or event.source != state.get('holder'):
        return False
    used = [event.card] if event.card else list(event.payload.get('subcards') or [])
    return uid in used


def jinglue_discard(w, ctx, args):
    event = ctx['event']
    state = _state(w, args[0], ctx['skill_id'])
    uid = state.get('uid')
    if not uid or event is None:
        return False
    if uid not in list(event.payload.get('cards') or []):
        return False
    if (event.payload.get('to') or ('',))[0] != 'DISCARD_PILE':
        return False
    return event.payload.get('reason') not in ('use_cleanup', 'use',
                                               'response_cleanup', 'play')


def jinglue_turn_end(w, ctx, args):
    event = ctx['event']
    state = _state(w, args[0], ctx['skill_id'])
    uid = state.get('uid')
    if not uid or event is None or event.source != state.get('holder'):
        return False
    return uid in w.cards and w.locate(uid)[1] == state.get('holder')


def guli_ready(w, ctx, args):
    owner = args[0]
    return bool(w.cards_in(owner, '手牌')) and bool(_others(w, owner))


def hannan_ready(w, ctx, args):
    owner = args[0]
    return bool(w.cards_in(owner, '手牌')) and any(
        pid != owner and w.players[pid].alive and w.cards_in(pid, '手牌')
        for pid in w.players)


def hongde_ready(w, ctx, args):
    event = ctx['event']
    if event is None or event.event_type != 'CARD_MOVE':
        return False
    owner = args[0]
    cards = list(event.payload.get('cards') or [])
    if len(cards) < 2:
        return False
    destination = tuple(event.payload.get('to') or ())
    if destination[:2] == ('HAND', owner):
        return True
    return any(origin[1] == owner
               for origin in (event.payload.get('from') or {}).values())


def qianxin_ready(w, ctx, args):
    event = ctx['event']
    if event is None or event.source not in w.players:
        return False
    holder = event.source
    state = _state(w, holder, ctx['skill_id'])
    uid = state.get('letter')
    return bool(uid) and uid in w.cards and w.locate(uid)[1] == holder


def other_living(w, ctx, args):
    return any(pid != args[0] and w.players[pid].alive for pid in w.players)


def other_with_hand(w, ctx, args):
    return any(pid != args[0] and w.players[pid].alive
               and w.cards_in(pid, '手牌') for pid in w.players)


def living_with_hand(w, ctx, args):
    return any(w.players[pid].alive and w.cards_in(pid, '手牌')
               for pid in w.players)


EFFECTS = {
    'JINGLUE': jinglue, 'JINGLUE_NEGATE': jinglue_negate,
    'JINGLUE_GAIN': jinglue_gain,
    'QIANYA': qianya, 'SHUOMENG': shuomeng,
    'QIANXIN': qianxin, 'QIANXIN_RESOLVE': qianxin_resolve,
    'ZHENXING': zhenxing,
    'GULI_USE': guli_use, 'GULI_AFTER': guli_after, 'AOSI': aosi,
    'SHANJIA': shanjia,
    'JIEBING': jiebing, 'HANNAN': hannan,
    'HONGDE': hongde, 'DINGPAN': dingpan,
    'FANGHUN_MARK': fanghun_mark, 'FUHAN': fuhan,
}

EXPRESSIONS = {
    'JINGLUE_NONE': jinglue_none,
    'JINGLUE_USE': jinglue_use,
    'JINGLUE_DISCARD': jinglue_discard,
    'JINGLUE_TURN_END': jinglue_turn_end,
    'GULI_READY': guli_ready,
    'HANNAN_READY': hannan_ready,
    'HONGDE_READY': hongde_ready,
    'QIANXIN_READY': qianxin_ready,
    'OTHER_LIVING': other_living,
    'OTHER_WITH_HAND': other_with_hand,
    'LIVING_WITH_HAND': living_with_hand,
}
