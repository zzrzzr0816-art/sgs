"""Executable mechanisms for the 神话再临·山 package.

Rule parameters (which card names, how many cards, which option) live in the
reviewed program body; this module only answers shared world questions and
performs the shared operations those programs ask for.
"""
from .core import RuleError
from .advanced_mechanisms import choose

SLASH = ['杀', '火杀', '雷杀']
BASIC = '基本牌'
EQUIPMENT_CATEGORIES = ['武器', '防具', '坐骑（-1）', '坐骑（+1）']
SLOT_OF = {'武器': 'weapon', '防具': 'armor',
           '坐骑（-1）': 'offensive_mount', '坐骑（+1）': 'defensive_mount'}


def _state(w, owner, sid):
    return w.players[owner].character.skill_state.setdefault(sid, {})


def _card_view(w, event):
    return event.payload.get('card_view') or {}


def red_slash_or_duel(w, ctx, args):
    """The shared "a duel, or a red slash" card predicate."""
    view = _card_view(w, ctx['event'])
    name = view.get('name')
    if name == '决斗':
        return True
    return name in SLASH and view.get('color') == 'red'


def phase_start_event(w, phase):
    """The PHASE_START event of the running phase, if it is still on the stack."""
    for event in reversed(w.event_stack):
        if event.event_type == 'PHASE_START' and event.payload.get('phase') == phase:
            return event
    return None


def discard_phase_cards(w, ctx, args):
    """Cards a player actually discarded during the running DISCARD phase.

    ``zone`` restricts the origin zone (``'HAND'`` for hand cards only, ``None``
    for every origin). Order follows the actual discard order.
    """
    player, zone = args[0], args[1]
    start = None
    for index in range(len(w.events) - 1, -1, -1):
        event = w.events[index]
        if event.event_type == 'PHASE_START':
            if event.payload.get('phase') == 'DISCARD':
                start = index
            break
    if start is None:
        return []
    result = []
    for event in w.events[start:]:
        if event.event_type != 'CARD_MOVE' or event.cancelled:
            continue
        if 'CARD_MOVE_APPLY' not in event.payload.get('timings', []):
            continue
        if event.payload.get('to', [None])[0] != 'DISCARD_PILE' or event.source != player:
            continue
        for uid, origin in event.payload.get('from', {}).items():
            if zone and origin[0] != zone:
                continue
            if uid not in result:
                result.append(uid)
    return result


def use_declared_card(w, owner, sid, name, target, ignore_limit=False,
                      ignore_distance=False, ignore_armor=False):
    """Use a skill-generated card without an owner play phase.

    The permission record is the same contract used by other granted uses: the
    card is virtual, it belongs to this skill, and only the declared exemptions
    are applied. Every other legality rule (target, range, response) still runs.
    """
    virtual = w.virtual_card(name, [])
    virtual.update(category='基本牌', source_skill=sid, rank_verification='pending')
    if ignore_distance:
        virtual['distance_unlimited'] = True
    if ignore_armor:
        virtual['ignore_armor'] = True
    old = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': name,
        'authorized_stage': 'SKILL_REQUEST', 'ignore_limit': ignore_limit,
        'ignore_distance': ignore_distance, 'ignore_armor': ignore_armor}
    try:
        return w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = old


# --- 刘禅 享乐 -------------------------------------------------------------

def xiangle(rt, w, ctx, sid, effect):
    """The slash user must discard a basic card or the slash does nothing here."""
    event = ctx['event']
    source = event.source
    if source not in w.players or not w.players[source].alive:
        event.payload['effect_nullified'] = True
        return
    candidates = [uid for uid in w.cards_in(source, '手牌')
                  if w.effective(uid, 'category', source) == BASIC]
    if candidates:
        answer = choose(w, ctx, sid, 'discard_basic_or_nullify',
                        choice_owner=source, candidates=candidates, target=event.target)
        if answer is not False and answer is not None:
            if answer not in candidates:
                raise RuleError('享乐 discard must be one of the user basic hand cards')
            w.move_cards([answer], 'DISCARD_PILE', reason='discard', actor=source, source_skill=sid)
            return
    event.payload['effect_nullified'] = True


# --- 刘禅 放权 -------------------------------------------------------------

def fangquan_skip(rt, w, ctx, sid, effect):
    w.write_mark(ctx['owner'], sid, 'fangquan', 1)
    w.skip_current_phase(ctx['owner'], skill=sid)


def fangquan_armed(w, ctx, args):
    owner = ctx['owner']
    if w.turn_state['actor'] != owner:
        return False
    return w.read_mark(owner, ctx['skill_id'], 'fangquan') == 1


def fangquan_grant(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('放权 extra turn needs another living character')
    w.write_mark(owner, sid, 'fangquan', 0)
    w.queue_extra_turn(target, source_skill=sid, after_turn=w.turn_state['number'])


# --- 张昭张纮 直谏 ---------------------------------------------------------

def zhijian_place(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = ctx['args'].get('cards') or []
    target = ctx['args'].get('target')
    if len(cards) != 1:
        raise RuleError('直谏 requires exactly one hand equipment card')
    if target not in w.players or not w.players[target].alive:
        raise RuleError('直谏 needs a living recipient')
    uid = cards[0]
    if w.locate(uid) != ('HAND', owner, None):
        raise RuleError('直谏 material must be an own hand card')
    slot = SLOT_OF.get(w.effective(uid, 'category', owner))
    if slot is None:
        raise RuleError('直谏 material must be an equipment card')
    if slot in w.players[target].equipment_slots:
        raise RuleError('直谏 cannot replace an existing equipment card')
    event = w._new('EQUIP', target=target, card=uid,
                   payload={'slot': slot, 'placed_by_skill': sid, 'source': owner}, skill=sid)
    w._stage(event, 'BEFORE_EQUIP')
    if not event.cancelled and w.locate(uid) == ('HAND', owner, None):
        w.move_cards([uid], 'EQUIPMENT', target, reason='skill_equip', actor=owner, source_skill=sid)
        w.players[target].equipment_slots[slot] = uid
        w._stage(event, 'AFTER_EQUIP')
    w._end(event)


# --- 张昭张纮 固政 ---------------------------------------------------------

def guzheng(rt, w, ctx, sid, effect):
    event = ctx['event']
    donor = event.source
    if donor not in w.players:
        return
    hand_cards = discard_phase_cards(w, ctx, [donor, 'HAND'])
    all_cards = discard_phase_cards(w, ctx, [donor, None])
    if not all_cards:
        return
    returned = None
    if hand_cards:
        answer = choose(w, ctx, sid, 'choose_discarded_hand_card',
                        candidates=hand_cards, donor=donor)
        if answer is not False and answer is not None:
            if answer not in hand_cards:
                raise RuleError('固政 must return an actually discarded hand card')
            returned = answer
    if returned is not None:
        w.move_cards([returned], 'HAND', donor, reason='skill_gain', actor=donor, source_skill=sid)
    rest = [uid for uid in all_cards if uid != returned and w.locate(uid)[0] == 'DISCARD_PILE']
    if rest:
        w.move_cards(rest, 'HAND', ctx['owner'], reason='skill_gain', actor=ctx['owner'], source_skill=sid)


# --- 蔡文姬 悲歌 -----------------------------------------------------------

def beige_resolve(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    cards = ctx['args'].get('cards') or []
    if len(cards) != 1:
        raise RuleError('悲歌 requires exactly one hand card')
    card = cards[0]
    if w.locate(card) != ('HAND', owner, None):
        raise RuleError('悲歌 cost must be an own hand card')
    color = w.effective(card, 'color', owner)
    if color not in ('red', 'black'):
        raise RuleError('悲歌 discarded card needs an effective color')
    victim = event.target
    if color == 'black':
        # The generated slash is a normal use: range and armour still apply, so
        # an unreachable or self victim is not a legal activation at all.
        if victim == owner:
            raise RuleError('悲歌 cannot turn into a slash against its own owner')
        if victim not in w.players or not w.players[victim].alive:
            raise RuleError('悲歌 slash needs a living damaged character')
        if w.distance(owner, victim) > w.attack_range(owner):
            raise RuleError('悲歌 slash target is outside the owner attack range')
        if event.payload.get('card_use') is None:
            raise RuleError('悲歌 black branch needs a card-use context')
    w.move_cards([card], 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    if color == 'red':
        if w.players[victim].alive:
            w.draw(victim, 2)
        return
    _state(w, owner, sid).setdefault('queue', {}).setdefault(
        event.payload['card_use'], []).append({'target': victim})


def beige_queued(w, ctx, args):
    state = w.players[ctx['owner']].character.skill_state.get(ctx['skill_id'], {})
    return bool(state.get('queue', {}).get(ctx['event'].event_id))


def beige_flush(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = _state(w, owner, sid)
    queue = state.get('queue', {}).get(ctx['event'].event_id, [])
    if not queue:
        return
    request = queue.pop(0)
    target = request['target']
    if not w.players[owner].alive or target not in w.players or not w.players[target].alive:
        return
    if target == owner:
        return
    use_declared_card(w, owner, sid, '杀', target, ignore_limit=True)


# --- 蔡文姬 断肠 -----------------------------------------------------------

def duanchang(rt, w, ctx, sid, effect):
    event = ctx['event']
    killer = event.source
    if killer not in w.players:
        return
    w.add_modifier(property='card_name_prohibited', player=killer,
                   value={'names': list(effect['names']),
                          'operations': list(effect.get('operations', ['USE', 'PLAY']))},
                   expires='PERMANENT', source_skill=sid)


# --- 孙策 魂姿 / 英魂 ------------------------------------------------------

def awaken_grant(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    delta = effect.get('max_hp', 0)
    if delta:
        w.change_max_hp(owner, delta)
    template_id = w.players[owner].character.template_id
    gained = []
    for skill_id in effect['skills']:
        if skill_id in w.players[owner].character.acquired_skills:
            continue
        w.acquire_skill(owner, w.template_for_skill(skill_id, template_id), skill_id)
        gained.append(skill_id)
    # A skill gained during a timing window may act in that same window.
    for skill_id in gained:
        w.dispatch_gained_skill(ctx['event'], skill_id)


def yinghun(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('英魂 needs another living character')
    lost = rt.eval(effect['lost_hp'], ctx)
    if type(lost) is not int or lost < 1:
        raise RuleError('英魂 requires at least one lost HP')
    mode = choose(w, ctx, sid, 'yinghun_mode', target=target, lost_hp=lost, options=[1, 2],
                  public_context={'target': target, 'lost_hp': lost})
    if mode not in (1, 2):
        raise RuleError('英魂 requires option 1 or option 2')
    draw_count, discard_count = (lost, 1) if mode == 1 else (1, lost)
    ctx['event'].payload['yinghun_mode'] = mode
    w.draw(target, draw_count)
    available = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    count = min(discard_count, len(available))
    if count <= 0:
        return
    picked = choose(w, ctx, sid, 'yinghun_discard', choice_owner=target,
                    target=target, candidates=available, count=count)
    if not isinstance(picked, list) or len(picked) != count or len(set(picked)) != count:
        raise RuleError('英魂 discard must name the required number of distinct cards')
    if any(uid not in available for uid in picked):
        raise RuleError('英魂 discard must use the offered cards')
    w.move_cards(picked, 'DISCARD_PILE', reason='discard', actor=target, source_skill=sid)


EXPRESSIONS = {
    'RED_SLASH_OR_DUEL': red_slash_or_duel,
    'DISCARD_PHASE_CARDS': discard_phase_cards,
    'FANGQUAN_ARMED': fangquan_armed,
    'BEIGE_QUEUED': beige_queued,
}

EFFECTS = {
    'XIANGLE_DEMAND': xiangle,
    'FANGQUAN_SKIP': fangquan_skip,
    'FANGQUAN_GRANT': fangquan_grant,
    'ZHIJIAN_PLACE': zhijian_place,
    'GUZHENG_RETURN': guzheng,
    'BEIGE_RESOLVE': beige_resolve,
    'BEIGE_FLUSH': beige_flush,
    'DUANCHANG_PROHIBIT': duanchang,
    'AWAKEN_GRANT': awaken_grant,
    'YINGHUN_RESOLVE': yinghun,
}


def choice_values(error, ref):
    """Decision schemas owned by this package."""
    request = error.request
    kind = request['type']
    if kind == 'discard_basic_or_nullify':
        return [False] + [ref(uid) for uid in request['candidates']]
    if kind == 'choose_discarded_hand_card':
        return [False] + [ref(uid) for uid in request['candidates']]
    if kind == 'yinghun_mode':
        return list(request['options'])
    if kind == 'yinghun_discard':
        import itertools
        return [[ref(uid) for uid in group]
                for group in itertools.combinations(request['candidates'], request['count'])]
    return None


def requirements(program):
    needs = []
    if program.get('active') and program.get('effects') and any(
            e.get('op') == 'ZHIJIAN_PLACE' for e in program['effects']):
        needs.append({'role': 'SKILL_MATERIAL',
                      'selector': {'categories': EQUIPMENT_CATEGORIES, 'zones': ['HAND']},
                      'ir_path': ['effects'], 'mandatory': False,
                      'conditions': ['OWN_HAND_EQUIPMENT_ONLY', 'RECIPIENT_SLOT_MUST_BE_EMPTY',
                                     'NEVER_REPLACES_EXISTING_EQUIPMENT']})
    return needs
