"""阶段末义务：离魂类"出牌阶段结束时必须交还 N 张牌"。

只提供两个通用算子，不绑定具体武将：
- DEFER_CARD_GIVEBACK：登记义务（目标 + 数量表达式）。
- SETTLE_CARD_GIVEBACK：在指定时机结算，要求一次性选出 N 张手牌交给目标。

义务保存在 skill_state 中，随世界克隆/回放一起复制，不引入新的全局状态。
"""
from .core import RuleError
from .standard_runtime import SkillChoiceRequired


def _state(w, owner, sid):
    return w.players[owner].character.skill_state.setdefault(sid, {})


def pending(w, owner, sid):
    return _state(w, owner, sid).get('obligation')


def _clear(w, owner, sid):
    _state(w, owner, sid).pop('obligation', None)


def defer(runtime, w, ctx, sid, node):
    target = runtime.eval(node['target'], ctx)
    if target not in w.players:
        raise RuleError('Obligation target is not in match')
    stored = {'target': target, 'stage': node.get('stage', 'PHASE_END_PLAY')}
    if 'count' in node:
        stored['count_ir'] = node['count']
        # Activation-time snapshot retained for diagnostics; settlement always
        # re-evaluates the expression against the then-current world state.
        value = runtime.eval(node['count'], ctx)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise RuleError('Obligation count must be a nonnegative integer')
        stored['count'] = value
    _state(w, ctx['owner'], sid)['obligation'] = stored


def _count_at_settlement(runtime, w, ctx, sid, obligation, target):
    """Re-evaluate the debt at settlement time.

    "出牌阶段结束时为每一点体力分配一张牌" is measured on the target's HP when
    the obligation is settled, not when the skill was activated.
    """
    if 'count_ir' not in obligation:
        return max(0, int(obligation.get('count', 0)))
    value = runtime.eval(obligation['count_ir'],
        {'world': w, 'owner': ctx['owner'], 'skill_id': sid, 'event': ctx['event'],
         'args': {'target': target, 'cards': []}})
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise RuleError('Obligation count must be a nonnegative integer')
    return value


def settle(runtime, w, ctx, sid, node):
    obligation = pending(w, ctx['owner'], sid)
    if not obligation:
        return
    owner = ctx['owner']
    target = obligation['target']
    hand = list(w.cards_in(owner, '手牌'))
    count = min(_count_at_settlement(runtime, w, ctx, sid, obligation, target), len(hand))
    if target not in w.players or not w.players[target].alive or target == owner or count <= 0:
        _clear(w, owner, sid)
        return
    choices = w._skill_choices.get(owner + ':' + sid, [])
    if not choices:
        raise SkillChoiceRequired(owner, sid, ctx['event'],
            {'type': 'select_cards', 'candidates': hand, 'min': count, 'max': count,
             'skill_owner': owner}, world=w)
    answer = choices.pop(0)
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or len(cards) != count:
        raise RuleError('Obligation requires exactly ' + str(count) + ' cards')
    if len(set(cards)) != count or any(uid not in hand for uid in cards):
        raise RuleError('Obligation cards must be distinct own hand cards')
    w.move_cards(list(cards), 'HAND', target, reason='skill_give', actor=owner, source_skill=sid)
    _clear(w, owner, sid)


EFFECTS = {'DEFER_CARD_GIVEBACK': defer, 'SETTLE_CARD_GIVEBACK': settle}

EXPRESSIONS = {
    'OBLIGATION_PENDING': lambda w, ctx, args: bool(pending(w, ctx['owner'], ctx['skill_id'])),
}
