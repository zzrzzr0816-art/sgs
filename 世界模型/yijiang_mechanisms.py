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


EFFECTS = {'QIAOMENG': qiaomeng}
EXPRESSIONS = {}
