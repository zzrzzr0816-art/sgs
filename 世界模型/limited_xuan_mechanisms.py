"""限定·玄 系列机制函数。"""
from .advanced_mechanisms import choose
from .core import RuleError

SLASH = ['杀', '火杀', '雷杀']
DELAYED_TRICKS = ['乐不思蜀', '兵粮寸断', '闪电']


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _use_of(w, event):
    return next((x for x in w.events if x.event_id == event.payload.get('use_id')), None)


# --- 司马伷 -----------------------------------------------------------------

def bifeng_ready(w, event):
    use = _use_of(w, event)
    if use is None:
        return False
    view = event.payload.get('card_view') or {}
    if view.get('category') not in ('基本牌', '锦囊牌'):
        return False
    if view.get('name') in DELAYED_TRICKS:
        return False
    return len(use.payload.get('targets') or []) <= 4


def bifeng(rt, w, ctx, sid, effect):
    """避锋：取消此牌（目标数不大于4），随后按是否被其他角色响应结算。"""
    owner = ctx['owner']
    event = ctx['event']
    use = _use_of(w, event)
    if use is None:
        return
    event.cancelled = True
    use.payload['target_cancelled'] = True
    w.players[owner].character.skill_state[sid] = use.event_id


def bifeng_watched(w, event, sid, owner):
    return w.players[owner].character.skill_state.get(sid) == event.event_id


def bifeng_settle(rt, w, ctx, sid, effect):
    """避锋：此牌结算结束后，无其他角色响应则失去1点体力，否则摸两张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    if w.players[owner].character.skill_state.get(sid) != event.event_id:
        return
    w.players[owner].character.skill_state.pop(sid, None)
    responded = any(win.source_event == event.event_id and win.responder != owner
                    and win.result not in (None, 'PASS') for win in w.response_windows)
    if responded:
        w.draw(owner, 2, reason='bifeng')
    elif w.players[owner].alive and w.players[owner].hp > 0:
        w.lose_hp(owner, 1, source=owner)


def suwang_ready(w, event, owner):
    actor = event.source
    if actor not in w.players or not w.players[actor].alive:
        return False
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START' and item.source == actor:
            start = index
    targeted = False
    damaged = False
    for item in w.events[start:]:
        if item.cancelled:
            continue
        if item.event_type == 'CARD_USE' and item.source == actor \
                and owner in (item.payload.get('targets') or []):
            targeted = True
        if item.event_type == 'DAMAGE' and item.target == owner \
                and item.payload.get('final_amount', 0) > 0:
            damaged = True
    return targeted and not damaged


def suwang_mark(rt, w, ctx, sid, effect):
    """宿望：回合结束时将牌堆顶一张牌置于武将牌上，称为宿望牌。"""
    owner = ctx['owner']
    top = w.take_top_cards(1, reason='suwang')
    if not top:
        return
    w.move_cards(top, 'SPECIAL_ZONE', owner, reason='suwang',
                 actor=owner, source_skill=sid)


def suwang_draw(rt, w, ctx, sid, effect):
    """宿望：摸牌阶段可改为获得宿望牌，然后可令一名其他角色摸两张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    books = list(w.zones.get(('SPECIAL_ZONE', owner, None), []))
    if not books:
        return
    event.payload['phase_draw_replaced'] = True
    w.move_cards(books, 'HAND', owner, reason='suwang', actor=owner, source_skill=sid)
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'yes'}, {'mode': 'no'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'yes':
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('宿望 requires another living character')
    w.draw(target, 2, reason='suwang')


# --- 李昭焦伯 ---------------------------------------------------------------

def _zuoyou_target(w, ctx, sid, owner, mode):
    if mode == 1:
        candidates = _living(w)
    else:
        candidates = [pid for pid in _living(w) if w.cards_in(pid, '手牌')]
    if not candidates:
        raise RuleError('佐佑 has no legal target')
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('佐佑 requires an enumerated target')
    return target


def _zuoyou_apply(w, ctx, sid, owner, target, mode):
    if mode == 1:
        w.draw(target, 3, reason='zuoyou')
        hand = list(w.cards_in(target, '手牌'))
        n = min(2, len(hand))
        if n:
            answer = choose(w, ctx, sid, 'select_cards', choice_owner=target,
                            target=target, candidates=hand, min=n, max=n)
            cards = answer.get('cards') if isinstance(answer, dict) else None
            if not isinstance(cards, list) or len(cards) != n:
                raise RuleError('佐佑 requires discarding two hand cards')
            w.move_cards(cards, 'DISCARD_PILE', reason='zuoyou',
                         actor=owner, source_skill=sid)
        return
    hand = list(w.cards_in(target, '手牌'))
    if not hand:
        raise RuleError('佐佑 requires a target with hand cards')
    answer = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                    target=target, candidates=hand)
    uid = answer if isinstance(answer, str) else (
        answer.get('card') if isinstance(answer, dict) else None)
    if uid not in hand:
        raise RuleError('佐佑 requires the target to discard one hand card')
    w.move_cards([uid], 'DISCARD_PILE', reason='zuoyou', actor=owner, source_skill=sid)
    w.players[target].armor += 1


def zuoyou(rt, w, ctx, sid, effect):
    """佐佑：二选一令目标摸三弃二，或弃一得一点护甲；侍守追加另一效果。"""
    owner = ctx['owner']
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in (1, 2):
        raise RuleError('佐佑 requires branch 1 or 2')
    target = _zuoyou_target(w, ctx, sid, owner, mode)
    _zuoyou_apply(w, ctx, sid, owner, target, mode)
    if target != owner and w.standard_runtime.query(w, 'zuoyou_extra_branch', owner, False):
        other = 1 if mode == 2 else 2
        second = _zuoyou_target(w, ctx, sid, owner, other)
        _zuoyou_apply(w, ctx, sid, owner, second, other)


EFFECTS = {'BIFENG': bifeng, 'BIFENG_SETTLE': bifeng_settle,
           'SUWANG_MARK': suwang_mark, 'SUWANG_DRAW': suwang_draw,
           'ZUOYOU': zuoyou}

EXPRESSIONS = {
    'BIFENG_READY': lambda w, ctx, args: bifeng_ready(w, ctx['event']),
    'BIFENG_WATCHED': lambda w, ctx, args: bifeng_watched(
        w, ctx['event'], ctx['skill_id'], ctx['owner']),
    'SUWANG_READY': lambda w, ctx, args: suwang_ready(w, ctx['event'], args[0]),
}
