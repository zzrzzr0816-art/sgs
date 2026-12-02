"""万象·艮 技能机制。仅本文件负责该卦机制的实现。"""
from .core import RuleError, Zone
from .advanced_mechanisms import choose
def duanfa(rt, w, ctx, sid, node):
    """断发：弃置任意张黑色牌并摸等量牌；本阶段以此法弃置总数不得超过体力上限。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if not cards:
        return
    state = w.players[owner].character.skill_state.setdefault('duanfa', {})
    if state.get('phase') != w.phase_state['number']:
        state['phase'] = w.phase_state['number']
        state['count'] = 0
    if int(state.get('count') or 0) + len(cards) > w.players[owner].max_hp:
        raise RuleError('断发 exceeds max hp limit')
    if any(w.effective(uid, 'color', owner) != 'black' for uid in cards):
        raise RuleError('断发 requires black cards')
    state['count'] = int(state.get('count') or 0) + len(cards)
    w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)
    w.draw(owner, len(cards), reason='duanfa')


def youdi(rt, w, ctx, sid, node):
    """诱敌：令一名其他角色弃置你一张手牌；非黑色你摸一张，非杀你获得其一张牌。"""
    owner = ctx['owner']
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('诱敌 requires an enumerated target')
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                 target=owner, candidates=hand)
    if uid not in hand:
        raise RuleError('诱敌 requires one of the owner hand cards')
    color = w.effective(uid, 'color', owner)
    name = w.effective(uid, 'name', owner)
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard',
                 actor=target, source_skill=sid)
    if color != 'black':
        w.draw(owner, 1, reason='youdi')
    if name not in ('杀', '火杀', '雷杀'):
        pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
        if pool:
            card = choose(w, ctx, sid, 'select_skill_card', candidates=pool,
                          target=target)
            if card not in pool:
                raise RuleError('诱敌 requires one card of the target')
            w.move_cards([card], Zone.HAND, owner, reason='skill_gain',
                         actor=owner, source_skill=sid)


def zhiyan_xu(rt, w, ctx, sid, node):
    """治严：将手牌摸至体力上限，然后本阶段不能对其他角色使用牌。"""
    owner = ctx['owner']
    need = max(0, w.players[owner].max_hp - len(w.cards_in(owner, '手牌')))
    if need:
        w.draw(owner, need, reason='zhiyan')
    state = w.players[owner].character.skill_state.setdefault('zhiyan', {})
    state['phase'] = w.phase_state['number']


def zhiyan_targets(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('zhiyan') or {}
    if state.get('phase') != w.phase_state['number']:
        return []
    return [pid for pid in w.players if pid != owner and w.players[pid].alive]


def jiewei(rt, w, ctx, sid, node):
    """解围：将 X 张手牌交给一名其他角色（X=手牌数-体力值）。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('解围 requires another living character')
    hand = list(w.cards_in(owner, '手牌'))
    x = len(hand) - w.players[owner].hp
    if x <= 0:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand, min=x, max=x)
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or len(cards) != x or not set(cards) <= set(hand):
        raise RuleError('解围 requires exactly X hand cards')
    w.move_cards(cards, Zone.HAND, target, reason='give', actor=owner,
                 source_skill=sid)


def qinguo_slash(rt, w, ctx, sid, node):
    """勤国：回合内使用装备牌后，视为使用一张普通【杀】（不计次数）。"""
    owner = ctx['owner']
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, category='基本牌',
                   rank_verification='pending')
    candidates = [pid for pid in w.seat_order
                  if pid != owner and w.players[pid].alive
                  and w.target_allowed(owner, pid, virtual)]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('勤国 requires a legal slash target')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'name': '杀',
                                      'authorized_stage': 'AFTER_EQUIP',
                                      'ignore_limit': True}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


def qinguo_heal(rt, w, ctx, sid, node):
    """勤国：装备区牌数变化后等于体力值，回复1点体力。"""
    owner = ctx['owner']
    equipment = len(w.cards_in(owner, '装备区的牌'))
    if equipment == w.players[owner].hp:
        w.recover(owner, 1, source=owner)


def daigong(rt, w, ctx, sid, node):
    """怠攻：受到伤害时展示所有手牌，令伤害来源选择交牌或防止此伤害。"""
    owner = ctx['owner']
    event = ctx['event']
    hand = list(w.cards_in(owner, '手牌'))
    reveal = w._new('CARD_REVEAL', source=owner,
                    payload={'cards': list(hand), 'visible_to': list(w.players),
                             'hand_owner': owner, 'full_hand': True}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    source = getattr(event, 'source', None)
    options = [{'mode': 2}]
    qualifying = []
    if source in w.players and w.players[source].alive:
        suits = {w.effective(uid, 'suit', owner) for uid in hand}
        qualifying = [uid for uid in w.cards_in_zones(source, ['HAND', 'EQUIPMENT'])
                      if w.effective(uid, 'suit', source) not in suits]
        if qualifying:
            options.insert(0, {'mode': 1, 'count': len(qualifying)})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=source or owner,
                    options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1 and qualifying:
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=source,
                     candidates=qualifying)
        if uid not in qualifying:
            raise RuleError('怠攻 requires a card of a missing suit')
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    elif mode == 2:
        event.cancelled = True
        event.payload['final_amount'] = 0
    else:
        raise RuleError('怠攻 requires mode 1 or mode 2')


def zhaoxin_place(rt, w, ctx, sid, node):
    """昭心：将任意张牌置于武将牌上称为“望”（总数不超过3），然后摸等量牌。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    state = w.players[owner].character.skill_state.setdefault('zhaoxin', {})
    zoned = w.cards_in_zones(owner, ['SPECIAL_ZONE'])
    state['cards'] = [uid for uid in state.get('cards', []) if uid in zoned]
    if not cards:
        return
    if len(state['cards']) + len(cards) > 3:
        raise RuleError('昭心 requires at most 3 望 in total')
    w.move_cards(cards, Zone.SPECIAL_ZONE, owner, reason='zhaoxin',
                 actor=owner, source_skill=sid)
    state['cards'].extend(cards)
    w.draw(owner, len(cards), reason='zhaoxin')


def zhaoxin_trigger(w, ctx, args):
    owner = ctx['owner']
    if w.phase_state.get('phase') != 'DRAW':
        return False
    actor = w.turn_state.get('actor')
    if actor is None or actor not in w.players or not w.players[actor].alive:
        return False
    zoned = w.cards_in_zones(owner, ['SPECIAL_ZONE'])
    state = w.players[owner].character.skill_state.get('zhaoxin') or {}
    if state.get('draw_phase') == w.phase_state.get('number'):
        return False
    if not any(uid in zoned for uid in state.get('cards', [])):
        return False
    if actor == owner:
        return True
    return w.distance(owner, actor) <= w.attack_range(owner)


def zhaoxin_gain(rt, w, ctx, sid, node):
    """昭心：其可以获得一张“望”，然后你可以对其造成1点伤害。"""
    owner = ctx['owner']
    actor = w.turn_state.get('actor')
    if actor is None or actor not in w.players or not w.players[actor].alive:
        return
    zoned = w.cards_in_zones(owner, ['SPECIAL_ZONE'])
    state = w.players[owner].character.skill_state.setdefault('zhaoxin', {})
    state['cards'] = [uid for uid in state.get('cards', []) if uid in zoned]
    if not state['cards']:
        return
    state['draw_phase'] = w.phase_state.get('number')
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=actor,
                    target=actor, options=[{'mode': 'gain'}, {'mode': 'skip'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'gain':
        return
    uid = state['cards'].pop(0)
    w.move_cards([uid], Zone.HAND, actor, reason='zhaoxin_gain',
                 actor=actor, source_skill=sid)
    reply = choose(w, ctx, sid, 'choose_mode',
                   options=[{'mode': 'damage'}, {'mode': 'skip'}])
    if (reply.get('mode') if isinstance(reply, dict) else None) == 'damage':
        w.damage(owner, actor, 1, skill=sid)


def lueding(rt, w, ctx, sid, node):
    """掠命：令目标选一个点数，判定：相同造成2点伤害；不同随机获得其一张牌。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('掠命 requires another living character')
    if len(w.cards_in(target, '装备区的牌')) >= len(w.cards_in(owner, '装备区的牌')):
        raise RuleError('掠命 requires a target with fewer equipments')
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                    target=target,
                    options=[{'rank': rank} for rank in range(1, 14)])
    rank = answer.get('rank') if isinstance(answer, dict) else None
    if not isinstance(rank, int) or not 1 <= rank <= 13:
        raise RuleError('掠命 requires a rank 1-13')
    result = w.judge(owner, purpose={'kind': 'skill', 'source_skill': sid})
    if int((result or {}).get('rank') or 0) == rank:
        w.damage(owner, target, 2, skill=sid)
        return
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
    if pool:
        uid = w.rng.choice(sorted(pool))
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)


SLOT_BY_CATEGORY = {'武器': 'weapon', '防具': 'armor',
                    '坐骑（-1）': 'offensive_mount',
                    '坐骑（+1）': 'defensive_mount'}


def tujun(rt, w, ctx, sid, node):
    """屯军：令一名角色随机使用牌堆中X张不同类型装备牌（不替换原装备）。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        raise RuleError('屯军 requires a living character')
    state = w.players[owner].character.skill_state.setdefault('tujun', {})
    x = int(state.get('lueding_count') or 0)
    if x <= 0:
        return
    deck = list(w.zones[('DRAW_PILE', None, None)])
    placed = 0
    for category, slot in SLOT_BY_CATEGORY.items():
        if placed >= x:
            break
        if w.players[target].equipment_slots.get(slot):
            continue
        pool = [uid for uid in deck
                if w.effective(uid, 'category', target) == category]
        if not pool:
            continue
        uid = w.rng.choice(sorted(pool))
        w.move_cards([uid], Zone.EQUIPMENT, target, reason='equip',
                     actor=target, source_skill=sid)
        w.players[target].equipment_slots[slot] = uid
        placed += 1


def lueding_count_update(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault('tujun', {})
    state['lueding_count'] = int(state.get('lueding_count') or 0) + 1


TYPES = ('基本牌', '锦囊牌', '装备牌')


def jiaohua(rt, w, ctx, sid, node):
    """教化：令一名角色随机获得一张指定类型且未被记录的牌；记录类型，
    三种类型都记录过则清空记录。"""
    owner = ctx['owner']
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    if not candidates:
        return
    state = w.players[owner].character.skill_state.setdefault('jiaohua', {})
    recorded = list(state.get('types') or [])
    available = [t for t in TYPES if t not in recorded]
    if not available:
        state['types'] = []
        available = list(TYPES)
    target = ctx['args'].get('target')
    if target not in candidates:
        raise RuleError('教化 requires a living character')
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'category': t} for t in available])
    category = answer.get('category') if isinstance(answer, dict) else None
    if category not in available:
        raise RuleError('教化 requires an unrecorded card type')
    deck = list(w.zones[('DRAW_PILE', None, None)])
    pool = [uid for uid in deck
            if w.effective(uid, 'category', target) == category]
    if not pool:
        return
    uid = w.rng.choice(sorted(pool))
    w.move_cards([uid], Zone.HAND, target, reason='skill_gain',
                 actor=target, source_skill=sid)
    recorded.append(category)
    state['types'] = [] if set(recorded) >= set(TYPES) else recorded


SLASH_NAMES = ('杀', '火杀', '雷杀')
TARGETED_TRICKS = {'过河拆桥', '顺手牵羊', '决斗', '借刀杀人', '火攻',
                   '铁索连环'}


def _tunan_use(w, owner, uid, sid, ctx):
    """图南：按牌的种类让目标使用牌堆顶这张牌（模式1，无距离限制）。"""
    name = w.effective(uid, 'name', owner)
    category = w.effective(uid, 'category', owner)
    if category in ('武器', '防具', '坐骑（-1）', '坐骑（+1）'):
        w.move_cards([uid], Zone.EQUIPMENT, owner, reason='equip',
                     actor=owner, source_skill=sid)
        slot = {'武器': 'weapon', '防具': 'armor',
                '坐骑（-1）': 'offensive_mount',
                '坐骑（+1）': 'defensive_mount'}[category]
        old = w.players[owner].equipment_slots.get(slot)
        if old:
            w.move_cards([old], Zone.DISCARD_PILE, reason='equipment_replace')
        w.players[owner].equipment_slots[slot] = uid
        return
    if name == '闪':
        w.move_cards([uid], Zone.HAND, owner, reason='tunan_hand',
                     actor=owner, source_skill=sid)
        return
    targets = []
    if name in SLASH_NAMES or name in TARGETED_TRICKS:
        candidates = [pid for pid in w.seat_order
                      if w.players[pid].alive and pid != owner]
        if not candidates:
            w.move_cards([uid], Zone.HAND, owner, reason='tunan_hand',
                         actor=owner, source_skill=sid)
            return
        pick = choose(w, ctx, sid, 'select_player',
                      candidates=candidates)
        if pick in candidates:
            targets = [pick]
    if w.locate(uid)[:2] != ('HAND', owner):
        w.move_cards([uid], Zone.HAND, owner, reason='tunan_hand',
                     actor=owner, source_skill=sid)
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'uid': uid,
                                      'skill_id': sid,
                                      'ignore_distance': True,
                                      'authorized_stage': 'SKILL_REQUEST'}
    try:
        try:
            w.use_card(owner, uid, targets)
        except RuleError:
            return
    finally:
        w._active_skill_use_permission = previous


def tunan(rt, w, ctx, sid, node):
    """图南：令一名其他角色观看牌堆顶一张，其选择使用此牌或当作普通【杀】使用。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('图南 requires another living character')
    deck = list(w.zones[('DRAW_PILE', None, None)])
    if not deck:
        return
    uid = deck[0]
    view = w._new('PRIVATE_VIEW', source=target,
                  payload={'cards': [uid], 'visible_to': [target]}, skill=sid)
    w._stage(view, 'PRIVATE_VIEW')
    w._end(view)
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                    target=target,
                    options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        _tunan_use(w, target, uid, sid, ctx)
        return
    if mode != 2:
        raise RuleError('图南 requires mode 1 or mode 2')
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, category='基本牌',
                   rank_verification='pending', distance_unlimited=True)
    candidates = [pid for pid in w.seat_order
                  if pid != target and w.players[pid].alive
                  and w.target_allowed(target, pid, virtual)]
    if not candidates:
        return
    pick = choose(w, ctx, sid, 'select_player', choice_owner=target,
                  target=target, candidates=candidates)
    if pick not in candidates:
        raise RuleError('图南 requires a legal slash target')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': target, 'skill_id': sid,
                                      'name': '杀', 'ignore_distance': True,
                                      'authorized_stage': 'SKILL_REQUEST'}
    try:
        try:
            w.use_card(target, virtual, [pick])
        except RuleError:
            return
    finally:
        w._active_skill_use_permission = previous


def bijing_mark(rt, w, ctx, sid, node):
    """闭境：结束阶段，将至多两张手牌标记为“闭境”。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=0, max=min(2, len(hand)))
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or any(uid not in hand for uid in picked):
        raise RuleError('闭境 requires a subset of own hand cards')
    state = w.players[owner].character.skill_state.setdefault('bijing', {})
    state['marks'] = list(picked)


def bijing_loss(rt, w, ctx, sid, node):
    """闭境：回合外失去“闭境”牌，当前回合角色弃牌阶段须弃两张牌。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('bijing') or {}
    marks = list(state.get('marks') or [])
    if not marks:
        return
    payload = ctx['event'].payload or {}
    moved = list(payload.get('cards') or [])
    lost = [uid for uid in moved if uid in marks]
    if not lost:
        return
    state['marks'] = [uid for uid in marks if uid not in lost]
    actor = w.turn_state.get('actor')
    if actor is None or actor == owner or not w.players[actor].alive:
        return
    state['pending_actor'] = actor
    state['pending'] = 2


def bijing_discard(rt, w, ctx, sid, node):
    """闭境：当前回合角色的弃牌阶段开始时弃置两张牌。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault('bijing', {})
    actor = state.get('pending_actor')
    pending = int(state.get('pending') or 0)
    if not actor or pending <= 0:
        return
    if actor != w.turn_state.get('actor') or not w.players[actor].alive:
        return
    state.pop('pending_actor', None)
    state['pending'] = 0
    pool = w.cards_in_zones(actor, ['HAND', 'EQUIPMENT'])
    count = min(pending, len(pool))
    if count <= 0:
        return
    answer = choose(w, ctx, sid, 'select_cards', choice_owner=actor,
                    target=actor, candidates=pool, min=count, max=count)
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or len(cards) != count or not set(cards) <= set(pool):
        raise RuleError('闭境 requires the current turn player to discard two cards')
    w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                 actor=actor, source_skill=sid)


def bijing_reforge(rt, w, ctx, sid, node):
    """闭境：准备阶段，重铸手牌中的“闭境”牌。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault('bijing', {})
    marks = list(state.get('marks') or [])
    hand = list(w.cards_in(owner, '手牌'))
    targets = [uid for uid in marks if uid in hand]
    state['marks'] = []
    for uid in targets:
        w.move_cards([uid], Zone.DISCARD_PILE, None, reason='reforge',
                     actor=owner, source_skill=sid)
        w.draw(owner, 1, reason='bijing_reforge')


BASIC_CARD_NAMES = ['杀', '火杀', '雷杀', '桃', '酒']


def _zhanyi_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('zhanyi', {})


def zhanyi(rt, w, ctx, sid, node):
    """战意：出牌阶段限一次，弃一张牌并失去1点体力，按牌种类获得本阶段效果；
    基本牌模式下可将一张基本牌当任意基本牌使用。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    state = _zhanyi_state(w, owner)
    if state.get('phase') != w.phase_state['number']:
        if len(cards) != 1:
            raise RuleError('战意 requires exactly one card to discard')
        uid = cards[0]
        category = w.effective(uid, 'category', owner)
        w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard',
                     actor=owner, source_skill=sid)
        w.lose_hp(owner, 1, source=owner)
        mode = category if category in ('基本牌', '锦囊牌') else '装备牌'
        state['phase'] = w.phase_state['number']
        state['mode'] = mode
        if mode == '锦囊牌':
            w.draw(owner, 3, reason='zhanyi')
        return
    if state.get('mode') != '基本牌':
        raise RuleError('战意 conversion is only available in basic-card mode')
    if len(cards) != 1:
        raise RuleError('战意 conversion requires one basic card')
    uid = cards[0]
    if w.effective(uid, 'category', owner) != '基本牌':
        raise RuleError('战意 conversion requires a basic card')
    player = w.players[owner]
    usable_names = []
    if player.hp < player.max_hp:
        usable_names.append('桃')
    wine_key = (owner, 'wine', 'turn', w.turn_state['number'])
    if w.usage_counter.get(wine_key, 0) < 1:
        usable_names.append('酒')
    probe = w.virtual_card('杀', [])
    slash_limit = w._numeric_rule('slash_limit', 1, owner)
    slash_used = w.usage_counter.get(
        (owner, 'slash', 'phase', w.phase_state['number']), 0)
    slash_targets = [pid for pid in w.seat_order
                     if pid != owner and w.players[pid].alive
                     and w.distance(owner, pid) <= w.attack_range(owner)
                     and w.target_allowed(owner, pid, probe)]
    if (slash_limit is None or slash_used < slash_limit) and slash_targets:
        usable_names.extend(['杀', '火杀', '雷杀'])
    if not usable_names:
        raise RuleError('战意 has no currently usable basic card')
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'name': n} for n in usable_names])
    name = answer.get('name') if isinstance(answer, dict) else None
    if name not in usable_names:
        raise RuleError('战意 requires a currently usable basic card')
    virtual = w.virtual_card(name, [uid])
    virtual.update(source_skill=sid, category='基本牌',
                   rank_verification='pending')
    targets = []
    if name in ('杀', '火杀', '雷杀'):
        candidates = [pid for pid in w.seat_order
                      if pid != owner and w.players[pid].alive
                      and w.distance(owner, pid) <= w.attack_range(owner)
                      and w.target_allowed(owner, pid, virtual)]
        if candidates:
            pick = choose(w, ctx, sid, 'select_player', candidates=candidates)
            if pick in candidates:
                targets = [pick]
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'name': name,
                                      'authorized_stage': 'SKILL_REQUEST'}
    try:
        try:
            w.use_card(owner, virtual, targets)
        except RuleError:
            # 结算时目标/次数已不合法：本次转化作废，不阻塞对局。
            return
    finally:
        w._active_skill_use_permission = previous


def zhanyi_mode_basic(w, ctx, args):
    owner = ctx['owner']
    state = _zhanyi_state(w, owner)
    return state.get('phase') == w.phase_state['number'] and state.get('mode') == '基本牌'


def zhanyi_trick(w, ctx, args):
    owner = ctx['owner']
    state = _zhanyi_state(w, owner)
    return state.get('phase') == w.phase_state['number'] and state.get('mode') == '锦囊牌'


def zhanyi_equip_mode(w, ctx, args):
    owner = ctx['owner']
    state = _zhanyi_state(w, owner)
    return state.get('phase') == w.phase_state['number'] and state.get('mode') == '装备牌'


def zhanyi_equip(rt, w, ctx, sid, node):
    """战意·装备牌：使用【杀】指定目标后，弃置目标两张牌，然后获得其中一张。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if target in (None, owner) or not w.players[target].alive:
        return
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    if len(pool) < 2:
        return
    picked = choose(w, ctx, sid, 'select_cards', candidates=pool, min=2, max=2)
    cards = picked.get('cards') if isinstance(picked, dict) else None
    if not isinstance(cards, list) or len(cards) != 2 or not set(cards) <= set(pool):
        raise RuleError('战意 requires discarding two cards of the target')
    w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)
    keep = choose(w, ctx, sid, 'select_skill_card', candidates=cards,
                  target=owner)
    if keep not in cards:
        raise RuleError('战意 requires gaining one of the discarded cards')
    w.move_cards([keep], Zone.HAND, owner, reason='skill_gain',
                 actor=owner, source_skill=sid)


def zhanyi_no_response(rt, w, ctx, sid, node):
    """战意·锦囊牌：使用锦囊无距离限制且不能被响应。"""
    event = ctx['event']
    use_id = event.payload.get('use_id')
    use_event = next((e for e in w.events if e.event_id == use_id), None)
    if use_event is not None:
        use_event.payload['no_response'] = True


EFFECTS = {'DUANFA': duanfa, 'YOUDI': youdi,
           'ZHIYAN_XU': zhiyan_xu, 'JIEWEI': jiewei,
           'QINGUO_SLASH': qinguo_slash, 'QINGUO_HEAL': qinguo_heal,
           'DAIGONG': daigong, 'ZHAOXIN_PLACE': zhaoxin_place,
           'ZHAOXIN_GAIN': zhaoxin_gain, 'LUEDING': lueding,
           'LUEDING_COUNT': lueding_count_update, 'TUJUN': tujun,
           'JIAOHUA': jiaohua, 'TUNAN': tunan,
           'BIJING_MARK': bijing_mark, 'BIJING_LOSS': bijing_loss,
           'BIJING_DISCARD': bijing_discard,
           'BIJING_REFORGE': bijing_reforge, 'ZHANYI': zhanyi,
           'ZHANYI_EQUIP': zhanyi_equip,
           'ZHANYI_NORESPONSE': zhanyi_no_response}
EXPRESSIONS = {'ZHIYAN_TARGETS': zhiyan_targets,
               'ZHAOXIN_TRIGGER': zhaoxin_trigger,
               'ZHANYI_MODE_BASIC': zhanyi_mode_basic,
               'ZHANYI_TRICK': zhanyi_trick,
               'ZHANYI_EQUIP_MODE': zhanyi_equip_mode}
