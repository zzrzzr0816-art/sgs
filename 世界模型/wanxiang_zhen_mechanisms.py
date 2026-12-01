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


BASIC_NAMES = ('杀', '火杀', '雷杀', '桃', '酒')


def tuse(rt, w, ctx, sid, node):
    """图射：使用非装备牌指定目标后，若你没有基本牌，可以摸X张（X为目标数）。"""
    owner = ctx['owner']
    event = ctx['event']
    count = len(event.payload.get('targets') or [event.target])
    w.draw(owner, max(1, count), reason='tuse')


def no_basic_hand(w, ctx, args):
    owner = ctx['owner']
    return not any(w.effective(uid, 'category', owner) == '基本牌'
                   for uid in w.cards_in(owner, '手牌'))


def limu(rt, w, ctx, sid, node):
    """立牧：将一张方块牌当【乐不思蜀】对自己使用，然后回复1点体力。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if len(cards) != 1:
        raise RuleError('立牧 requires exactly one diamond card')
    uid = cards[0]
    if w.locate(uid)[:2] != ('HAND', owner):
        raise RuleError('立牧 requires an own hand card')
    if w.effective(uid, 'suit', owner) != 'diamond':
        raise RuleError('立牧 requires a diamond card')
    w.delayed_cards[uid] = {'name': '乐不思蜀', 'source': owner, 'use_id': None}
    w.move_cards([uid], Zone.JUDGE, owner, reason='delayed_trick',
                 actor=owner, source_skill=sid)
    w.recover(owner, 1, source=owner)


def limu_ready(w, ctx, args):
    owner = ctx['owner']
    return bool(w.cards_in(owner, '判定区的牌'))


def zhiyi_track(rt, w, ctx, sid, node):
    """执义：记录本回合使用/打出过的基本牌名称。"""
    owner = ctx['owner']
    event = ctx['event']
    view = event.payload.get('card_view') or {}
    name = event.payload.get('name') or view.get('name')
    category = view.get('category') or event.payload.get('category')
    if name in BASIC_NAMES and (category == '基本牌' or name in BASIC_NAMES):
        state = w.players[owner].character.skill_state.setdefault('zhiyi', {})
        if state.get('turn') != w.turn_state['number']:
            state['turn'] = w.turn_state['number']
            state['names'] = []
        if name not in state['names']:
            state['names'].append(name)


def zhiyi_ready(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('zhiyi') or {}
    return bool(state.get('names')) and state.get('turn') == w.turn_state['number']


def zhiyi_finish(rt, w, ctx, sid, node):
    """执义：结束阶段选择视为使用本回合用过的一张基本牌，或摸一张牌。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('zhiyi') or {}
    names = list(state.get('names') or [])
    options = [{'mode': 2}]
    usable = [name for name in names if name in BASIC_NAMES]
    if usable:
        options.insert(0, {'mode': 1})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        name = choose(w, ctx, sid, 'choose_mode',
                      options=[{'name': n} for n in usable]).get('name')
        if name not in usable:
            raise RuleError('执义 requires a recorded basic card name')
        virtual = w.virtual_card(name, [])
        virtual.update(source_skill=sid, category='基本牌',
                       rank_verification='pending')
        targets = []
        if name in ('杀', '火杀', '雷杀'):
            candidates = [pid for pid in w.seat_order
                          if pid != owner and w.players[pid].alive
                          and w.target_allowed(owner, pid, virtual)]
            if candidates:
                pick = choose(w, ctx, sid, 'select_player', candidates=candidates)
                if pick is not None:
                    targets = [pick]
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                          'name': name,
                                          'authorized_stage': 'PHASE_START_FINISH'}
        try:
            w.use_card(owner, virtual, targets)
        finally:
            w._active_skill_use_permission = previous
    elif mode == 2:
        w.draw(owner, 1, reason='zhiyi')
    else:
        raise RuleError('执义 requires mode 1 or mode 2')


EFFECTS = {'YINGJIAN': yingjian, 'SHIXIN_PREVENT': shixin_prevent,
           'TUSE': tuse, 'LIMU': limu, 'ZHIYI_TRACK': zhiyi_track,
           'ZHIYI_FINISH': zhiyi_finish}
EXPRESSIONS = {'UNIQUE_MAX_HAND': unique_max_hand,
               'NO_BASIC_HAND': no_basic_hand,
               'LIMU_READY': limu_ready, 'ZHIYI_READY': zhiyi_ready}
