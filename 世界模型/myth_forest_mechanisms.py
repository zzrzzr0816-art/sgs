"""Executable mechanisms for the 神话再临·林 package.

Rule parameters (which card names, how many cards, which option) live in the
reviewed program body; this module only answers shared world questions and
performs the shared operations those programs ask for.
"""
import itertools

from .core import RuleError
from .advanced_mechanisms import choose

SLASH = ['杀', '火杀', '雷杀']
BASIC = '基本牌'


def _state(w, owner, sid):
    return w.players[owner].character.skill_state.setdefault(sid, {})


def _card_view(event):
    return event.payload.get('card_view') or {}


# ---------------------------------------------------------------- 孟获 祸首

def nanman_immune(w, ctx, args):
    """Card names whose effect is void on the owner (祸首)."""
    return ['南蛮入侵']


def nanman_damage_boost(rt, w, ctx, sid, effect):
    """A paid hand card raises the running 南蛮入侵 damage by one."""
    event = ctx['event']
    if event.payload.get('card_view', {}).get('name') != '南蛮入侵':
        raise RuleError('祸首 bonus requires a 南蛮入侵 damage event')
    event.payload['amount'] += 1
    event.payload.setdefault('damage_bonus_sources', []).append(sid)


# ---------------------------------------------------------------- 孟获 再起

def zaiqi_reveal(rt, w, ctx, sid, effect):
    """Replace the phase draw with a colour harvest of x+1 revealed cards."""
    owner = ctx['owner']
    state = _state(w, owner, sid)
    count = state.get('count', 0)
    if count >= 7:
        raise RuleError('再起 activation quota exhausted')
    # The phase draw is replaced, not skipped: the DRAW phase itself still runs.
    ctx['event'].payload['phase_draw_replaced'] = True
    if 'revealed' not in state:
        cards = w.take_top_cards(count + 1, reason='zaiqi_reveal')
        state['revealed'] = list(cards)
        if cards:
            reveal = w._new('CARD_REVEAL', source=owner,
                            payload={'cards': list(cards), 'visible_to': list(w.players)},
                            skill=sid)
            w._stage(reveal, 'CARD_REVEALED')
            w._end(reveal)
    cards = list(state['revealed'])
    color = choose(w, ctx, sid, 'choose_color', colors=['red', 'black'])
    if color not in ('red', 'black'):
        raise RuleError('再起 requires a red or black colour')
    gained = [uid for uid in cards if w.effective(uid, 'color', owner) == color]
    rest = [uid for uid in cards if uid not in gained]
    if gained:
        w.move_cards(gained, 'HAND', owner, reason='zaiqi_gain', actor=owner, source_skill=sid)
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='zaiqi_rest', actor=owner, source_skill=sid)
    state.pop('revealed', None)
    state['count'] = count + 1
    ctx['event'].payload['zaiqi_count'] = count + 1


def zaiqi_available(w, ctx, args):
    return _state(w, ctx['owner'], ctx['skill_id']).get('count', 0) < 7


# ---------------------------------------------------------------- 贾诩 完杀

def wansha_lose_hp(rt, w, ctx, sid, effect):
    """The PLAY phase start: one wounded-capable target loses one HP."""
    owner = ctx['owner']
    if w.turn_state.get('actor') != owner:
        return
    candidates = [p for p, entity in w.players.items() if entity.alive and entity.hp > 1]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'wansha_target', candidates=candidates)
    if target is False:
        from .standard_runtime import SkillChoiceRequired
        raise SkillChoiceRequired(owner, sid, ctx['event'],
            {'type': 'wansha_target', 'skill_owner': owner,
             'candidates': list(candidates)}, world=w)
    if target not in candidates:
        raise RuleError('完杀 requires a living target above one HP')
    state = _state(w, owner, sid)
    state['target'] = target
    w.lose_hp(target, 1, source=owner)


def wansha_recover(rt, w, ctx, sid, effect):
    """The PLAY phase end: the same target recovers the lost HP."""
    owner = ctx['owner']
    state = _state(w, owner, sid)
    target = state.pop('target', None)
    if target is None or target not in w.players or not w.players[target].alive:
        return
    w.recover(target, 1, source=owner)


def wansha_prohibition(w, ctx, args):
    """Turn-scoped ban on using 桃 by non-dying other players."""
    return {'names': ['桃'], 'operations': ['USE'],
            'owner_turn_only': True, 'other_players_only': True, 'except_dying': True}


# ---------------------------------------------------------------- 贾诩 乱武

def luanwu_pending(w, ctx, args):
    return bool(_state(w, ctx['owner'], ctx['skill_id']).get('queue'))


def _use_permission(actor, sid, uid):
    """Authorize a card use that the skill, not the actor's own turn, requests."""
    return {'owner': actor, 'skill_id': sid, 'authorized_stage': 'SKILL_REQUEST',
            'uid': uid, 'ignore_limit': True}


def luanwu_choices(w, actor, owner, sid):
    """Legal answers for one 乱武 participant.

    Option one is a real use of a hand 杀 against the nearest other character
    that is not 贾诩; option two is losing one HP. A participant without a
    usable 杀 can only lose HP.
    """
    from .agent_api import target_sets, fork
    options = [{'mode': 'lose_hp'}]
    others = [p for p in w.players if p not in (actor, owner) and w.players[p].alive]
    if not others:
        return options
    nearest = min(w.distance(actor, t) for t in others)
    allowed = {t for t in others if w.distance(actor, t) == nearest}
    for uid in w.cards_in(actor, '手牌'):
        if w.effective(uid, 'name', actor) not in SLASH:
            continue
        for targets in target_sets(w, actor, '杀', [uid]):
            if not set(targets) <= allowed:
                continue
            probe = fork(w)
            probe._active_skill_use_permission = _use_permission(actor, sid, uid)
            try:
                probe.use_card(actor, uid, targets)
            except RuleError:
                continue
            options.append({'mode': 'slash', 'card': uid, 'targets': targets})
    return options


def luanwu_resolve(rt, w, ctx, sid, effect):
    """Every character chooses: use a 杀 on the nearest other, or lose one HP."""
    owner = ctx['owner']
    state = _state(w, owner, sid)
    if 'queue' not in state:
        state['queue'] = [p for p in w.seat_order if p != owner and w.players[p].alive]
        state['done'] = []
    while state['queue']:
        actor = state['queue'][0]
        if not w.players[actor].alive:
            state['queue'].pop(0)
            continue
        options = luanwu_choices(w, actor, owner, sid)
        answer = choose(w, ctx, sid, 'luanwu_choice', choice_owner=actor,
                        actor=actor, options=options)
        if answer not in options:
            raise RuleError('乱武 answer is not one of the enumerated options')
        if answer['mode'] == 'lose_hp':
            state['queue'].pop(0)
            state['done'].append({'player': actor, 'mode': 'lose_hp'})
            w.lose_hp(actor, 1, source=owner)
            continue
        state['queue'].pop(0)
        state['done'].append({'player': actor, 'mode': 'slash', 'card': answer['card'],
                              'targets': list(answer['targets'])})
        before = w.pending_ids()
        old = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = _use_permission(actor, sid, answer['card'])
        try:
            w.use_card(actor, answer['card'], answer['targets'])
        finally:
            w._active_skill_use_permission = old
        # The 杀 may wait for a 闪; the CARD_USE_END listener resumes the queue.
        if w.resolution_stack or w.pending_ids() - before:
            return
    state.pop('queue', None)


def luanwu_done(w, ctx, args):
    return {'queue': [], 'done': []}


# ---------------------------------------------------------------- 鲁肃 好施

def haoshi_give(rt, w, ctx, sid, effect):
    """Draw two extra cards, then hand half the excess to the poorest player."""
    owner = ctx['owner']
    state = _state(w, owner, sid)
    if not state.get('drawn'):
        w.draw(owner, 2, reason='haoshi_extra')
        state['drawn'] = True
    hand = w.cards_in(owner, '手牌')
    if len(hand) <= 5:
        state.pop('drawn', None)
        return
    count = len(hand) // 2
    others = [p for p in w.seat_order if p != owner and w.players[p].alive]
    if not others:
        state.pop('drawn', None)
        return
    fewest = min(len(w.cards_in(p, '手牌')) for p in others)
    candidates = [p for p in others if len(w.cards_in(p, '手牌')) == fewest]
    if len(candidates) == 1:
        target = candidates[0]
    else:
        target = choose(w, ctx, sid, 'haoshi_recipient', candidates=candidates)
        if target not in candidates:
            raise RuleError('好施 recipient must have the fewest hand cards')
    for _ in range(count):
        remaining = w.cards_in(owner, '手牌')
        if not remaining:
            break
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=remaining)
        if uid not in remaining:
            raise RuleError('好施 must hand over own hand cards')
        w.move_cards([uid], 'HAND', target, reason='haoshi_give', actor=owner, source_skill=sid)
    state.pop('drawn', None)
    ctx['event'].payload['haoshi_recipient'] = target


# ---------------------------------------------------------------- 鲁肃 缔盟

def dimeng_legal(w, ctx, args):
    owner = ctx['owner']
    others = [p for p in w.players if p != owner and w.players[p].alive]
    hand = len(w.cards_in(owner, '手牌'))
    return any(abs(len(w.cards_in(a, '手牌')) - len(w.cards_in(b, '手牌'))) <= hand
               for a, b in itertools.combinations(others, 2))


def dimeng_swap(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    targets = list(ctx['args'].get('target') or [])
    if len(targets) != 2 or len(set(targets)) != 2 or owner in targets:
        raise RuleError('缔盟 requires two different other players')
    a, b = targets
    for pid in (a, b):
        if pid not in w.players or not w.players[pid].alive:
            raise RuleError('缔盟 target must be living')
    diff = abs(len(w.cards_in(a, '手牌')) - len(w.cards_in(b, '手牌')))
    if len(w.cards_in(owner, '手牌')) < diff:
        raise RuleError('缔盟 requires enough own hand cards to pay the difference')
    w.swap_hands(a, b, skill=sid)
    for _ in range(diff):
        remaining = w.cards_in(owner, '手牌')
        if not remaining:
            break
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=remaining)
        if uid not in remaining:
            raise RuleError('缔盟 cost must be own hand cards')
        w.move_cards([uid], 'DISCARD_PILE', reason='dimeng_cost', actor=owner, source_skill=sid)
    ctx['event'].payload['dimeng_difference'] = diff


EXPRESSIONS = {
    'ZAIQI_AVAILABLE': zaiqi_available,
    'WANSHA_PROHIBITION': wansha_prohibition,
    'LUANWU_PENDING': luanwu_pending,
    'DIMENG_LEGAL': dimeng_legal,
}

EFFECTS = {
    'NANMAN_DAMAGE_BOOST': nanman_damage_boost,
    'ZAIQI_REVEAL': zaiqi_reveal,
    'WANSHA_LOSE_HP': wansha_lose_hp,
    'WANSHA_RECOVER': wansha_recover,
    'LUANWU_RESOLVE': luanwu_resolve,
    'HAOSHI_GIVE': haoshi_give,
    'DIMENG_SWAP': dimeng_swap,
}


def choice_values(error, ref):
    request = error.request
    kind = request['type']
    if kind == 'choose_color':
        return list(request.get('colors') or ['red', 'black'])
    if kind == 'wansha_target':
        return list(request['candidates'])
    if kind == 'haoshi_recipient':
        return list(request['candidates'])
    if kind == 'luanwu_choice':
        options = []
        for option in request['options']:
            if option.get('card'):
                options.append(dict(option, card=ref(option['card'])))
            else:
                options.append(dict(option))
        return options
    return None


def requirements(program):
    out = []
    if program.get('queries'):
        for index, query in enumerate(program['queries']):
            if query.get('property') == 'card_effect_immune':
                out.append({'role': 'TARGET_IMMUNITY', 'selector': {'names': list(query['value'])},
                            'ir_path': ['queries', index], 'mandatory': False,
                            'conditions': ['CARD_STILL_TARGETS_OWNER', 'EFFECT_ONLY_PREVENTED']})
    return out
