"""神话再临·神 系列机制函数：神将的标记、分配与使命技原语。"""
import itertools

from .advanced_mechanisms import choose, resource_add
from .core import RuleError

SLASH = ['杀', '火杀', '雷杀']
DELAYED = ['乐不思蜀', '兵粮寸断', '闪电']
EQUIP_SLOTS = ('weapon', 'armor', 'offensive_mount', 'defensive_mount')


def marks(w, player, resource):
    if player not in w.players:
        return 0
    return w.players[player].character.marks.get(resource, 0)


def add_marks(w, player, resource, value, sid):
    resource_add(w, player, resource, value, sid)


def discard_all_equipment(w, player, actor, sid):
    if player not in w.players or not w.players[player].alive:
        return []
    uids = list(w.cards_in(player, '装备区的牌'))
    if uids:
        w.move_cards(uids, 'DISCARD_PILE', reason='discard', actor=actor, source_skill=sid)
    return uids


# --- 神吕布 -----------------------------------------------------------------

def baonu_start(rt, w, ctx, sid, effect):
    add_marks(w, ctx['owner'], effect['resource'], effect['value'], sid)


def baonu_gain(rt, w, ctx, sid, effect):
    event = ctx['event']
    amount = event.payload.get('final_amount', 0)
    if type(amount) is not int or amount <= 0:
        return
    add_marks(w, ctx['owner'], effect['resource'], amount, sid)


def wumou(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    resource = effect['resource']
    options = []
    if marks(w, owner, resource) > 0:
        options.append({'mode': 1})
    options.append({'mode': 2})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 1:
        add_marks(w, owner, resource, -1, sid)
    elif mode == 2:
        w.lose_hp(owner, 1)
    else:
        raise RuleError('无谋 requires mode 1 or mode 2')


def shenfen(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    add_marks(w, owner, effect['resource'], -effect['cost'], sid)
    others = [pid for pid in w.seat_order if pid != owner and w.players[pid].alive]
    for pid in others:
        if not w.players[pid].alive:
            continue
        w.damage(owner, pid, amount=1, skill=sid)
    for pid in others:
        if w.players[pid].alive:
            discard_all_equipment(w, pid, owner, sid)
    for pid in others:
        if not w.players[pid].alive:
            continue
        hand = list(w.cards_in(pid, '手牌'))
        count = min(effect['hand_discard'], len(hand))
        if count <= 0:
            continue
        picked = choose(w, ctx, sid, 'select_cards', choice_owner=pid, target=pid,
                        candidates=hand, min=count, max=count)
        if not isinstance(picked, dict):
            raise RuleError('神愤 requires the target to choose hand cards')
        cards = picked.get('cards') or []
        if len(cards) != count or any(uid not in hand for uid in cards):
            raise RuleError('神愤 discard must name the required hand cards')
        w.move_cards(cards, 'DISCARD_PILE', reason='discard', actor=pid, source_skill=sid)
    if w.players[owner].alive:
        w.turn_over(owner, skill=sid)


# --- 神吕蒙 -----------------------------------------------------------------

def shelie(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    cards = w.take_top_cards(effect['count'])
    if not cards:
        return
    event.payload['phase_draw_replaced'] = True
    reveal = w._new('CARD_REVEAL', source=owner,
                    payload={'cards': list(cards), 'visible_to': list(w.players),
                             'reason': '涉猎'}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    by_suit = {}
    for uid in cards:
        by_suit.setdefault(w.effective(uid, 'suit', owner), []).append(uid)
    gained = []
    for suit in ('spade', 'heart', 'club', 'diamond'):
        pool = [uid for uid in by_suit.get(suit, []) if uid not in gained]
        if not pool:
            continue
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool, suit=suit)
        if uid not in pool:
            raise RuleError('涉猎 must take one revealed card of the announced suit')
        gained.append(uid)
    if gained:
        w.move_cards(gained, 'HAND', owner, reason='skill_gain', actor=owner, source_skill=sid)
    rest = [uid for uid in cards if uid not in gained and w.locate(uid)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='skill_discard', actor=owner, source_skill=sid)


def gongxin(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        return
    hand = list(w.cards_in(target, '手牌'))
    if not hand:
        return
    red = [uid for uid in hand if w.effective(uid, 'color', target) == 'red']
    if not red:
        return
    picked = choose(w, ctx, sid, 'gongxin_pick', candidates=red, target=target)
    if picked is False or picked is None:
        return
    if picked not in red:
        raise RuleError('攻心 must reveal one red hand card of the target')
    reveal = w._new('CARD_REVEAL', source=target, target=owner,
                    payload={'cards': [picked], 'visible_to': list(w.players)}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    answer = choose(w, ctx, sid, 'choose_mode', target=target,
                    options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 1:
        w.move_cards([picked], 'HAND', owner, reason='skill_gain', actor=owner, source_skill=sid)
    elif mode == 2:
        w.move_cards([picked], 'DRAW_PILE', top=True, reason='skill_topdeck',
                     actor=owner, source_skill=sid)
    else:
        raise RuleError('攻心 requires mode 1 or mode 2')


# --- 神周瑜 -----------------------------------------------------------------

def qinyin(rt, w, ctx, sid, effect):
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode not in (1, 2):
        raise RuleError('琴音 requires mode 1 or mode 2')
    for pid in [p for p in w.seat_order if w.players[p].alive]:
        if mode == 1:
            w.recover(pid, 1, source=ctx['owner'])
        else:
            w.lose_hp(pid, 1, source=ctx['owner'])


def yeyan_allocations(w, owner):
    others = [pid for pid in w.seat_order if w.players[pid].alive]
    suits = {w.effective(uid, 'suit', owner)
             for uid in w.cards_in(owner, '手牌')}
    four_suits = len(suits) >= 4
    plans = []
    for distribution in itertools.product(range(4), repeat=len(others)):
        if sum(distribution) != 3:
            continue
        allocations = [{'target': pid, 'amount': amount}
                       for pid, amount in zip(others, distribution) if amount > 0]
        if not allocations:
            continue
        # 单目标分配超过 1 点需要弃四张不同花色手牌；不满足时该方案不可执行。
        if any(part['amount'] > 1 for part in allocations) and not four_suits:
            continue
        plans.append({'allocations': allocations})
    return plans


def yeyan(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    plans = yeyan_allocations(w, owner)
    if not plans:
        raise RuleError('业炎 requires a legal three-point allocation')
    answer = choose(w, ctx, sid, 'yeyan_plan', options=plans)
    if not isinstance(answer, dict) or answer not in plans:
        raise RuleError('业炎 requires one enumerated allocation')
    allocations = answer['allocations']
    if any(part['amount'] > 1 for part in allocations):
        hand = list(w.cards_in(owner, '手牌'))
        distinct = []
        used = set()
        for uid in hand:
            suit = w.effective(uid, 'suit', owner)
            if suit in used:
                continue
            distinct.append(uid)
            used.add(suit)
        if len(distinct) < effect['suits']:
            raise RuleError('业炎 requires four hand cards with different suits')
        picked = choose(w, ctx, sid, 'select_cards', candidates=hand,
                        min=effect['suits'], max=effect['suits'])
        cards = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(cards, list) or len(cards) != effect['suits']:
            raise RuleError('业炎 requires four named hand cards')
        if len({w.effective(uid, 'suit', owner) for uid in cards}) != effect['suits']:
            raise RuleError('业炎 cost cards must have four different suits')
        w.move_cards(cards, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
        w.lose_hp(owner, effect['hp'], source=owner)
    for part in allocations:
        target = part['target']
        if target in w.players and w.players[target].alive:
            w.damage(owner, target, amount=part['amount'], nature='FIRE', skill=sid)


# --- 神太史慈 ---------------------------------------------------------------

def powei_start(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    for pid in w.seat_order:
        if pid == owner or not w.players[pid].alive:
            continue
        add_marks(w, pid, effect['resource'], 1, sid)


def _next_living(w, player):
    alive = [pid for pid in w.seat_order if w.players[pid].alive]
    if player not in alive or not alive:
        return None
    return alive[(alive.index(player) + 1) % len(alive)]


def powei_move(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    resource = effect['resource']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('failed') or state.get('succeeded'):
        return
    holders = [(pid, marks(w, pid, resource)) for pid in w.seat_order
               if w.players[pid].alive and marks(w, pid, resource) > 0]
    for pid, count in holders:
        nxt = _next_living(w, pid)
        if nxt is None or nxt == pid or count <= 0:
            continue
        add_marks(w, pid, resource, -count, sid)
        add_marks(w, nxt, resource, count, sid)
    # “若你获得围标记，则直接交给下家”
    count = marks(w, owner, resource)
    if count > 0:
        nxt = _next_living(w, owner)
        if nxt is not None and nxt != owner:
            add_marks(w, owner, resource, -count, sid)
            add_marks(w, nxt, resource, count, sid)
    actor = w.turn_state.get('actor')
    if actor == owner and not any(marks(w, pid, resource) > 0 for pid in w.players):
        state['succeeded'] = True
        template_id = w.players[owner].character.template_id
        for skill_id in effect['reward_skills']:
            if skill_id in w.players[owner].character.acquired_skills:
                continue
            w.acquire_skill(owner, w.template_for_skill(skill_id, template_id), skill_id)
        _retire_skill(w, owner, sid)
        return
    if actor and actor != owner and w.players[actor].alive and marks(w, actor, resource) > 0:
        powei_option(rt, w, ctx, sid, effect)


def powei_option(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    actor = w.turn_state.get('actor')
    options = []
    if w.cards_in(owner, '手牌'):
        options.append({'mode': 1})
    if (w.players[actor].hp <= w.players[owner].hp) and w.cards_in(actor, '手牌'):
        options.append({'mode': 2})
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 1:
        picked = choose(w, ctx, sid, 'select_skill_card',
                        candidates=list(w.cards_in(owner, '手牌')))
        if picked not in w.cards_in(owner, '手牌'):
            raise RuleError('破围 requires one own hand card')
        w.move_cards([picked], 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
        if w.players[actor].alive:
            w.damage(owner, actor, amount=1, skill=sid)
    elif mode == 2:
        hand = list(w.cards_in(actor, '手牌'))
        picked = choose(w, ctx, sid, 'select_skill_card', choice_owner=actor,
                        target=actor, candidates=hand)
        if picked not in hand:
            raise RuleError('破围 must gain one hand card of the marked character')
        w.move_cards([picked], 'HAND', owner, reason='skill_gain', actor=owner, source_skill=sid)
    else:
        raise RuleError('破围 requires mode 1 or mode 2')


def powei_remove(rt, w, ctx, sid, effect):
    event = ctx['event']
    target = event.target
    if target not in w.players:
        return
    count = marks(w, target, effect['resource'])
    if count > 0:
        add_marks(w, target, effect['resource'], -count, sid)


def _retire_skill(w, owner, sid):
    """使命技成功/失败后失效：保留模板记录但从拥有者处移除。"""
    disabled = w.players[owner].character.disabled_skills
    if sid not in disabled:
        disabled.append(sid)


def powei_fail(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    resource = effect['resource']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('succeeded') or state.get('failed'):
        return
    state['failed'] = True
    if not w.players[owner].alive:
        return
    missing = 1 - w.players[owner].hp
    if missing > 0:
        w.recover(owner, missing, source=owner)
    for pid in w.seat_order:
        count = marks(w, pid, resource)
        if count > 0:
            add_marks(w, pid, resource, -count, sid)
    discard_all_equipment(w, owner, owner, sid)
    _retire_skill(w, owner, sid)


def shenzhu(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 1:
        w.draw(owner, 1)
        w.add_modifier(property='slash_limit', operation='ADD', value=1,
                       player=owner, expires='TURN_END', source_skill=sid)
    elif mode == 2:
        w.draw(owner, 3)
        w.add_modifier(property='card_name_prohibited', player=owner,
                       value={'names': list(SLASH), 'operations': ['USE', 'PLAY']},
                       expires='TURN_END', source_skill=sid)
    else:
        raise RuleError('神著 requires mode 1 or mode 2')


# --- 神孙策 -----------------------------------------------------------------

def yingba(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('英霸 needs another living character')
    if w.players[target].max_hp <= 1:
        raise RuleError('英霸 target must have more than one maximum HP')
    if w.players[owner].max_hp <= 1:
        raise RuleError('英霸 requires the owner to have more than one maximum HP')
    w.change_max_hp(target, -1)
    add_marks(w, target, effect['resource'], 1, sid)
    w.change_max_hp(owner, -1)


def fuhai_hit(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if target not in w.players or marks(w, target, effect['resource']) <= 0:
        return
    w.draw(owner, 1)


def fuhai_death(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    victim = event.target
    count = marks(w, victim, effect['resource'])
    if victim == owner or count <= 0:
        return
    if not w.players[owner].alive:
        return
    w.change_max_hp(owner, count)
    w.draw(owner, count)
    add_marks(w, victim, effect['resource'], -count, sid)


def fenghe(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    source = event.source
    if not w.cards_in(owner, '手牌'):
        raise RuleError('冯河 requires an own hand card')
    if w.players[owner].max_hp <= 1:
        raise RuleError('冯河 requires maximum HP above one')
    event.cancelled = True
    w.change_max_hp(owner, -1)
    hand = list(w.cards_in(owner, '手牌'))
    picked = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if picked not in hand:
        raise RuleError('冯河 requires one own hand card')
    others = [pid for pid in w.seat_order if pid != owner and w.players[pid].alive]
    if not others:
        return
    recipient = choose(w, ctx, sid, 'select_player', candidates=others)
    if recipient not in others:
        raise RuleError('冯河 needs another living recipient')
    w.move_cards([picked], 'HAND', recipient, reason='give', actor=owner, source_skill=sid)
    if effect.get('yingba_skill') and w.standard_runtime.enabled(w, owner, effect['yingba_skill']):
        if source in w.players and w.players[source].alive:
            add_marks(w, source, effect['resource'], 1, sid)


# --- 神诸葛亮 ---------------------------------------------------------------

def jifeng(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = ctx['args'].get('cards') or []
    if len(cards) != 1 or w.locate(cards[0]) != ('HAND', owner, None):
        raise RuleError('祭风 requires exactly one own hand card')
    w.move_cards(cards, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    pile = [uid for uid in w.zones[('DRAW_PILE', None, None)]
            if w.effective(uid, 'category', owner) == '锦囊牌']
    if not pile:
        return
    uid = w.rng.choice(pile)
    w.move_cards([uid], 'HAND', owner, reason='skill_gain', actor=owner, source_skill=sid)


def tianfa_count(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    key = (owner, sid, 'trick_count', w.turn_state['number'])
    w.usage_counter[key] = w.usage_counter.get(key, 0) + 1
    if w.usage_counter[key] % effect['per_mark'] == 0:
        add_marks(w, owner, effect['resource'], 1, sid)


def tianfa(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    resource = effect['resource']
    x = marks(w, owner, resource)
    others = [pid for pid in w.seat_order if pid != owner and w.players[pid].alive]
    if x <= 0 or not others:
        return
    answer = choose(w, ctx, sid, 'select_targets_up_to',
                    candidates=others, max=min(x, len(others)))
    targets = answer.get('targets') if isinstance(answer, dict) else answer
    if not isinstance(targets, list) or any(pid not in others for pid in targets):
        raise RuleError('天罚 targets must be living other characters')
    for pid in targets:
        if w.players[pid].alive:
            w.damage(owner, pid, amount=1, skill=sid)
    if marks(w, owner, resource) > 0:
        add_marks(w, owner, resource, -marks(w, owner, resource), sid)


# --- 神赵云 -----------------------------------------------------------------

def juejing_draw(rt, w, ctx, sid, effect):
    if w.players[ctx['owner']].alive:
        w.draw(ctx['owner'], effect['count'])


def longhun_black_discard(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    actor = w.turn_state.get('actor')
    if actor not in w.players:
        return
    candidates = w.cards_in_zones(actor, effect['zones'])
    if not candidates:
        return
    picked = choose(w, ctx, sid, 'select_skill_card', choice_owner=actor,
                    target=actor, candidates=candidates)
    if picked not in candidates:
        raise RuleError('龙魂 must discard one existing card of the turn player')
    w.move_cards([picked], 'DISCARD_PILE', reason='discard', actor=actor, source_skill=sid)


# --- 神陆逊 -----------------------------------------------------------------

def junlue_gain(rt, w, ctx, sid, effect):
    event = ctx['event']
    amount = event.payload.get('final_amount', 0)
    if type(amount) is not int or amount <= 0:
        return
    add_marks(w, ctx['owner'], effect['resource'], amount, sid)


def cuike(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    resource = effect['resource']
    count = marks(w, owner, resource)
    living = [pid for pid in w.seat_order if pid in w.players and w.players[pid].alive]
    if not living:
        return
    if count % 2 == 1:
        target = choose(w, ctx, sid, 'select_player', candidates=living)
        if target not in living:
            raise RuleError('摧克 requires a living damage target')
        w.damage(owner, target, amount=1, skill=sid)
    else:
        target = choose(w, ctx, sid, 'select_player', candidates=living)
        if target not in living:
            raise RuleError('摧克 requires a living chain target')
        if not w.players[target].chained:
            w.set_chained(target, True)
        cards = w.cards_in_zones(target, effect['zones'])
        if cards:
            picked = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                            target=target, candidates=cards)
            if picked not in cards:
                raise RuleError('摧克 must discard one card of the chained character')
            w.move_cards([picked], 'DISCARD_PILE', reason='discard',
                         actor=target, source_skill=sid)
    if count >= len(w.players):
        answer = choose(w, ctx, sid, 'optional_big', count=count)
        if answer is not True:
            return
        if marks(w, owner, resource) > 0:
            add_marks(w, owner, resource, -marks(w, owner, resource), sid)
        for pid in living:
            if pid != owner and w.players[pid].alive:
                w.damage(owner, pid, amount=1, skill=sid)


def zhanhuo(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    resource = effect['resource']
    count = marks(w, owner, resource)
    if count <= 0:
        raise RuleError('绽火 requires at least one mark')
    chained = [pid for pid in w.seat_order if w.players[pid].alive and w.players[pid].chained]
    if not chained:
        raise RuleError('绽火 requires chained characters')
    limit = min(count, len(chained))
    options = [{'targets': list(group)}
               for size in range(1, limit + 1)
               for group in itertools.combinations(chained, size)]
    answer = choose(w, ctx, sid, 'zhanhuo_targets', options=options)
    if not isinstance(answer, dict) or answer not in options:
        raise RuleError('绽火 requires one enumerated target group')
    targets = answer['targets']
    if marks(w, owner, resource) > 0:
        add_marks(w, owner, resource, -marks(w, owner, resource), sid)
    for pid in targets:
        if w.players[pid].alive:
            discard_all_equipment(w, pid, owner, sid)
    if len(targets) == 1:
        victim = targets[0]
    else:
        victim = choose(w, ctx, sid, 'select_player', candidates=targets)
        if victim not in targets:
            raise RuleError('绽火 requires one damaged chained character')
    if w.players[victim].alive:
        w.damage(owner, victim, amount=1, nature='FIRE', skill=sid)


# --- 神刘备 -----------------------------------------------------------------

def longnu(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 1:
        w.lose_hp(owner, 1)
        if w.players[owner].alive:
            w.draw(owner, 2)
    elif mode == 2:
        w.change_max_hp(owner, -1)
    else:
        raise RuleError('龙怒 requires mode 1 or mode 2')
    w.turn_marks[(owner, sid, 'mode')] = (mode, w.turn_state['number'])


def jieying_refresh(rt, w, ctx, sid, effect):
    """结营：所有连环角色的手牌上限+2（按回合刷新为修正项）。"""
    w.modifiers = [m for m in w.modifiers
                   if not (m.source_skill == sid and m.property == 'hand_limit')]
    for pid in w.seat_order:
        if w.players[pid].alive and w.players[pid].chained:
            w.add_modifier(property='hand_limit', operation='ADD', value=effect['value'],
                           player=pid, expires='TURN_END', source_skill=sid)


def jieying_chain(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    if not w.players[owner].alive:
        return
    if not w.players[owner].chained:
        w.set_chained(owner, True)
    others = [pid for pid in w.seat_order if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = ctx['args'].get('target')
    if target not in others:
        target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('结营 must choose another living character')
    if not w.players[target].chained:
        w.set_chained(target, True)


# --- 表达式 -----------------------------------------------------------------

def mark_count(w, ctx, args):
    return marks(w, args[0], args[1])


def marked_living(w, ctx, args):
    return [pid for pid in w.seat_order
            if w.players[pid].alive and marks(w, pid, args[0]) > 0]


def mark_total(w, ctx, args):
    return sum(marks(w, pid, args[0]) for pid in w.players)


def longnu_active(w, ctx, args):
    owner = ctx['owner']
    record = w.turn_marks.get((owner, ctx['skill_id'], 'mode'))
    if not isinstance(record, tuple) or len(record) != 2:
        return False
    mode, number = record
    return number == w.turn_state['number'] and mode in (1, 2)


def longnu_mode(value):
    def check(w, ctx, args):
        owner = ctx['owner']
        record = w.turn_marks.get((owner, ctx['skill_id'], 'mode'))
        if not isinstance(record, tuple) or len(record) != 2:
            return False
        mode, number = record
        return number == w.turn_state['number'] and mode == value
    return check


def chained(w, ctx, args):
    player = args[0]
    return player in w.players and w.players[player].alive and w.players[player].chained


def player_count(w, ctx, args):
    return len(w.players)


def max_hp(w, ctx, args):
    player = args[0]
    return w.players[player].max_hp if player in w.players else 0


def force_chain(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    if w.players[owner].alive and not w.players[owner].chained:
        w.set_chained(owner, True)


EFFECTS = {
    'BAONU_START': baonu_start,
    'BAONU_GAIN': baonu_gain,
    'WUMOU': wumou,
    'SHENFEN': shenfen,
    'SHELIE': shelie,
    'GONGXIN': gongxin,
    'QINYIN': qinyin,
    'YEYAN': yeyan,
    'POWEI_START': powei_start,
    'POWEI_MOVE': powei_move,
    'POWEI_REMOVE': powei_remove,
    'POWEI_FAIL': powei_fail,
    'SHENZHU': shenzhu,
    'YINGBA': yingba,
    'FUHAI_HIT': fuhai_hit,
    'FUHAI_DEATH': fuhai_death,
    'FENGHE': fenghe,
    'JIFENG': jifeng,
    'TIANFA_COUNT': tianfa_count,
    'TIANFA': tianfa,
    'JUEJING_DRAW': juejing_draw,
    'LONGHUN_BLACK_DISCARD': longhun_black_discard,
    'JUNLUE_GAIN': junlue_gain,
    'CUIKE': cuike,
    'ZHANHUO': zhanhuo,
    'LONGNU': longnu,
    'JIEYING_REFRESH': jieying_refresh,
    'JIEYING_CHAIN': jieying_chain,
    'FORCE_CHAIN': force_chain,
}

EXPRESSIONS = {
    'MARK_COUNT': mark_count,
    'MARKED_LIVING': marked_living,
    'MARK_TOTAL': mark_total,
    'LONGNU_ACTIVE': longnu_active,
    'LONGNU_MODE_ONE': longnu_mode(1),
    'LONGNU_MODE_TWO': longnu_mode(2),
    'CHAINED': chained,
    'PLAYER_COUNT': player_count,
    'MAX_HP': max_hp,
}


def choice_values(error, ref):
    """神将包自有的决策枚举；与通用选择项解耦。"""
    request = error.request
    kind = request['type']
    if kind == 'gongxin_pick':
        return [False] + [ref(uid) for uid in request['candidates']]
    if kind == 'select_targets_up_to':
        candidates = request.get('candidates', [])
        maximum = min(request.get('max', 0), len(candidates))
        return [{'targets': list(group)}
                for size in range(0, maximum + 1)
                for group in itertools.combinations(candidates, size)]
    if kind == 'yeyan_plan':
        return list(request.get('options', []))
    if kind == 'zhanhuo_targets':
        return list(request.get('options', []))
    if kind == 'optional_big':
        return [False, True]
    return None
