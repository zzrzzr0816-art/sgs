"""神话再临·雷 系列机制函数：武将牌上的牌、废除装备栏与延迟结算。"""
import itertools

from .advanced_mechanisms import choose
from .core import RuleError

ZONES = ['HAND', 'EQUIPMENT', 'JUDGE']
SLASH = ['杀', '火杀', '雷杀']
EQUIP_CATEGORIES = ['武器', '防具', '坐骑（-1）', '坐骑（+1）']
SLOT_NAMES = {'weapon': '武器栏', 'armor': '防具栏',
              'offensive_mount': '坐骑栏', 'defensive_mount': '坐骑栏'}


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _move_to(w, event):
    return tuple(event.payload.get('to') or ())


def _move_from(w, event):
    return dict(event.payload.get('from') or {})


# --- 周妃 -------------------------------------------------------------------

def liangyin_placed(w, ctx, args):
    to = _move_to(w, ctx['event'])
    if not to or to[0] != 'SPECIAL_ZONE':
        return False
    mine = len(w.cards_in(ctx['owner'], '手牌'))
    return any(pid != ctx['owner'] and len(w.cards_in(pid, '手牌')) > mine
               for pid in _living(w))


def liangyin_gained(w, ctx, args):
    to = _move_to(w, ctx['event'])
    if not to or to[0] != 'HAND' or to[1] is None:
        return False
    if not any(old[0] == 'SPECIAL_ZONE' for old in _move_from(w, ctx['event']).values()):
        return False
    mine = len(w.cards_in(ctx['owner'], '手牌'))
    return any(pid != ctx['owner'] and len(w.cards_in(pid, '手牌')) < mine
               and w.cards_in_zones(pid, ZONES) for pid in _living(w))


def liangyin_draw(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    mine = len(w.cards_in(owner, '手牌'))
    candidates = [pid for pid in _living(w) if len(w.cards_in(pid, '手牌')) > mine]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('良姻 must pick a character with more hand cards')
    w.draw(target, 1, reason='liangyin')


def liangyin_discard(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    mine = len(w.cards_in(owner, '手牌'))
    candidates = [pid for pid in _living(w)
                  if len(w.cards_in(pid, '手牌')) < mine and w.cards_in_zones(pid, ZONES)]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('良姻 must pick a character with fewer hand cards')
    cards = w.cards_in_zones(target, ZONES)
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                 target=target, candidates=cards)
    if uid not in cards:
        raise RuleError('良姻 must name a card to discard')
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=target, source_skill=sid)


def kongsheng_set(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=pool, min=0, max=len(pool))
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or len(set(cards)) != len(cards) or not set(cards) <= set(pool):
        raise RuleError('箜声 requires a subset of own cards')
    if cards:
        w.move_cards(cards, 'SPECIAL_ZONE', owner, reason='kongsheng',
                     actor=owner, source_skill=sid)


def kongsheng_return(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = list(w.cards_in_zones(owner, ['SPECIAL_ZONE']))
    if not cards:
        return
    equipment = [uid for uid in cards if w.effective(uid, 'category', owner) in EQUIP_CATEGORIES]
    rest = [uid for uid in cards if uid not in equipment]
    for uid in equipment:
        if w.locate(uid)[0] != 'SPECIAL_ZONE':
            continue
        w.move_cards([uid], 'PROCESSING', reason='kongsheng_use', actor=owner, source_skill=sid)
        w.equip(owner, uid)
    if rest:
        w.move_cards(rest, 'HAND', owner, reason='kongsheng_return',
                     actor=owner, source_skill=sid)


# --- 张绣 -------------------------------------------------------------------

def xiongluan(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('雄乱 requires another living character')
    slots = ['weapon', 'armor', 'offensive_mount', 'defensive_mount']
    w.add_modifier(property='disabled_equipment_slots', operation='ADD', value=slots,
                   player=owner, expires='PERMANENT', source_skill=sid)
    equipment = list(w.players[owner].equipment_slots.values())
    if equipment:
        w.move_cards([uid for uid in equipment if uid], 'DISCARD_PILE', reason='discard',
                     actor=owner, source_skill=sid)
    w.turn_marks[(owner, sid, 'target')] = (target, w.turn_state['number'])
    w.add_modifier(property='hand_card_use_prohibited', player=target, value=True,
                   expires='TURN_END', source_skill=sid)


def xiongluan_active(w, ctx, args):
    owner = ctx['owner']
    record = w.turn_marks.get((owner, ctx['skill_id'], 'target'))
    return isinstance(record, tuple) and record[1] == w.turn_state['number']


def xiongluan_target(w, ctx, args):
    owner = ctx['owner']
    if not xiongluan_active(w, ctx, args):
        return []
    record = w.turn_marks.get((owner, ctx['skill_id'], 'target'))
    target = record[0]
    return [target] if target in w.players and w.players[target].alive else []


def _use_event(w, event):
    return next((e for e in w.events if e.event_id == event.payload.get('use_id')), None)


def use_targets(w, ctx, args):
    use = _use_event(w, ctx['event'])
    if not use:
        return []
    return list(use.payload.get('targets') or [])


def congjian(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    use = _use_event(w, event)
    targets = list(use.payload.get('targets') or []) if use else []
    others = [pid for pid in targets if pid != owner and pid in w.players and w.players[pid].alive]
    if not others:
        return
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        raise RuleError('从谏 requires one own hand card')
    recipient = choose(w, ctx, sid, 'select_player', candidates=others)
    if recipient not in others:
        raise RuleError('从谏 must pick another target of the same card')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('从谏 requires one own hand card')
    is_equipment = w.effective(uid, 'category', owner) in EQUIP_CATEGORIES
    w.move_cards([uid], 'HAND', recipient, reason='congjian', actor=owner, source_skill=sid)
    w.draw(owner, 2 if is_equipment else 1, reason='congjian')


# --- 诸葛瞻 -----------------------------------------------------------------

def _turn_events(w, owner):
    start = 0
    for index, event in enumerate(w.events):
        if event.event_type == 'TURN_START' and event.source == owner:
            start = index
    return w.events[start:]


def _damaged_this_turn(w, owner):
    return any(e.event_type == 'DAMAGE' and e.source == owner and not e.cancelled
               and e.payload.get('final_amount', 0) > 0 for e in _turn_events(w, owner))


def _discarded_this_turn(w, owner):
    for e in _turn_events(w, owner):
        if e.event_type != 'CARD_MOVE':
            continue
        to = tuple(e.payload.get('to') or ())
        if to[:1] != ('DISCARD_PILE',) or 'discard' not in str(e.payload.get('reason') or ''):
            continue
        if e.source == owner:
            return True
        if any(old[1] == owner for old in dict(e.payload.get('from') or {}).values()):
            return True
    return False


def zuilun(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = w.take_top_cards(effect['count'])
    if not cards:
        return
    conditions = 0
    if _damaged_this_turn(w, owner):
        conditions += 1
    if not _discarded_this_turn(w, owner):
        conditions += 1
    counts = [len(w.cards_in(pid, '手牌')) for pid in _living(w)]
    if counts and len(w.cards_in(owner, '手牌')) <= min(counts):
        conditions += 1
    keep = []
    if conditions > 0:
        answer = choose(w, ctx, sid, 'select_cards', candidates=cards,
                        min=conditions, max=conditions)
        keep = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(keep, list) or len(keep) != conditions or not set(keep) <= set(cards):
            raise RuleError('罪论 must keep one card per satisfied condition')
        w.move_cards(keep, 'HAND', owner, reason='zuilun', actor=owner, source_skill=sid)
    rest = [uid for uid in cards if uid not in keep]
    if rest:
        w.move_cards(rest, 'DRAW_PILE', top=True, reason='zuilun_return',
                     actor=owner, source_skill=sid)
    if conditions > 0:
        return
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('罪论 must pick another living character')
    w.lose_hp(owner, 1)
    if w.players[target].alive:
        w.lose_hp(target, 1, source=owner)


# --- 郝昭 -------------------------------------------------------------------

def zhengu_arm(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('镇骨 requires another living character')
    state = w.players[owner].character.skill_state.setdefault(sid, {'tasks': []})
    state.setdefault('tasks', []).append({'target': target, 'stage': 0})


def _zhengu_adjust(rt, w, ctx, sid, target):
    owner = ctx['owner']
    if target not in w.players or not w.players[target].alive:
        return
    desired = min(len(w.cards_in(owner, '手牌')), 5)
    hand = list(w.cards_in(target, '手牌'))
    if len(hand) < desired:
        w.draw(target, desired - len(hand), reason='zhengu')
        return
    excess = len(hand) - desired
    if excess <= 0:
        return
    picked = choose(w, ctx, sid, 'select_cards', candidates=hand, min=excess, max=excess,
                    choice_owner=target, target=target)
    cards = picked.get('cards') if isinstance(picked, dict) else None
    if not isinstance(cards, list) or len(cards) != excess:
        raise RuleError('镇骨 must name the required hand cards')
    w.move_cards(cards, 'DISCARD_PILE', reason='discard', actor=target, source_skill=sid)


def zhengu_tick(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict):
        return
    actor = w.turn_state.get('actor')
    remaining = []
    for task in list(state.get('tasks') or []):
        target = task.get('target')
        if target not in w.players or not w.players[target].alive:
            continue
        if task.get('stage') == 0 and actor == owner:
            _zhengu_adjust(rt, w, ctx, sid, target)
            task['stage'] = 1
            remaining.append(task)
            continue
        if task.get('stage') == 1 and actor == target:
            _zhengu_adjust(rt, w, ctx, sid, target)
            continue
        remaining.append(task)
    state['tasks'] = remaining


# --- 陆抗 -------------------------------------------------------------------

def qianjie_cancel(rt, w, ctx, sid, effect):
    event = ctx['event']
    if event.payload.get('value') is True:
        event.cancelled = True


def jueyan(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    slots = set(w.disabled_slots(owner))
    options = []
    if 'weapon' not in slots:
        options.append({'mode': 'weapon'})
    if 'armor' not in slots:
        options.append({'mode': 'armor'})
    if {'offensive_mount', 'defensive_mount'} - slots:
        options.append({'mode': 'mount'})
    if not options:
        raise RuleError('决堰 has no equipment slot left to abolish')
    answer = choose(w, ctx, sid, 'jueyan_slot', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode not in ('weapon', 'armor', 'mount'):
        raise RuleError('决堰 requires an equipment slot choice')
    abolished = {'weapon': ['weapon'], 'armor': ['armor'],
                 'mount': ['offensive_mount', 'defensive_mount']}[mode]
    w.add_modifier(property='disabled_equipment_slots', operation='ADD', value=abolished,
                   player=owner, expires='PERMANENT', source_skill=sid)
    equipment = [uid for slot, uid in w.players[owner].equipment_slots.items()
                 if slot in abolished and uid]
    if equipment:
        w.move_cards(equipment, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    if mode == 'weapon':
        w.add_modifier(property='slash_limit', operation='ADD', value=effect['slash_bonus'],
                       player=owner, expires='PHASE_END', source_skill=sid)
    elif mode == 'armor':
        w.draw(owner, effect['draw'], reason='jueyan')
        w.add_modifier(property='hand_limit', operation='ADD', value=effect['hand_limit'],
                       player=owner, expires='TURN_END', source_skill=sid)
    else:
        template_id = w.template_for_skill(effect['lianying_skill'],
                                           '标/谋/陆逊')
        if effect['lianying_skill'] not in w.players[owner].character.acquired_skills:
            w.acquire_skill(owner, template_id, effect['lianying_skill'])
        w.turn_marks[(owner, sid, 'mount')] = w.turn_state['number']


def jueyan_mount(w, ctx, args):
    owner = ctx['owner']
    record = w.turn_marks.get((owner, ctx['skill_id'], 'mount'))
    return isinstance(record, int) and record == w.turn_state['number']


def huairou(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if len(cards) != 1:
        raise RuleError('怀柔 requires exactly one own equipment card')
    uid = cards[0]
    if w.locate(uid)[:2] not in (('HAND', owner), ('EQUIPMENT', owner)):
        raise RuleError('怀柔 requires an own equipment card')
    if w.effective(uid, 'category', owner) not in EQUIP_CATEGORIES:
        raise RuleError('怀柔 requires an equipment card')
    w.move_cards([uid], 'DISCARD_PILE', reason='recast', actor=owner, source_skill=sid)
    w.draw(owner, 1, reason='recast')


EFFECTS = {
    'LIANGYIN_DRAW': liangyin_draw,
    'LIANGYIN_DISCARD': liangyin_discard,
    'KONGSHENG_SET': kongsheng_set,
    'KONGSHENG_RETURN': kongsheng_return,
    'XIONGLUAN': xiongluan,
    'CONGJIAN': congjian,
    'ZUILUN': zuilun,
    'ZHENGU_ARM': zhengu_arm,
    'ZHENGU_TICK': zhengu_tick,
    'QIANJIE_CANCEL': qianjie_cancel,
    'JUEYAN': jueyan,
    'HUAIRUO': huairou,
}

EXPRESSIONS = {
    'LIANGYIN_PLACED': liangyin_placed,
    'LIANGYIN_GAINED': liangyin_gained,
    'XIONGLUAN_ACTIVE': xiongluan_active,
    'XIONGLUAN_TARGET': xiongluan_target,
    'USE_TARGETS': use_targets,
    'JUEYAN_MOUNT': jueyan_mount,
}


def choice_values(error, ref):
    request = error.request
    kind = request['type']
    if kind == 'jueyan_slot':
        return list(request.get('options', []))
    return None
