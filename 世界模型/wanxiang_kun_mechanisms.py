"""万象·坤 技能机制。仅本文件负责该卦机制的实现。"""
from .advanced_mechanisms import choose
from .core import RuleError

SLASH = ('杀', '火杀', '雷杀')
BASIC_NAMES = ('杀', '火杀', '雷杀', '桃', '酒')
EQUIP_CATEGORIES = ('武器', '防具', '坐骑（-1）', '坐骑（+1）', '宝物')
TURBAN = '铃'
YINBING = '引兵'
TRICK_SINGLE_TARGETS = ('决斗', '过河拆桥', '顺手牵羊', '火攻')
DELAYED_TRICKS = ('乐不思蜀', '兵粮寸断', '闪电')


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _state(w, owner, sid):
    data = w.players[owner].character.skill_state.get(sid)
    if not isinstance(data, dict):
        data = {}
        w.players[owner].character.skill_state[sid] = data
    return data


def _special(w, owner, name):
    return list(w.zones.get(('SPECIAL_ZONE', owner, name), []))


def _use_event(w, event):
    use_id = event.payload.get('use_id') if event is not None else None
    if not use_id:
        return None
    return next((item for item in w.events if item.event_id == use_id), None)


def _virtual_view(name, category='基本牌'):
    return {'is_virtual': True, 'name': name, 'category': category,
            'color': None, 'suit': None, 'rank': None}


def _use_permission(w, **values):
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = values
    return previous


# ---------------------------------------------------------------- 何太后

def zhendu(rt, w, ctx, sid, effect):
    """鸩毒：弃一张手牌，令该角色视为使用【酒】；非自己则对其造成1点伤害。"""
    owner = ctx['owner']
    event = ctx['event']
    actor = event.source
    if actor not in w.players or not w.players[actor].alive:
        raise RuleError('鸩毒 needs a living phase character')
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        raise RuleError('鸩毒 requires one hand card')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('鸩毒 discard must be an own hand card')
    w.move_cards([uid], 'DISCARD_PILE', reason='zhendu', actor=owner, source_skill=sid)
    virtual = w.virtual_card('酒', [])
    virtual.update(source_skill=sid, rank_verification='pending')
    previous = _use_permission(w, owner=actor, skill_id=sid, name='酒',
                               authorized_stage='SKILL_REQUEST', ignore_limit=True)
    try:
        w.use_card(actor, virtual, [actor])
    finally:
        w._active_skill_use_permission = previous
    if actor != owner and w.players[actor].alive:
        w.damage(owner, actor, amount=1, skill=sid)


def qiluan_record(rt, w, ctx, sid, effect):
    """戚乱：记录一名其他角色死亡，回合结束后结算摸牌。"""
    owner = ctx['owner']
    event = ctx['event']
    if event.target == owner:
        raise RuleError('戚乱 requires another dead character')
    pending = _state(w, owner, sid).setdefault('pending', [])
    pending.append({'dead': event.target, 'killer': event.source,
                    'turn': w.turn_state['number']})


def qiluan_settle(rt, w, ctx, sid, effect):
    """戚乱：当前回合结束后摸1张；由你击杀则摸3张。"""
    owner = ctx['owner']
    if not w.players[owner].alive:
        return
    state = _state(w, owner, sid)
    pending = [row for row in state.get('pending', [])
               if row.get('turn') == w.turn_state['number']]
    state['pending'] = [row for row in state.get('pending', [])
                        if row.get('turn') != w.turn_state['number']]
    for row in pending:
        w.draw(owner, 3 if row.get('killer') == owner else 1, reason='qiluan')


# ---------------------------------------------------------------- 星甘宁

def _turban_usable(w, owner):
    result = []
    wounded = w.players[owner].hp < w.players[owner].max_hp
    for uid in _special(w, owner, TURBAN):
        name = w.effective(uid, 'name', owner)
        if name not in BASIC_NAMES:
            continue
        if name == '桃' and not wounded:
            continue
        if name in SLASH and not any(pid != owner and w.target_allowed(owner, pid, _virtual_view(name))
                                     for pid in _living(w)):
            continue
        result.append(uid)
    return result


def jinfan_place(rt, w, ctx, sid, effect):
    """锦帆：将任意张手牌置于武将牌上为“铃”，每种花色至多一张。"""
    owner = ctx['owner']
    used = {w.effective(uid, 'suit', owner) for uid in _special(w, owner, TURBAN)}
    candidates = [uid for uid in w.cards_in(owner, '手牌')
                  if w.effective(uid, 'suit', owner) not in used]
    if not candidates:
        raise RuleError('锦帆 has no hand card of an unused suit')
    answer = choose(w, ctx, sid, 'select_cards', candidates=candidates,
                    min=1, max=len(candidates))
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or not cards or not set(cards) <= set(candidates):
        raise RuleError('锦帆 requires own hand cards of unused suits')
    suits = [w.effective(uid, 'suit', owner) for uid in cards]
    if len(set(suits)) != len(suits):
        raise RuleError('锦帆 allows at most one bell per suit')
    w.move_cards(cards, 'SPECIAL_ZONE', owner, special=TURBAN,
                 reason='jinfan', actor=owner, source_skill=sid)


def jinfan_use(rt, w, ctx, sid, effect):
    """锦帆：把一张“铃”当作手牌使用（简化：出牌阶段开始时使用一张基本牌）。"""
    owner = ctx['owner']
    usable = _turban_usable(w, owner)
    if not usable:
        raise RuleError('锦帆 has no usable bell')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=usable)
    if uid not in usable:
        raise RuleError('锦帆 must use an enumerated bell')
    name = w.effective(uid, 'name', owner)
    if name in ('桃', '酒'):
        targets = [owner]
    else:
        targets = [pid for pid in _living(w)
                   if pid != owner and w.target_allowed(owner, pid, _virtual_view(name))]
        if not targets:
            raise RuleError('锦帆 slash has no legal target')
        target = choose(w, ctx, sid, 'select_player', candidates=targets)
        if target not in targets:
            raise RuleError('锦帆 requires an enumerated target')
        targets = [target]
    if name == '杀':
        w.grant_rule_charge(owner, 'card_count_exempt', 1)
        w.grant_rule_charge(owner, 'slash_limit_unlimited', 1)
    previous = _use_permission(w, owner=owner, skill_id=sid, uid=uid,
                               authorized_stage='SKILL_REQUEST',
                               allowed_material_zones=['SPECIAL_ZONE'],
                               ignore_distance=True, ignore_armor=True)
    try:
        w.use_card(owner, uid, targets)
    except Exception:
        if name == '杀':
            w.clear_rule_charge(owner, 'card_count_exempt')
            w.clear_rule_charge(owner, 'slash_limit_unlimited')
        raise
    finally:
        w._active_skill_use_permission = previous


def jinfan_leave_gain(rt, w, ctx, sid, effect):
    """锦帆：铃离开武将牌上时，从牌堆获得一张同花色的牌。"""
    owner = ctx['owner']
    event = ctx['event']
    if not w.players[owner].alive:
        return
    left = [uid for uid, origin in (event.payload.get('from') or {}).items()
            if tuple(origin) == ('SPECIAL_ZONE', owner, TURBAN)]
    for uid in left:
        if uid not in w.cards:
            continue
        suit = w.cards[uid].printed_suit
        pile = w.zones.get(('DRAW_PILE', None, None), [])
        found = next((card for card in pile if w.cards[card].printed_suit == suit), None)
        if found:
            w.move_cards([found], 'HAND', owner, reason='jinfan_suit_gain',
                         actor=owner, source_skill=sid)


def sheque(rt, w, ctx, sid, effect):
    """射却：对其他角色的准备阶段使用一张无视距离和防具的【杀】。"""
    owner = ctx['owner']
    target = ctx['event'].source
    if target not in w.players or not w.players[target].alive:
        raise RuleError('射却 needs a living phase character')
    hand = [uid for uid in w.cards_in(owner, '手牌')
            if w.effective(uid, 'name', owner) in SLASH]
    if not hand:
        raise RuleError('射却 requires a slash in hand')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('射却 must use an enumerated slash')
    previous = _use_permission(w, owner=owner, skill_id=sid, uid=uid,
                               authorized_stage='SKILL_REQUEST',
                               ignore_distance=True, ignore_armor=True)
    try:
        w.use_card(owner, uid, [target])
    finally:
        w._active_skill_use_permission = previous


# ---------------------------------------------------------------- 星黄忠

def shidi_no_dodge(rt, w, ctx, sid, effect):
    """势敌：黑色【杀】不可被响应。"""
    event = ctx['event']
    view = event.payload.get('card_view') or {}
    if view.get('color') != 'black':
        return
    event.payload['no_dodge'] = True


def shidi_red_draw(rt, w, ctx, sid, effect):
    """势敌：回合外受到红色【杀】伤害后摸一张牌。"""
    owner = ctx['owner']
    if not w.players[owner].alive:
        return
    w.draw(owner, 1, reason='shidi')


def yishi(rt, w, ctx, sid, effect):
    """义释：令此伤害-1；目标有装备则获得其一张装备牌，否则弃其一张牌并摸一张。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    equip = list(w.cards_in_zones(target, ['EQUIPMENT']))
    if equip:
        uid = choose(w, ctx, sid, 'select_skill_card', target=target, candidates=equip)
        if uid not in equip:
            raise RuleError('义释 must gain an enumerated equipment card')
        event.payload['amount'] = max(0, event.payload['amount'] - 1)
        w.move_cards([uid], 'HAND', owner, reason='yishi', actor=owner, source_skill=sid)
        return
    cards = list(w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE']))
    if not cards:
        raise RuleError('义释 needs a card on the target')
    uid = choose(w, ctx, sid, 'select_skill_card', target=target, candidates=cards)
    if uid not in cards:
        raise RuleError('义释 must discard an enumerated card')
    event.payload['amount'] = max(0, event.payload['amount'] - 1)
    w.move_cards([uid], 'DISCARD_PILE', reason='yishi', actor=owner, source_skill=sid)
    w.draw(owner, 1, reason='yishi')


def qishe(rt, w, ctx, sid, effect):
    """骑射：将一张装备牌当【酒】或任意【杀】使用。"""
    owner = ctx['owner']
    cards = ctx['args'].get('cards') or []
    reward = ctx['args'].get('reward') or {}
    name = reward.get('name')
    targets = list(reward.get('targets') or [])
    if len(cards) != 1 or name not in ('杀', '火杀', '雷杀', '酒'):
        raise RuleError('骑射 requires one equipment card and a declared output')
    uid = cards[0]
    if w.locate(uid)[1] != owner or w.effective(uid, 'category', owner) not in EQUIP_CATEGORIES:
        raise RuleError('骑射 material must be own equipment card')
    if name == '酒':
        targets = [owner]
    elif len(targets) != 1 or targets[0] == owner or targets[0] not in w.players \
            or not w.players[targets[0]].alive:
        raise RuleError('骑射 slash requires one living other target')
    w.move_cards([uid], 'DISCARD_PILE', reason='qishe', actor=owner, source_skill=sid)
    virtual = w.virtual_card(name, [])
    virtual.update(source_skill=sid, rank_verification='pending')
    previous = _use_permission(w, owner=owner, skill_id=sid, name=name,
                               authorized_stage='SKILL_REQUEST', ignore_limit=True)
    try:
        w.use_card(owner, virtual, targets)
    finally:
        w._active_skill_use_permission = previous


# ---------------------------------------------------------------- 甘夫人

def shushen(rt, w, ctx, sid, effect):
    """淑慎：令一名其他角色回复1点体力，或与其各摸一张牌。"""
    owner = ctx['owner']
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        raise RuleError('淑慎 needs another living character')
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('淑慎 requires an enumerated character')
    options = [{'mode': 'draw'}]
    if w.players[target].hp < w.players[target].max_hp:
        options.insert(0, {'mode': 'recover'})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'recover':
        w.recover(target, 1, source=owner)
    elif mode == 'draw':
        w.draw(owner, 1, reason='shushen')
        w.draw(target, 1, reason='shushen')
    else:
        raise RuleError('淑慎 requires recover or draw')


def shenzhi(rt, w, ctx, sid, effect):
    """神智：弃一张手牌并回复1点体力。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    if not hand or len(hand) <= w.players[owner].hp:
        raise RuleError('神智 requires more hand cards than hp')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('神智 must discard an enumerated hand card')
    w.move_cards([uid], 'DISCARD_PILE', reason='shenzhi', actor=owner, source_skill=sid)
    w.recover(owner, 1, source=owner)


# ---------------------------------------------------------------- 祖茂

def yinbing_place(rt, w, ctx, sid, effect):
    """引兵：将任意张非基本牌置于武将牌上为“引兵”。"""
    owner = ctx['owner']
    candidates = [uid for uid in w.cards_in(owner, '手牌')
                  if w.effective(uid, 'category', owner) != '基本牌']
    if not candidates:
        raise RuleError('引兵 requires a non-basic hand card')
    answer = choose(w, ctx, sid, 'select_cards', candidates=candidates,
                    min=1, max=len(candidates))
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or not cards or not set(cards) <= set(candidates):
        raise RuleError('引兵 requires own non-basic hand cards')
    w.move_cards(cards, 'SPECIAL_ZONE', owner, special=YINBING,
                 reason='yinbing', actor=owner, source_skill=sid)


def yinbing_loss_draw(rt, w, ctx, sid, effect):
    """引兵：受到【杀】或【决斗】伤害后移去一张“引兵”并摸一张牌。"""
    owner = ctx['owner']
    cards = _special(w, owner, YINBING)
    if not cards:
        raise RuleError('引兵 has no card to remove')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=cards)
    if uid not in cards:
        raise RuleError('引兵 must remove an enumerated card')
    w.move_cards([uid], 'DISCARD_PILE', reason='yinbing', actor=owner, source_skill=sid)
    w.draw(owner, 1, reason='yinbing')


def juedi(rt, w, ctx, sid, effect):
    """绝地：移去全部“引兵”后摸至体力上限，或交给体力不大于你的其他角色。"""
    owner = ctx['owner']
    cards = _special(w, owner, YINBING)
    if not cards:
        raise RuleError('绝地 requires yinbing cards')
    targets = [pid for pid in _living(w)
               if pid != owner and w.players[pid].hp <= w.players[owner].hp]
    options = [{'mode': 1}]
    if targets:
        options.append({'mode': 2})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 2:
        target = choose(w, ctx, sid, 'select_player', candidates=targets)
        if target not in targets:
            raise RuleError('绝地 requires an enumerated character')
        count = len(cards)
        w.move_cards(cards, 'HAND', target, reason='juedi_give',
                     actor=owner, source_skill=sid)
        w.recover(owner, 1, source=owner)
        w.draw(owner, count, reason='juedi')
    elif mode == 1:
        w.move_cards(cards, 'DISCARD_PILE', reason='juedi', actor=owner, source_skill=sid)
        need = max(0, w.players[owner].max_hp - len(w.cards_in(owner, '手牌')))
        if need:
            w.draw(owner, need, reason='juedi')
    else:
        raise RuleError('绝地 requires an enumerated option')


# ---------------------------------------------------------------- 董允

def bingzheng(rt, w, ctx, sid, effect):
    """秉正：令一名角色弃一张手牌或摸一张牌；其手牌数等于体力时你摸一张并可交牌。"""
    owner = ctx['owner']
    targets = _living(w)
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('秉正 requires an enumerated character')
    hand = list(w.cards_in(target, '手牌'))
    options = [{'mode': 'draw'}]
    if hand:
        options.insert(0, {'mode': 'discard'})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'discard':
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                     target=target, candidates=hand)
        if uid not in hand:
            raise RuleError('秉正 requires an enumerated hand card')
        w.move_cards([uid], 'DISCARD_PILE', reason='bingzheng', actor=owner, source_skill=sid)
    elif mode == 'draw':
        w.draw(target, 1, reason='bingzheng')
    else:
        raise RuleError('秉正 requires discard or draw')
    if len(w.cards_in(target, '手牌')) != w.players[target].hp:
        return
    w.draw(owner, 1, reason='bingzheng')
    mine = list(w.cards_in(owner, '手牌'))
    if not mine:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'give'}, {'mode': 'keep'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'give':
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=mine)
    if uid not in mine:
        raise RuleError('秉正 must give an enumerated hand card')
    w.move_cards([uid], 'HAND', target, reason='bingzheng_give', actor=owner, source_skill=sid)


def _emit_added_target(w, use, target):
    """为舍宴新增的目标补发“成为目标”时点，使其正常触发相关技能。"""
    view = use.payload.get('card_view') or {}
    event = w._new('TARGET', use.source, target,
                   {'use_id': use.event_id, 'card_view': view}, use.card)
    w.event_stack.append(event)
    try:
        for stage in ('TARGET_SELECTED', 'TARGET_SPECIFYING', 'TARGET_VALIDATE',
                      'BECOME_TARGET_CONFIRMING', 'TARGET_CONFIRMED', 'BECOME_TARGET',
                      'AFTER_TARGET_SPECIFIED', 'AFTER_BECOME_TARGET'):
            w._stage(event, stage)
    finally:
        if w.event_stack and w.event_stack[-1] is event:
            w.event_stack.pop()
    w._end(event)


def sheyan(rt, w, ctx, sid, effect):
    """舍宴：为此普通锦囊增加或减少一个目标（至少保留一个）。"""
    owner = ctx['owner']
    event = ctx['event']
    use = _use_event(w, event)
    if use is None:
        raise RuleError('舍宴 requires the enclosing card use')
    pending = w.pending_uses.get(use.event_id)
    if not isinstance(pending, dict):
        raise RuleError('舍宴 requires a resolving trick')
    remaining = list(pending.get('remaining_targets') or [])
    current = pending.get('target')
    already = ([current] if current else []) + remaining
    candidates = [pid for pid in _living(w)
                  if pid != owner and pid not in already]
    options = []
    if remaining:
        options.append({'mode': 'reduce'})
    if candidates:
        options.append({'mode': 'add'})
    if not options:
        raise RuleError('舍宴 has no legal adjustment')
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'add':
        view = dict(use.payload.get('card_view') or {}, is_virtual=True,
                    subcards=list(use.payload.get('subcards') or []))
        legal = [pid for pid in candidates
                 if w.target_allowed(owner, pid, view)]
        if not legal:
            raise RuleError('舍宴 added target is prohibited')
        target = choose(w, ctx, sid, 'select_player', candidates=legal)
        if target not in legal:
            raise RuleError('舍宴 requires an enumerated character')
        pending.setdefault('remaining_targets', []).append(target)
        use.payload.setdefault('targets', []).append(target)
        _emit_added_target(w, use, target)
    elif mode == 'reduce':
        living = [pid for pid in remaining if w.players[pid].alive]
        if not living:
            raise RuleError('舍宴 has no removable target')
        target = choose(w, ctx, sid, 'select_player', candidates=living)
        if target not in living:
            raise RuleError('舍宴 requires an enumerated character')
        pending['remaining_targets'].remove(target)
        if target in use.payload.get('targets', []):
            use.payload['targets'].remove(target)
    else:
        raise RuleError('舍宴 requires an enumerated option')


# ---------------------------------------------------------------- 赵统赵广

def yizan(rt, w, ctx, sid, effect):
    """翊赞（二级）：将一张基本牌当任意基本牌使用。"""
    owner = ctx['owner']
    cards = ctx['args'].get('cards') or []
    reward = ctx['args'].get('reward') or {}
    name = reward.get('name')
    targets = list(reward.get('targets') or [])
    if len(cards) != 1 or name not in BASIC_NAMES:
        raise RuleError('翊赞 requires one basic card and a declared output')
    uid = cards[0]
    if w.locate(uid)[1] != owner or w.effective(uid, 'category', owner) != '基本牌':
        raise RuleError('翊赞 material must be an own basic card')
    if name in ('桃', '酒'):
        targets = [owner]
    elif len(targets) != 1 or targets[0] == owner or not w.players.get(targets[0], None) \
            or not w.players[targets[0]].alive:
        raise RuleError('翊赞 slash requires one living other target')
    # 裁定：材料按转化牌处理（作为虚拟牌子牌），不先弃置。
    virtual = w.virtual_card(name, [uid])
    virtual.update(source_skill=sid, rank_verification='pending')
    previous = _use_permission(w, owner=owner, skill_id=sid, name=name,
                               authorized_stage='SKILL_REQUEST', ignore_limit=True)
    try:
        w.use_card(owner, virtual, targets)
    finally:
        w._active_skill_use_permission = previous
    state = _state(w, owner, sid)
    state['uses'] = state.get('uses', 0) + 1


def longyuan_awaken(rt, w, ctx, sid, effect):
    """龙渊：累计发动三次翊赞后完成觉醒。"""
    owner = ctx['owner']
    if not w.players[owner].alive:
        return
    _state(w, owner, sid)['awakened'] = True


# ---------------------------------------------------------------- 马云騄

def fengpo(rt, w, ctx, sid, effect):
    """凤魄：观看目标手牌，摸X张或令此牌伤害+X（X为方块手牌数，至少1）。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    use = _use_event(w, event)
    if use is None:
        raise RuleError('凤魄 requires the enclosing card use')
    hand = list(w.cards_in(target, '手牌'))
    if not hand:
        raise RuleError('凤魄 requires a target with hand cards')
    reveal = w._new('PRIVATE_VIEW', source=owner,
                    payload={'cards': hand, 'visible_to': [owner]}, skill=sid)
    w._stage(reveal, 'PRIVATE_VIEW')
    w._end(reveal)
    diamonds = sum(1 for uid in hand if w.effective(uid, 'suit', target) == 'diamond')
    amount = max(1, diamonds)
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'draw'}, {'mode': 'damage'}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'draw':
        w.draw(owner, amount, reason='fengpo')
    elif mode == 'damage':
        _state(w, owner, sid).setdefault('bonus', {})[use.event_id] = amount
    else:
        raise RuleError('凤魄 requires draw or damage')


def fengpo_bonus(rt, w, ctx, sid, effect):
    """凤魄：把记录的加伤值结算到本牌造成的伤害上。"""
    owner = ctx['owner']
    event = ctx['event']
    state = _state(w, owner, sid)
    bonus = state.get('bonus') or {}
    amount = bonus.pop(event.payload.get('card_use'), None)
    if amount:
        event.payload['amount'] += amount
    state['bonus'] = bonus


# ---------------------------------------------------------------- 表达式

def _jinfan_place_ready(w, ctx, args):
    owner = args[0]
    used = {w.effective(uid, 'suit', owner) for uid in _special(w, owner, TURBAN)}
    return any(w.effective(uid, 'suit', owner) not in used
               for uid in w.cards_in(owner, '手牌'))


def _jinfan_leave_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None:
        return False
    return any(tuple(origin) == ('SPECIAL_ZONE', owner, TURBAN)
               for origin in (event.payload.get('from') or {}).values())


def _jinfan_use_ready(w, ctx, args):
    return bool(_turban_usable(w, args[0]))


def _has_non_basic_hand(w, ctx, args):
    owner = args[0]
    return any(w.effective(uid, 'category', owner) != '基本牌'
               for uid in w.cards_in(owner, '手牌'))


def _yinbing_count(w, ctx, args):
    return len(_special(w, args[0], YINBING))


def _has_slash_in_hand(w, ctx, args):
    owner = args[0]
    return any(w.effective(uid, 'name', owner) in SLASH
               for uid in w.cards_in(owner, '手牌'))


def _qiluan_pending(w, ctx, args):
    owner = args[0]
    state = w.players[owner].character.skill_state.get(args[1] if len(args) > 1 else '')
    if not isinstance(state, dict):
        return False
    return any(row.get('turn') == w.turn_state['number']
               for row in state.get('pending', []))


def _yishi_ready(w, ctx, args):
    event = ctx.get('event')
    if event is None or event.target not in w.players:
        return False
    if w.cards_in_zones(event.target, ['EQUIPMENT']):
        return True
    return bool(w.cards_in_zones(event.target, ['HAND', 'EQUIPMENT', 'JUDGE']))


def _yizan_count(w, ctx, args):
    owner = args[0]
    state = w.players[owner].character.skill_state.get(args[1]) if len(args) > 1 else None
    if not isinstance(state, dict):
        return 0
    return state.get('uses', 0)


def _longyuan_ready(w, ctx, args):
    owner, yizan_sid, sid = args[0], args[1], args[2]
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict) or state.get('awakened'):
        return False
    yizan = w.players[owner].character.skill_state.get(yizan_sid)
    return isinstance(yizan, dict) and yizan.get('uses', 0) >= 3


def _fengpo_ready(w, ctx, args):
    event = ctx.get('event')
    if event is None:
        return False
    use = _use_event(w, event)
    if use is None:
        return False
    view = use.payload.get('card_view') or {}
    if view.get('name') not in ('杀', '火杀', '雷杀', '决斗'):
        return False
    # 裁定：每回合只有第一张【杀】/【决斗】触发，后续的同类牌不再触发。
    for item in w.events:
        if item.event_type != 'CARD_USE' or item.cancelled or item.source != use.source:
            continue
        if item.event_id == use.event_id:
            break
        other = item.payload.get('card_view') or {}
        if other.get('name') in ('杀', '火杀', '雷杀', '决斗'):
            return False
    targets = list(use.payload.get('targets') or [])
    if len(targets) != 1 or targets[0] != event.target:
        return False
    return bool(w.cards_in(event.target, '手牌'))


def _fengpo_bonus_ready(w, ctx, args):
    owner, sid = args[0], args[1]
    event = ctx.get('event')
    if event is None:
        return False
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict):
        return False
    return event.payload.get('card_use') in (state.get('bonus') or {})


def _yinbing_damage_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.target != owner:
        return False
    name = (event.payload.get('card_view') or {}).get('name')
    return name in SLASH + ('决斗',) and bool(_special(w, owner, YINBING))


def _sheyan_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.target != owner:
        return False
    use = _use_event(w, event)
    if use is None:
        return False
    view = use.payload.get('card_view') or {}
    if view.get('category') != '锦囊牌' or view.get('name') in DELAYED_TRICKS:
        return False
    pending = w.pending_uses.get(use.event_id)
    if not isinstance(pending, dict):
        return False
    return True


EXPRESSIONS = {
    'JINFAN_PLACE_READY': _jinfan_place_ready,
    'JINFAN_LEAVE_READY': _jinfan_leave_ready,
    'JINFAN_USE_READY': _jinfan_use_ready,
    'HAS_NON_BASIC_HAND': _has_non_basic_hand,
    'YINBING_COUNT': _yinbing_count,
    'HAS_SLASH_IN_HAND': _has_slash_in_hand,
    'QILUAN_PENDING': _qiluan_pending,
    'YISHI_READY': _yishi_ready,
    'YIZAN_COUNT': _yizan_count,
    'LONGYUAN_READY': _longyuan_ready,
    'FENGPO_READY': _fengpo_ready,
    'FENGPO_BONUS_READY': _fengpo_bonus_ready,
    'YINBING_DAMAGE_READY': _yinbing_damage_ready,
    'SHEYAN_READY': _sheyan_ready,
    'ALWAYS': lambda w, ctx, args: True,
}

EFFECTS = {
    'ZHENDU': zhendu,
    'QILUAN_RECORD': qiluan_record,
    'QILUAN_SETTLE': qiluan_settle,
    'JINFAN_PLACE': jinfan_place,
    'JINFAN_USE': jinfan_use,
    'JINFAN_LEAVE_GAIN': jinfan_leave_gain,
    'SHEQUE': sheque,
    'SHIDI_NO_DODGE': shidi_no_dodge,
    'SHIDI_RED_DRAW': shidi_red_draw,
    'YISHI': yishi,
    'QISHE': qishe,
    'SHUSHEN': shushen,
    'SHENZHI': shenzhi,
    'YINBING_PLACE': yinbing_place,
    'YINBING_LOSS_DRAW': yinbing_loss_draw,
    'JUEDI': juedi,
    'BINGZHENG': bingzheng,
    'SHEYAN': sheyan,
    'YIZAN': yizan,
    'LONGYUAN_AWAKEN': longyuan_awaken,
    'FENGPO': fengpo,
    'FENGPO_BONUS': fengpo_bonus,
}


def active_options(w, owner, sid, program):
    """装备牌转化/基本牌转化的主动选项（仅本卦声明了对应输出的技能）。"""
    outputs = program.get('equip_virtual_outputs')
    if outputs:
        result = []
        materials = [uid for uid in w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
                     if w.effective(uid, 'category', owner) in EQUIP_CATEGORIES]
        for uid in materials:
            for name in outputs:
                if name == '酒':
                    result.append({'cards': [uid], 'reward': {'name': name, 'targets': [owner]}})
                    continue
                for target in _living(w):
                    if target == owner:
                        continue
                    result.append({'cards': [uid],
                                   'reward': {'name': name, 'targets': [target]}})
        return result
    outputs = program.get('basic_virtual_outputs')
    if outputs:
        result = []
        materials = [uid for uid in w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
                     if w.effective(uid, 'category', owner) == '基本牌']
        for uid in materials:
            for name in outputs:
                if name in ('桃', '酒'):
                    result.append({'cards': [uid], 'reward': {'name': name, 'targets': [owner]}})
                    continue
                for target in _living(w):
                    if target == owner:
                        continue
                    result.append({'cards': [uid],
                                   'reward': {'name': name, 'targets': [target]}})
        return result
    return None
