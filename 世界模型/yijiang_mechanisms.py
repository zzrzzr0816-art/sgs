"""一将成名系列机制原语（仅参数化执行原语，不做武将名分派）。"""
from .core import RuleError, Zone
from .advanced_mechanisms import choose

SLASH = ('杀', '火杀', '雷杀')
EQUIPMENT = ('武器', '防具', '坐骑（-1）', '坐骑（+1）', '宝物')


def qiaomeng(rt, w, ctx, sid, node):
    """趫猛：弃置目标一张牌；若为装备牌则改为获得之。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if target == owner or target not in w.players or not w.players[target].alive:
        return
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool, target=target)
    if uid not in pool:
        raise RuleError('趫猛 must choose one card of the target')
    category = w.effective(uid, 'category', target)
    if category in EQUIPMENT:
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    else:
        w.move_cards([uid], Zone.DISCARD_PILE, reason='discard',
                     actor=owner, source_skill=sid)


def _hand_count(w, pid):
    return len(w.cards_in(pid, '手牌'))


def anxu_base(rt, w, ctx, sid, node):
    """安恤（一将基础版）：选两名手牌数不同的其他角色，手牌多者交给少者一张手牌；
    然后若两者手牌数相等，你摸一张牌或回复1点体力。"""
    owner = ctx['owner']
    targets = ctx['args'].get('target')
    if not isinstance(targets, list) or len(targets) != 2:
        raise RuleError('安恤 requires exactly two other targets')
    a, b = targets
    if any(t not in w.players or not w.players[t].alive or t == owner
           for t in targets):
        raise RuleError('安恤 requires two living other characters')
    if _hand_count(w, a) == _hand_count(w, b):
        raise RuleError('安恤 requires different hand counts')
    high, low = (a, b) if _hand_count(w, a) > _hand_count(w, b) else (b, a)
    pool = w.cards_in(high, '手牌')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool, target=high)
    if uid not in pool:
        raise RuleError('安恤 requires one hand card from the high-hand target')
    w.move_cards([uid], Zone.HAND, low, reason='give', actor=high,
                 source_skill=sid)
    if _hand_count(w, high) == _hand_count(w, low):
        answer = choose(w, ctx, sid, 'choose_mode', target=owner,
                        options=[{'mode': 'draw'}, {'mode': 'recover'}])
        mode = answer.get('mode') if isinstance(answer, dict) else None
        if mode == 'draw':
            w.draw(owner, 1, reason='anxu')
        elif mode == 'recover':
            w.recover(owner, 1, source=owner)
        else:
            raise RuleError('安恤 requires draw or recover choice')


def any_other_no_hand(w, ctx, args):
    owner = ctx['owner']
    return any(pid != owner and w.players[pid].alive
               and not w.cards_in(pid, '手牌') for pid in w.players)


def juece_base(rt, w, ctx, sid, node):
    """绝策（一将基础版）：结束阶段，可以对一名没有手牌的其他角色造成1点伤害。"""
    owner = ctx['owner']
    candidates = [pid for pid in w.seat_order
                  if pid != owner and w.players[pid].alive
                  and not w.cards_in(pid, '手牌')]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('绝策 must choose a handless other character')
    w.damage(owner, target, 1, skill=sid)


def miejie_base(rt, w, ctx, sid, node):
    """灭计（一将基础版）：将一张黑色锦囊牌置于牌堆顶并选择一名其他角色；
    该角色弃置一张锦囊牌，或依次弃置两张非锦囊牌（不足则只需弃1张）。"""
    owner = ctx['owner']
    pool = [uid for uid in w.cards_in(owner, '手牌')
            if w.effective(uid, 'color', owner) == 'black'
            and w.effective(uid, 'category', owner) == '锦囊牌']
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('灭计 requires a black trick card in hand')
    w.move_cards([uid], Zone.DRAW_PILE, None, top=True, reason='miejie_top',
                 actor=owner, source_skill=sid)
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        return
    hand = list(w.cards_in(target, '手牌'))
    tricks = [u for u in hand if w.effective(u, 'category', target) == '锦囊牌']
    others = [u for u in hand if w.effective(u, 'category', target) != '锦囊牌']
    discard = min(2, len(others))
    options = [{'mode': 'non_trick'}] if discard else []
    if tricks:
        options.insert(0, {'mode': 'trick'})
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target, target=target,
                    options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'trick':
        picked = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                        target=target, candidates=tricks)
        if picked not in tricks:
            raise RuleError('灭计 requires one trick card of the target')
        w.move_cards([picked], Zone.DISCARD_PILE, None, reason='discard',
                     actor=target, source_skill=sid)
    elif mode == 'non_trick':
        picked = choose(w, ctx, sid, 'select_cards', choice_owner=target,
                        target=target, candidates=others,
                        min=discard, max=discard)
        cards = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(cards, list) or len(cards) != discard \
                or not set(cards) <= set(others):
            raise RuleError('灭计 requires discarding non-trick cards')
        w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                     actor=target, source_skill=sid)


EFFECTS = {'QIAOMENG': qiaomeng, 'ANXU_BASE': anxu_base,
           'JUECE_BASE': juece_base, 'MIEJI_BASE': miejie_base}
EXPRESSIONS = {'ANY_OTHER_NO_HAND': any_other_no_hand}
