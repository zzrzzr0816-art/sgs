"""万象·震 技能机制。仅本文件负责该卦机制的实现。"""
from .core import RuleError, Zone
from .advanced_mechanisms import choose
def yingjian(rt, w, ctx, sid, node):
    """影箭：准备阶段，视为使用一张无距离限制的【杀】。"""
    owner = ctx['owner']
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, category='基本牌',
                   rank_verification='pending', distance_unlimited=True)
    candidates = [pid for pid in w.seat_order
                  if pid != owner and w.players[pid].alive]
    legal = [pid for pid in candidates if w.target_allowed(owner, pid, virtual)]
    if not legal:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=legal)
    if target not in legal:
        raise RuleError('影箭 requires a legal slash target')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'name': '杀',
                                      'authorized_stage': 'PHASE_START_PREPARE'}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


def shixin_prevent(rt, w, ctx, sid, node):
    """释衅：防止火焰伤害。"""
    ctx['event'].cancelled = True
    ctx['event'].payload['final_amount'] = 0


def unique_max_hand(w, ctx, args):
    owner = ctx['owner']
    mine = len(w.cards_in(owner, '手牌'))
    others = [len(w.cards_in(pid, '手牌')) for pid in w.players
              if pid != owner and w.players[pid].alive]
    return bool(others) and mine > max(others)


EFFECTS = {'YINGJIAN': yingjian, 'SHIXIN_PREVENT': shixin_prevent}
EXPRESSIONS = {'UNIQUE_MAX_HAND': unique_max_hand}
