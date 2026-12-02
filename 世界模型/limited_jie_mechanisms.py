"""限定·杰 系列机制函数。"""
import copy

from .advanced_mechanisms import choose
from .core import RuleError

SLASH = ['杀', '火杀', '雷杀']
CATEGORIES = ('基本牌', '锦囊牌', '装备牌')
TAOLUAN_NAMES = ['杀', '火杀', '雷杀', '桃', '酒', '闪', '决斗', '过河拆桥', '顺手牵羊',
                 '无中生有', '借刀杀人', '桃园结义', '五谷丰登', '万箭齐发', '南蛮入侵',
                 '火攻', '铁索连环', '无懈可击']
TAOLUAN_USED = '#taoluan_used'
WENGUA_KEY = '#wengua_count'
KUANGBI_KEY = '#kuangbi'


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _skill_virtual_use(w, owner, sid, name, targets, category='基本牌',
                       distance=False, limit=False, subcards=()):
    targets = targets if isinstance(targets, list) else ([targets] if targets else [])
    virtual = w.virtual_card(name, list(subcards))
    virtual.update(source_skill=sid, category=category, rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': name,
                                      'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': limit, 'ignore_distance': distance}
    try:
        w.use_card(owner, virtual, targets)
    finally:
        w._active_skill_use_permission = previous


def _category(name):
    return '基本牌' if name in ('杀', '火杀', '雷杀', '桃', '酒', '闪') else '锦囊牌'


# --- 孙登 -------------------------------------------------------------------

def kuangbi(rt, w, ctx, sid, effect):
    """匡弼：目标将至多三张牌置于拥有者武将牌上，然后其摸一张牌。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('匡弼 requires another living character')
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    cards = []
    if pool:
        answer = choose(w, ctx, sid, 'select_cards', choice_owner=target, target=target,
                        candidates=pool, min=0, max=min(3, len(pool)))
        cards = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(cards, list) or len(set(cards)) != len(cards) or not set(cards) <= set(pool):
            raise RuleError('匡弼 requires a subset of the target cards')
    if cards:
        w.move_cards(cards, 'SPECIAL_ZONE', owner, reason='kuangbi', actor=owner, source_skill=sid)
    w.players[owner].character.skill_state[KUANGBI_KEY] = {'target': target, 'count': len(cards)}
    w.draw(target, 1, reason='kuangbi')


def kuangbi_return(rt, w, ctx, sid, effect):
    """匡弼：下回合开始时获得武将牌上的牌，原目标摸等量牌。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.pop(KUANGBI_KEY, None)
    if not state:
        return
    cards = list(w.zones.get(('SPECIAL_ZONE', owner, None), []))
    if cards:
        w.move_cards(cards, 'HAND', owner, reason='kuangbi_return', actor=owner, source_skill=sid)
    target = state.get('target')
    if target in w.players and w.players[target].alive:
        w.draw(target, state.get('count', 0), reason='kuangbi_return')


# --- 张让 -------------------------------------------------------------------

def taoluan(rt, w, ctx, sid, effect):
    """滔乱：将一张牌当任意基本牌或普通锦囊牌使用（本局不可重复）。"""
    owner = ctx['owner']
    turn = w.turn_state['number']
    if w.turn_marks.get((owner, sid, 'disabled', turn)):
        raise RuleError('滔乱 is invalid until end of turn')
    if any(w.players[pid].hp <= 0 for pid in _living(w)):
        raise RuleError('滔乱 cannot be used while any character is dying')
    pool = list(w.cards_in(owner, '手牌'))
    if not pool:
        return
    used = w.players[owner].character.skill_state.setdefault(TAOLUAN_USED, set())
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('滔乱 must use one hand card as material')
    from .agent_api import target_sets
    options = []
    for name in TAOLUAN_NAMES:
        if name in used:
            continue
        for group in target_sets(w, owner, name, [uid]):
            options.append({'name': name, 'category': _category(name), 'targets': group})
    if not options:
        raise RuleError('滔乱 has no usable card name left')
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    name = answer.get('name') if isinstance(answer, dict) else None
    if name not in TAOLUAN_NAMES or name in used:
        raise RuleError('滔乱 requires an unused card name')
    used.add(name)
    w.players[owner].character.skill_state[sid] = {'flush': True}
    _skill_virtual_use(w, owner, sid, name, answer.get('targets') or [],
                       category=answer.get('category') or _category(name), subcards=[uid])


def taoluan_follow(rt, w, ctx, sid, effect):
    """滔乱：令一名其他角色交不同类型牌，否则拥有者失去1点体力且本回合技能无效。"""
    owner = ctx['owner']
    event = ctx['event']
    if not w.players[owner].character.skill_state.pop(sid, None):
        return
    if not w.players[owner].alive:
        return
    category = (event.payload.get('card_view') or {}).get('category')
    candidates = [pid for pid in _living(w) if pid != owner]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('滔乱 requires an enumerated character')
    hand = list(w.cards_in(target, '手牌'))
    different = [uid for uid in hand if w.effective(uid, 'category', target) != category]
    options = [{'mode': 'lose_hp'}]
    if different:
        options.insert(0, {'mode': 'give'})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'give':
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                     target=target, candidates=different)
        if uid not in different:
            raise RuleError('滔乱 must give a card of a different category')
        w.move_cards([uid], 'HAND', owner, reason='taoluan', actor=owner, source_skill=sid)
    else:
        w.lose_hp(owner, 1, source=owner)
        w.turn_marks[(owner, sid, 'disabled', w.turn_state['number'])] = True


# --- 徐氏 -------------------------------------------------------------------

def wengua(rt, w, ctx, sid, effect):
    """问卦：出牌阶段的角色交给拥有者一张牌，拥有者可置顶/底一张，
    然后双方从另一端各摸一张。"""
    owner = ctx['owner']
    actor = ctx['event'].source
    if actor not in w.players or not w.players[actor].alive:
        return
    hand = list(w.cards_in(actor, '手牌'))
    if not hand:
        return
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=actor,
                    options=[{'mode': 'yes'}, {'mode': 'no'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'yes':
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=actor,
                 target=actor, candidates=hand)
    if uid not in hand:
        raise RuleError('问卦 must give one of the acting character hand cards')
    w.move_cards([uid], 'HAND', owner, reason='wengua', actor=owner, source_skill=sid)
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    mode = 'none'
    if pool:
        answer = choose(w, ctx, sid, 'choose_mode',
                        options=[{'mode': 'top'}, {'mode': 'bottom'}, {'mode': 'none'}])
        mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode in ('top', 'bottom'):
        place = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
        if place not in pool:
            raise RuleError('问卦 must place one of the owner cards')
        if mode == 'top':
            w.move_cards([place], 'DRAW_PILE', top=True, reason='wengua',
                         actor=owner, source_skill=sid)
        else:
            w.move_cards([place], 'DRAW_PILE', top=False, reason='wengua',
                         actor=owner, source_skill=sid)
        edge = 'BOTTOM' if mode == 'top' else 'TOP'
        w.draw(owner, 1, reason='wengua', edge=edge)
        w.draw(actor, 1, reason='wengua', edge=edge)
    w.players[owner].character.skill_state[WENGUA_KEY] = \
        w.players[owner].character.skill_state.get(WENGUA_KEY, 0) + 1


def fuzhu(rt, w, ctx, sid, effect):
    """伏诛：牌堆剩余不大于问卦次数20倍时，依次对其使用牌堆中的杀。"""
    owner = ctx['owner']
    target = ctx['event'].source
    count = w.players[owner].character.skill_state.get(WENGUA_KEY, 0)
    if count <= 0 or target not in w.players or not w.players[target].alive:
        return
    if len(w.zones[('DRAW_PILE', None, None)]) > 20 * count:
        return
    slashes = [uid for uid in w.zones[('DRAW_PILE', None, None)]
               if w.effective(uid, 'name') in SLASH][:len(_living(w))]
    if not slashes:
        _fuzhu_reset(w, owner)
        return
    w.move_cards(slashes, 'HAND', owner, reason='fuzhu', actor=owner, source_skill=sid)
    w.players[owner].character.skill_state[sid] = {'queue': list(slashes), 'target': target}
    _fuzhu_advance(w, ctx, sid, owner)


def _fuzhu_advance(w, ctx, sid, owner):
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict) or 'queue' not in state:
        return
    if not w.players[owner].alive:
        w.players[owner].character.skill_state.pop(sid, None)
        return
    while state['queue']:
        uid = state['queue'].pop(0)
        if w.locate(uid)[0] != 'HAND':
            continue
        target = state['target']
        if target not in w.players or not w.players[target].alive:
            break
        name = w.effective(uid, 'name', owner)
        if name not in SLASH:
            continue
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': name,
                                          'authorized_stage': 'SKILL_REQUEST',
                                          'ignore_limit': True, 'ignore_distance': True}
        try:
            w.use_card(owner, uid, [target])
        finally:
            w._active_skill_use_permission = previous
        return
    w.players[owner].character.skill_state.pop(sid, None)
    _fuzhu_reset(w, owner)


def fuzhu_flush(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid)
    if isinstance(state, dict) and 'queue' in state:
        _fuzhu_advance(w, ctx, sid, owner)


def _fuzhu_reset(w, owner):
    w.players[owner].character.skill_state[WENGUA_KEY] = 0
    deck = list(w.zones[('DRAW_PILE', None, None)])
    w.rng.shuffle(deck)
    w.zones[('DRAW_PILE', None, None)] = deck


# --- 李严 -------------------------------------------------------------------

DULANG_EXTRA = '#dulang_extra'


def dulang(rt, w, ctx, sid, effect):
    """督粮：获得目标一张手牌，然后其观看牌堆顶两张取基本牌，或下个摸牌阶段多摸一张。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('督粮 requires another living character')
    hand = list(w.cards_in(target, '手牌'))
    if not hand:
        raise RuleError('督粮 target has no hand cards')
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=owner,
                 target=target, candidates=hand)
    if uid not in hand:
        raise RuleError('督粮 must gain one of the target hand cards')
    w.move_cards([uid], 'HAND', owner, reason='dulang', actor=owner, source_skill=sid)
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        cards = w.take_top_cards(2, reason='dulang')
        if not cards:
            return
        reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                        payload={'cards': list(cards), 'visible_to': [target]})
        w._stage(reveal, 'CARD_REVEALED')
        w._end(reveal)
        basics = [cid for cid in cards if w.effective(cid, 'category', target) == '基本牌']
        rest = [cid for cid in cards if cid not in basics]
        if basics:
            w.move_cards(basics, 'HAND', target, reason='dulang', actor=owner, source_skill=sid)
        if rest:
            w.move_cards(rest, 'DRAW_PILE', top=True, reason='dulang',
                         actor=owner, source_skill=sid)
    elif mode == 2:
        w.turn_marks[(DULANG_EXTRA, target)] = True
    else:
        raise RuleError('督粮 requires mode 1 or 2')


def dulang_extra(rt, w, ctx, sid, effect):
    """督粮：目标下个摸牌阶段额外摸一张。"""
    target = ctx['event'].target
    if w.turn_marks.pop((DULANG_EXTRA, target), None):
        ctx['event'].payload['count'] = ctx['event'].payload.get('count', 0) + 1


def fulin(rt, w, ctx, sid, effect):
    """腹鳞：弃牌阶段，本回合获得的牌不计入手牌数。"""
    owner = ctx['owner']
    start = 0
    for index, event in enumerate(w.events):
        if event.event_type == 'TURN_START':
            start = index
    gained = 0
    for event in w.events[start:]:
        if event.event_type != 'CARD_MOVE' or event.cancelled or event.target != owner:
            continue
        destination = event.payload.get('to') or ()
        if destination and destination[0] == 'HAND':
            gained += len(event.payload.get('cards', []))
    if gained:
        w.add_modifier(property='hand_limit', operation='ADD', value=gained, player=owner,
                       expires='PHASE_END', source_skill=sid)


# --- 秦宓 -------------------------------------------------------------------

def jianzheng(rt, w, ctx, sid, effect):
    """谏征：其他角色使用杀指定他人时，弃一张手牌置顶，取消所有目标；
    若此杀不为黑色，拥有者成为目标。"""
    owner = ctx['owner']
    event = ctx['event']
    use = next((x for x in w.events if x.event_id == event.payload.get('use_id')), None)
    view = event.payload.get('card_view') or {}
    if use is None or view.get('name') not in SLASH:
        return
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('谏征 must place one hand card on top of the draw pile')
    w.move_cards([uid], 'DRAW_PILE', top=True, reason='jianzheng', actor=owner, source_skill=sid)
    if view.get('color') == 'black':
        event.cancelled = True
        use.payload['target_cancelled'] = True
        return
    event.target = owner
    use.payload['targets'][:] = [owner]


def _qinmi_rank(w, uid, player, owner):
    suit = w.effective(uid, 'suit', player, 'pindian')
    rank = w.effective(uid, 'rank', player, 'pindian')
    if player == owner and suit == 'heart' and w.standard_runtime.query(
            w, 'pindian_heart_rank_k', owner, False):
        return 13
    return rank


def qinmi_contest(rt, w, ctx, sid, owner, target):
    """专对拼点：天辩允许以牌堆顶牌拼点，红桃视为K。"""
    if target not in w.players or target == owner or not w.players[target].alive:
        return None
    hand = list(w.cards_in(owner, '手牌'))
    deck = w.zones[('DRAW_PILE', None, None)]
    top_allowed = bool(deck) and bool(
        w.standard_runtime.query(w, 'pindian_top_deck', owner, False))
    options = ([{'mode': 'hand'}] if hand else []) + ([{'mode': 'top'}] if top_allowed else [])
    if not options:
        return None
    mode = options[0]['mode']
    if len(options) > 1:
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'hand':
        uid = choose(w, ctx, sid, 'contest_commit', candidates=hand,
                     participants=[owner, target])
        if uid not in hand:
            raise RuleError('专对 must use one of the owner hand cards')
        owner_card = uid
    elif mode == 'top':
        top = w.take_top_cards(1, reason='tianbian')
        if not top:
            return None
        owner_card = top[0]
    else:
        raise RuleError('专对 requires a pindian source')
    target_hand = list(w.cards_in(target, '手牌'))
    if not target_hand:
        return None
    tcard = choose(w, ctx, sid, 'contest_commit', choice_owner=target,
                   candidates=target_hand, participants=[owner, target])
    if tcard not in target_hand:
        raise RuleError('专对 requires the target hand card')
    ranks = {owner: _qinmi_rank(w, owner_card, owner, owner),
             target: w.effective(tcard, 'rank', target, 'pindian')}
    if not all(isinstance(v, int) and 1 <= v <= 13 for v in ranks.values()):
        raise RuleError('pindian cards require rank 1..13')
    pindian = w._new('PINDIAN', source=owner, skill=sid, payload={
        'subtype': 'ZHUANDUI', 'participants': [owner, target],
        'cards': [owner_card, tcard], 'submitted_cards': [owner_card, tcard],
        'committed': {owner: owner_card, target: tcard}, 'ranks_by_player': ranks,
        'simultaneous': True, 'choices_visibility': 'PRIVATE_UNTIL_ALL_SUBMITTED'})
    w._stage(pindian, 'PINDIAN_SELECTED')
    moving = [u for u in (owner_card, tcard) if w.locate(u)[0] != 'PROCESSING']
    if moving:
        w.move_cards(moving, 'PROCESSING', reason='pindian_submit',
                     actor=owner, source_skill=sid)
    w._stage(pindian, 'PINDIAN_REVEAL')
    w._stage(pindian, 'PINDIAN_MODIFY')
    won = ranks[owner] > ranks[target]
    pindian.payload.update(winner=owner if won else None,
                           result='WIN' if won else 'NOT_WIN')
    w._stage(pindian, 'PINDIAN_RESULT')
    rest = [u for u in (owner_card, tcard) if w.locate(u)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='pindian_cleanup',
                     actor=owner, source_skill=sid)
    w._stage(pindian, 'PINDIAN_END')
    w._end(pindian)
    return won


def zhuandui_attack(rt, w, ctx, sid, effect):
    """专对（用杀）：与目标拼点，赢则其不能响应此杀。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    won = qinmi_contest(rt, w, ctx, sid, owner, target)
    if won:
        event.payload['no_dodge'] = True


def zhuandui_defense(rt, w, ctx, sid, effect):
    """专对（被杀）：与使用者拼点，赢则此杀对你无效。"""
    owner = ctx['owner']
    event = ctx['event']
    source = event.source
    won = qinmi_contest(rt, w, ctx, sid, owner, source)
    if won:
        event.payload['effect_nullified'] = True


# --- 蔡邕 -------------------------------------------------------------------

def _books(w, owner):
    return list(w.zones.get(('SPECIAL_ZONE', owner, None), []))


def bizhuan(rt, w, ctx, sid, effect):
    """辟撰：将牌堆顶一张牌置于武将牌上，称为“书”（至多四张）。"""
    owner = ctx['owner']
    if len(_books(w, owner)) >= 4:
        return
    top = w.take_top_cards(1, reason='bizhuan')
    if not top:
        return
    w.move_cards(top, 'SPECIAL_ZONE', owner, reason='bizhuan',
                 actor=owner, source_skill=sid)


def tongbo(rt, w, ctx, sid, effect):
    """通博：以任意张手牌替换等量“书”；若书含四种花色，将所有书交给任意角色。"""
    owner = ctx['owner']
    books = _books(w, owner)
    hand = list(w.cards_in(owner, '手牌'))
    n_max = min(len(books), len(hand))
    if n_max <= 0:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand, min=0, max=n_max)
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or len(set(cards)) != len(cards) or not set(cards) <= set(hand):
        raise RuleError('通博 requires a subset of hand cards')
    if cards:
        back = choose(w, ctx, sid, 'select_cards', candidates=books,
                      min=len(cards), max=len(cards))
        sel = back.get('cards') if isinstance(back, dict) else None
        if not isinstance(sel, list) or len(sel) != len(cards):
            raise RuleError('通博 requires the same number of books')
        w.move_cards(cards, 'SPECIAL_ZONE', owner, reason='tongbo',
                     actor=owner, source_skill=sid)
        w.move_cards(sel, 'HAND', owner, reason='tongbo', actor=owner, source_skill=sid)
    now = _books(w, owner)
    suits = {w.effective(uid, 'suit', owner) for uid in now}
    if len(suits) < 4:
        return
    for uid in now:
        if w.locate(uid)[0] != 'SPECIAL_ZONE':
            continue
        target = choose(w, ctx, sid, 'select_player',
                        candidates=[pid for pid in _living(w)])
        if target not in w.players:
            raise RuleError('通博 requires a living recipient')
        w.move_cards([uid], 'HAND', target, reason='tongbo',
                     actor=owner, source_skill=sid)


# --- 薛综 -------------------------------------------------------------------

def _response_to_owner_use(w, event, owner):
    if event.event_type != 'CARD_RESPONSE' or event.source == owner:
        return False
    window = next((x for x in w.response_windows
                   if x.window_id == event.payload.get('window_id')), None)
    if window is None:
        return False
    parent = next((x for x in w.events if x.event_id == window.source_event), None)
    return parent is not None and parent.source == owner and bool(event.payload.get('subcards'))


def funan(rt, w, ctx, sid, effect):
    """复难：其他角色响应你使用的牌时，获得其使用或打出的牌。"""
    owner = ctx['owner']
    event = ctx['event']
    if event.event_type != 'CARD_RESPONSE' or event.source == owner:
        return
    window = next((x for x in w.response_windows
                   if x.window_id == event.payload.get('window_id')), None)
    if window is None:
        return
    parent = next((x for x in w.events if x.event_id == window.source_event), None)
    if parent is None or parent.source != owner or not w.players[owner].alive:
        return
    cards = [uid for uid in event.payload.get('subcards', [])
             if w.locate(uid)[0] in ('PROCESSING', 'DISCARD_PILE', 'TABLE')]
    if not cards:
        return
    w.move_cards(cards, 'HAND', owner, reason='funan', actor=owner, source_skill=sid)


def jiexun(rt, w, ctx, sid, effect):
    """诫训：令一名其他角色摸X张（方块牌数），然后其弃Y张（此前发动次数）。"""
    owner = ctx['owner']
    targets = [pid for pid in _living(w) if pid != owner]
    if not targets:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('诫训 requires another living character')
    x = 0
    for pid in _living(w):
        for uid in w.cards_in_zones(pid, ['EQUIPMENT', 'JUDGE']):
            if w.effective(uid, 'suit', pid) == 'diamond':
                x += 1
    if x:
        w.draw(target, x, reason='jiexun')
    used = w.players[owner].character.skill_state.get(sid, 0)
    w.players[owner].character.skill_state[sid] = used + 1
    y = used
    hand = list(w.cards_in(target, '手牌'))
    n = min(y, len(hand))
    if n > 0 and w.players[target].alive:
        answer = choose(w, ctx, sid, 'select_cards', choice_owner=target, target=target,
                        candidates=hand, min=n, max=n)
        cards = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(cards, list) or len(cards) != n:
            raise RuleError('诫训 requires the target to discard the required cards')
        w.move_cards(cards, 'DISCARD_PILE', reason='jiexun',
                     actor=owner, source_skill=sid)


# --- 郭皇后 -----------------------------------------------------------------

def jiaozhao(rt, w, ctx, sid, effect):
    """矫诏：声明一种基本牌或普通锦囊牌，之后可将展示的手牌当该牌使用。"""
    owner = ctx['owner']
    from .agent_api import target_sets
    state = w.players[owner].character.skill_state.get(sid)
    if isinstance(state, dict) and state.get('uid'):
        uid = state['uid']
        if w.locate(uid)[0] in ('HAND', 'EQUIPMENT'):
            name = state.get('name')
            if name in ('闪', '无懈可击'):
                # 这类牌只能在响应窗口使用，不能在出牌阶段主动使用。
                state['uid'] = None
                w.players[owner].character.skill_state[sid] = state
                return
            category = state.get('category') or _category(name)
            options = []
            for group in target_sets(w, owner, name, [uid]):
                if owner in group:
                    continue
                options.append({'mode': 'use', 'targets': group})
            if not options:
                raise RuleError('矫诏 declared card has no legal target now')
            answer = choose(w, ctx, sid, 'choose_mode', options=options)
            if (answer.get('mode') if isinstance(answer, dict) else None) != 'use':
                raise RuleError('矫诏 requires using the declared card')
            state['uid'] = None
            state.pop('name', None)
            state.pop('category', None)
            w.players[owner].character.skill_state[sid] = state
            try:
                _skill_virtual_use(w, owner, sid, name,
                                   answer.get('targets') or [],
                                   category=category, subcards=[uid])
            except RuleError:
                return
            return
        state['uid'] = None
        w.players[owner].character.skill_state[sid] = state
    phase = w.phase_state['number']
    if isinstance(state, dict) and state.get('declared_phase') == phase:
        raise RuleError('矫诏 already declared in this play phase')
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        raise RuleError('矫诏 requires a hand card to declare')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('矫诏 must reveal one hand card')
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': [uid], 'visible_to': list(w.players)})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    names = [n for n in TAOLUAN_NAMES
             if n != '闪' or getattr(w, 'card_rules', False)]
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'name': n, 'category': _category(n)} for n in names])
    name = answer.get('name') if isinstance(answer, dict) else None
    if name not in TAOLUAN_NAMES:
        raise RuleError('矫诏 requires a declared card name')
    w.players[owner].character.skill_state[sid] = {
        'uid': uid, 'name': name, 'category': _category(name), 'declared_phase': phase}


def jiaozhao_reset(rt, w, ctx, sid, effect):
    """矫诏：你的下回合开始时清空声明。"""
    w.players[ctx['owner']].character.skill_state.pop(sid, None)


# --- 黄皓 -------------------------------------------------------------------

def qingqing(rt, w, ctx, sid, effect):
    """寝情：选择任意名攻击范围内含你的角色，依次弃其一张牌，然后其各摸一张；
    你摸X张（X为手牌数多于你的角色数）。"""
    owner = ctx['owner']
    candidates = [pid for pid in _living(w)
                  if pid != owner and w.distance(pid, owner) <= w.attack_range(pid)]
    chosen = []
    while True:
        remaining = [pid for pid in candidates if pid not in chosen]
        if not remaining:
            break
        options = [{'target': pid} for pid in remaining] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        if target not in remaining:
            raise RuleError('寝情 requires an enumerated character')
        chosen.append(target)
    if not chosen:
        return
    for pid in chosen:
        pool = w.cards_in_zones(pid, ['HAND', 'EQUIPMENT'])
        if pool:
            uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool, target=pid)
            if uid not in pool:
                raise RuleError('寝情 must discard one card of each chosen character')
            w.move_cards([uid], 'DISCARD_PILE', reason='qingqing',
                         actor=owner, source_skill=sid)
        w.draw(pid, 1, reason='qingqing')
    mine = len(w.cards_in(owner, '手牌'))
    x = sum(1 for pid in _living(w) if len(w.cards_in(pid, '手牌')) > mine)
    if x:
        w.draw(owner, x, reason='qingqing')


def huisheng(rt, w, ctx, sid, effect):
    """贿生：令伤害来源观看你任意数量的牌并选择：获得其中一张并防止伤害，
    或弃置等量的牌。"""
    owner = ctx['owner']
    event = ctx['event']
    source = event.source
    if source not in w.players or source == owner or not w.players[source].alive:
        return
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=pool,
                    min=1, max=len(pool))
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or not cards or len(set(cards)) != len(cards) \
            or not set(cards) <= set(pool):
        raise RuleError('贿生 requires a nonempty subset of the owner cards')
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': list(cards), 'visible_to': [source]})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    source_hand = list(w.cards_in(source, '手牌'))
    options = [{'mode': 'gain'}]
    if len(source_hand) >= len(cards):
        options.append({'mode': 'discard'})
    choice = choose(w, ctx, sid, 'choose_mode', choice_owner=source, options=options)
    mode = choice.get('mode') if isinstance(choice, dict) else None
    if mode == 'gain':
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=source,
                     target=owner, candidates=cards)
        if uid not in cards:
            raise RuleError('贿生 must gain one of the revealed cards')
        w.move_cards([uid], 'HAND', source, reason='huisheng',
                     actor=owner, source_skill=sid)
        event.cancelled = True
    elif mode == 'discard':
        picked = choose(w, ctx, sid, 'select_cards', choice_owner=source, target=source,
                        candidates=source_hand, min=len(cards), max=len(cards))
        sel = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(sel, list) or len(sel) != len(cards):
            raise RuleError('贿生 requires discarding the same number of cards')
        w.move_cards(sel, 'DISCARD_PILE', reason='huisheng',
                     actor=source, source_skill=sid)
    else:
        raise RuleError('贿生 requires mode gain or discard')


EFFECTS = {'KUANGBI': kuangbi, 'KUANGBI_RETURN': kuangbi_return,
           'TAOLUAN': taoluan, 'TAOLUAN_FOLLOW': taoluan_follow,
           'WENGUA': wengua, 'FUZHU': fuzhu, 'FUZHU_FLUSH': fuzhu_flush,
           'DULANG': dulang, 'DULANG_EXTRA': dulang_extra, 'FULIN': fulin,
           'JIANZHENG': jianzheng,
           'ZHUANDUI_ATTACK': zhuandui_attack, 'ZHUANDUI_DEFENSE': zhuandui_defense,
           'BIZHUAN': bizhuan, 'TONGBO': tongbo,
           'FUNAN': funan, 'JIEXUN': jiexun,
           'JIAOZHAO': jiaozhao, 'JIAOZHAO_RESET': jiaozhao_reset,
           'QINGQING': qingqing, 'HUISHENG': huisheng}

EXPRESSIONS = {
    'COUNT_GE_MULTIPLE': lambda w, ctx, args: (
        args[0] > 0 and len(w.zones[('DRAW_PILE', None, None)]) <= args[1] * args[0]),
    'STATE_COUNT': lambda w, ctx, args: w.players[args[0]].character.skill_state.get(args[1], 0),
    'SHU_COUNT': lambda w, ctx, args: len(w.zones.get(('SPECIAL_ZONE', args[0], None), [])),
    'PINDIAN_AVAILABLE': lambda w, ctx, args: bool(w.cards_in(args[0], '手牌')) or (
        bool(w.zones[('DRAW_PILE', None, None)])
        and bool(w.standard_runtime.query(w, 'pindian_top_deck', args[0], False))),
    'RESPONSE_TO_OWNER_USE': lambda w, ctx, args: _response_to_owner_use(
        w, ctx['event'], args[0]),
    'QINGQING_AVAILABLE': lambda w, ctx, args: any(
        pid != args[0] and w.players[pid].alive
        and w.distance(pid, args[0]) <= w.attack_range(pid) for pid in w.seat_order),
}
