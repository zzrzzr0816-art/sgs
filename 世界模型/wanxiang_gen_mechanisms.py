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


EFFECTS = {'DUANFA': duanfa, 'YOUDI': youdi,
           'ZHIYAN_XU': zhiyan_xu, 'JIEWEI': jiewei,
           'QINGUO_SLASH': qinguo_slash, 'QINGUO_HEAL': qinguo_heal}
EXPRESSIONS = {'ZHIYAN_TARGETS': zhiyan_targets}
