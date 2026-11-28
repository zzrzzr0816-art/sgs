"""神话再临·阴 系列机制函数。"""
import itertools

from .advanced_mechanisms import choose, resource_add
from .core import Zone, RuleError

MARK = '#juzhan'
ZONES = ['HAND', 'EQUIPMENT', 'JUDGE']


def juzhan_confirm(rt, w, ctx, sid, node):
    """拒战：指定目标后双向结算，并记录“本回合不能再对其使用牌”。"""
    owner = ctx['owner']
    event = ctx['event']
    source, target = event.source, event.target
    if target == owner and source != owner:
        # 被动方向：各摸一张，然后来源本回合不能再对我使用牌。
        w.draw(owner, 1, reason='juzhan')
        w.draw(source, 1, reason='juzhan')
        w.turn_marks[(source, MARK, owner)] = owner
        return
    if source == owner and target != owner:
        # 主动方向：获得其一张牌，然后我本回合不能再对其使用牌。
        candidates = list(w.cards_in(target, '区域内的牌'))
        if not candidates:
            return
        uid = choose(w, ctx, sid, 'juzhan_gain_card', options=candidates)
        if uid not in candidates:
            raise RuleError('拒战 requires an existing card of the target')
        w.move_cards([uid], Zone.HAND, owner, reason='juzhan', actor=owner, source_skill=sid)
        w.turn_marks[(owner, MARK, target)] = target


def _used_card_is_slash(w, ctx, args):
    return (ctx['event'].payload.get('card_view') or {}).get('name') == '杀'


def _juzhan_targets(w, ctx, args):
    owner = ctx['owner']
    return [v for k, v in w.turn_marks.items()
            if isinstance(k, tuple) and len(k) == 3 and k[1] == MARK and k[0] == owner]


EFFECTS = {'JUZHAN_CONFIRM': juzhan_confirm}
EXPRESSIONS = {'USED_CARD_IS_SLASH': _used_card_is_slash, 'JUZHAN_TARGETS': _juzhan_targets}


def _marks(w, player, resource):
    return w.players[player].character.marks.get(resource, 0) if player in w.players else 0


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _discard_phase_count(rt, w, ctx, player):
    return rt.eval({'op': 'COUNT', 'args': [
        {'op': 'DISCARD_PHASE_CARDS', 'args': [player, None]}]}, ctx)


# --- 孙亮 -------------------------------------------------------------------

def kuizhu(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    x = _discard_phase_count(rt, w, ctx, owner)
    if x <= 0:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    living = _living(w)
    if mode == 1:
        picked = choose(w, ctx, sid, 'select_targets_up_to',
                        candidates=living, max=min(x, len(living)))
        targets = picked.get('targets') if isinstance(picked, dict) else picked
        if not isinstance(targets, list):
            raise RuleError('溃诛 requires a target list')
        for pid in targets:
            if w.players[pid].alive:
                w.draw(pid, 1, reason='kuizhu')
        return
    if mode != 2:
        raise RuleError('溃诛 requires mode 1 or mode 2')
    options = [{'targets': list(group)}
               for size in range(1, len(living) + 1)
               for group in itertools.combinations(living, size)
               if sum(w.players[pid].hp for pid in group) <= x]
    if not options:
        return
    picked = choose(w, ctx, sid, 'kuizhu_damage', options=options)
    if not isinstance(picked, dict) or picked not in options:
        raise RuleError('溃诛 requires an enumerated damage target group')
    for pid in picked['targets']:
        if w.players[pid].alive:
            w.damage(owner, pid, amount=1, skill=sid)


def chizheng_prohibited(w, ctx, args):
    owner = args[0]
    if w.turn_state['actor'] != owner or w.phase_state['phase'] != 'PLAY':
        return []
    result = []
    for pid in _living(w):
        if pid == owner:
            continue
        if w.distance(pid, owner) > w.attack_range(pid):
            result.append(pid)
    return result


def chizheng_end(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    blocked = chizheng_prohibited(w, {'owner': owner}, [owner])
    if not blocked:
        return
    w.draw(owner, len(blocked), reason='chizheng')
    with_cards = [pid for pid in blocked if w.cards_in_zones(pid, ZONES)]
    if not with_cards:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=with_cards)
    if target not in with_cards:
        raise RuleError('掣政 must discard a card of one blocked character')
    cards = w.cards_in_zones(target, ZONES)
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                 target=target, candidates=cards)
    if uid not in cards:
        raise RuleError('掣政 must name a card of the target')
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=target, source_skill=sid)


# --- 王基 -------------------------------------------------------------------

def qizhi(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    use = next((e for e in w.events if e.event_id == event.payload.get('use_id')), None)
    targets = list(use.payload.get('targets') or []) if use else []
    candidates = [pid for pid in _living(w)
                  if pid != owner and pid not in targets and w.cards_in_zones(pid, ZONES)]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('奇制 must pick a non-target character with cards')
    cards = w.cards_in_zones(target, ZONES)
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                 target=target, candidates=cards)
    if uid not in cards:
        raise RuleError('奇制 must name a card of the chosen character')
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=target, source_skill=sid)
    w.draw(target, 1, reason='qizhi')
    key = (owner, '#qizhi', 'count')
    record = w.turn_marks.get(key)
    number = record[1] if isinstance(record, tuple) else None
    count = record[0] if isinstance(record, tuple) and number == w.turn_state['number'] else 0
    w.turn_marks[key] = (count + 1, w.turn_state['number'])


def jinqu(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    record = w.turn_marks.get((owner, '#qizhi', 'count'))
    x = record[0] if isinstance(record, tuple) and record[1] == w.turn_state['number'] else 0
    w.draw(owner, effect['draw'], reason='jinqu')
    hand = list(w.cards_in(owner, '手牌'))
    excess = len(hand) - x
    if excess <= 0:
        return
    picked = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=excess, max=excess)
    cards = picked.get('cards') if isinstance(picked, dict) else None
    if not isinstance(cards, list) or len(cards) != excess:
        raise RuleError('进趋 must name the required number of hand cards')
    w.move_cards(cards, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)


# --- 王平 -------------------------------------------------------------------

def feijun(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if len(cards) != 1:
        raise RuleError('飞军 requires exactly one own card')
    uid = cards[0]
    if w.locate(uid)[:2] != ('HAND', owner) and w.locate(uid)[:2] != ('EQUIPMENT', owner):
        raise RuleError('飞军 requires an own hand or equipment card')
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    others = [pid for pid in _living(w) if pid != owner]
    with_cards = [pid for pid in others if w.cards_in_zones(pid, ZONES)]
    with_equipment = [pid for pid in others if w.cards_in(pid, '装备区的牌')]
    options = []
    if with_cards:
        options.append({'mode': 1})
    if with_equipment:
        options.append({'mode': 2})
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 1:
        target = choose(w, ctx, sid, 'select_player', candidates=with_cards)
        if target not in with_cards:
            raise RuleError('飞军 must pick a character holding cards')
        pool = w.cards_in_zones(target, ZONES)
        picked = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                        target=target, candidates=pool)
        if picked not in pool:
            raise RuleError('飞军 must name a card to hand over')
        w.move_cards([picked], 'HAND', owner, reason='feijun', actor=owner, source_skill=sid)
    elif mode == 2:
        target = choose(w, ctx, sid, 'select_player', candidates=with_equipment)
        if target not in with_equipment:
            raise RuleError('飞军 must pick an equipped character')
        pool = w.cards_in(target, '装备区的牌')
        picked = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                        target=target, candidates=pool)
        if picked not in pool:
            raise RuleError('飞军 must name an equipment card')
        w.move_cards([picked], 'DISCARD_PILE', reason='discard', actor=target, source_skill=sid)
    else:
        raise RuleError('飞军 requires mode 1 or mode 2')
    ctx['event'].payload['feijun_target'] = target


def binglue(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    target = event.payload.get('feijun_target')
    if target is None:
        return
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    history = list(state.get('targets') or [])
    w.draw(owner, 1, reason='binglue') if target in history else w.draw(owner, 2, reason='binglue')
    history.append(target)
    state['targets'] = history


# --- 蒯越蒯良 ---------------------------------------------------------------

def cundiang(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    living = _living(w)
    if not living:
        return
    counts = {pid: len(w.cards_in(pid, '手牌')) for pid in living}
    low = min(counts.values())
    candidates = [pid for pid in living if counts[pid] == low]
    target = candidates[0] if len(candidates) == 1 else choose(
        w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('存降 must pick a character with the fewest hand cards')
    w.draw(target, 1, reason='cundiang')


def shenshi_give(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    target = ctx['args'].get('target')
    if len(cards) != 1:
        raise RuleError('审时 requires exactly one own card')
    uid = cards[0]
    if w.locate(uid)[:2] not in (('HAND', owner), ('EQUIPMENT', owner)):
        raise RuleError('审时 requires an own hand or equipment card')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('审时 requires another living character')
    w.move_cards([uid], 'HAND', target, reason='shenshi', actor=owner, source_skill=sid)
    w.damage(owner, target, amount=1, skill=sid)
    if w.players[target].alive:
        return
    answer = choose(w, ctx, sid, 'yes_no')
    if answer is not True:
        return
    living = _living(w)
    if not living:
        return
    pick = choose(w, ctx, sid, 'select_player', candidates=living)
    if pick not in living:
        raise RuleError('审时 must pick a living character')
    hand = len(w.cards_in(pick, '手牌'))
    if hand < 4:
        w.draw(pick, 4 - hand, reason='shenshi')


def shenshi_watch(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    source = ctx['event'].source
    hand = list(w.cards_in(owner, '手牌'))
    if not hand or source not in w.players or not w.players[source].alive:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('审时 must give one own hand card')
    w.move_cards([uid], 'HAND', source, reason='shenshi', actor=owner, source_skill=sid)
    w.turn_marks[(owner, sid, 'watch')] = (source, uid, w.turn_state['number'])


def shenshi_turn_end(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    record = w.turn_marks.get((owner, sid, 'watch'))
    if not isinstance(record, tuple) or len(record) != 3:
        return
    if record[2] != w.turn_state['number']:
        return
    w.turn_marks.pop((owner, sid, 'watch'), None)
    source, uid = record[0], record[1]
    if w.locate(uid)[:2] != ('HAND', source):
        return
    hand = len(w.cards_in(owner, '手牌'))
    if hand < 4 and w.players[owner].alive:
        w.draw(owner, 4 - hand, reason='shenshi')


# --- 许攸 -------------------------------------------------------------------

def chenglue(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    yin = bool(state.get('yin'))
    state['yin'] = not yin
    draw, discard = (2, 1) if yin else (1, 2)
    w.draw(owner, draw, reason='chenglue')
    hand = list(w.cards_in(owner, '手牌'))
    count = min(discard, len(hand))
    suits = []
    if count > 0:
        picked = choose(w, ctx, sid, 'select_cards', candidates=hand, min=count, max=count)
        cards = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(cards, list) or len(cards) != count:
            raise RuleError('成略 must name the required hand cards')
        suits = sorted({w.effective(uid, 'suit', owner) for uid in cards})
        w.move_cards(cards, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    w.turn_marks[(owner, sid, 'suits')] = (suits, w.turn_state['number'], w.phase_state['phase'])


def chenglue_suits(w, ctx, args):
    owner = ctx['owner']
    record = w.turn_marks.get((owner, ctx['skill_id'], 'suits'))
    if not isinstance(record, tuple) or len(record) != 3:
        return []
    suits, number, phase = record
    if number != w.turn_state['number'] or phase != w.phase_state['phase']:
        return []
    return list(suits)


def shicai_new(w, ctx, args):
    owner = ctx['owner']
    category = (ctx['event'].payload.get('card_view') or {}).get('category')
    record = w.turn_marks.get((owner, ctx['skill_id'], 'types'))
    if not isinstance(record, tuple) or record[1] != w.turn_state['number']:
        return True
    return category not in record[0]


def shicai(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    category = (event.payload.get('card_view') or {}).get('category')
    uid = event.card
    if uid is None:
        return
    w.move_cards([uid], 'DRAW_PILE', top=True, reason='shicai',
                 actor=owner, source_skill=sid)
    w.draw(owner, 1, reason='shicai')
    record = w.turn_marks.get((owner, sid, 'types'))
    types = list(record[0]) if isinstance(record, tuple) and record[1] == w.turn_state['number'] else []
    types.append(category)
    w.turn_marks[(owner, sid, 'types')] = (types, w.turn_state['number'])


# --- 陆绩 -------------------------------------------------------------------

def huaju_start(rt, w, ctx, sid, effect):
    resource_add(w, ctx['owner'], effect['resource'], effect['value'], sid)


def huaju_prevent(rt, w, ctx, sid, effect):
    event = ctx['event']
    target = event.target
    if _marks(w, target, effect['resource']) <= 0:
        return
    event.cancelled = True
    resource_add(w, target, effect['resource'], -1, sid)


def huaju_draw_bonus(rt, w, ctx, sid, effect):
    event = ctx['event']
    if _marks(w, event.target, effect['resource']) <= 0:
        return
    event.payload['count'] = event.payload.get('count', 0) + 1


def yili(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    resource = effect['resource']
    options = []
    if _marks(w, owner, resource) > 0:
        options.append({'mode': 1})
    options.append({'mode': 2})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 1:
        resource_add(w, owner, resource, -1, sid)
    elif mode == 2:
        w.lose_hp(owner, 1)
    else:
        raise RuleError('遗礼 requires mode 1 or mode 2')
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('遗礼 requires another living character')
    resource_add(w, target, resource, 1, sid)


def zhenglun(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    resource_add(w, owner, effect['resource'], 1, sid)
    ctx['event'].payload['phase_draw_replaced'] = True
    w.skip_phase(owner, 'DRAW')


def has_skill(w, ctx, args):
    player, skill = args[0], args[1]
    return player in w.players and w.standard_runtime.enabled(w, player, skill)


EFFECTS.update({
    'KUIZHU': kuizhu,
    'CHIZHENG_END': chizheng_end,
    'QIZHI': qizhi,
    'JINQU': jinqu,
    'FEIJUN': feijun,
    'BINGLUE': binglue,
    'CUNDIANG': cundiang,
    'SHENSHI_GIVE': shenshi_give,
    'SHENSHI_WATCH': shenshi_watch,
    'SHENSHI_TURN_END': shenshi_turn_end,
    'CHENGLUE': chenglue,
    'SHICAI': shicai,
    'HUAJU_START': huaju_start,
    'HUAJU_PREVENT': huaju_prevent,
    'HUAJU_DRAW_BONUS': huaju_draw_bonus,
    'YILI': yili,
    'ZHENGLUN': zhenglun,
})
EXPRESSIONS.update({
    'CHIZHENG_PROHIBITED': chizheng_prohibited,
    'CHENGLUE_SUITS': chenglue_suits,
    'SHICAI_NEW': shicai_new,
    'HAS_SKILL_NAMED': has_skill,
})


def choice_values(error, ref):
    request = error.request
    kind = request['type']
    if kind == 'kuizhu_damage':
        return list(request.get('options', []))
    if kind == 'yes_no':
        return [False, True]
    return None
