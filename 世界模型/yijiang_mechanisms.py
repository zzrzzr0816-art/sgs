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


EFFECTS = {'QIAOMENG': qiaomeng, 'ANXU_BASE': anxu_base}
EXPRESSIONS = {}
