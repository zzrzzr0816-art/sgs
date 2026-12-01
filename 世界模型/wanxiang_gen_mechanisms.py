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


EFFECTS = {'DUANFA': duanfa, 'YOUDI': youdi}
EXPRESSIONS = {}
