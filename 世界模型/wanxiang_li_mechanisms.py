"""万象·离 技能机制。仅本文件负责该卦机制的实现。

只放通用执行原语：程序声明时机、条件、费用、目标与限制，这里实现
“先完成全部选择，再写入副作用”的执行体、合法选项过滤与被动查询。
角色身份不参与通用世界规则分发。
"""
from .core import RuleError
from .advanced_mechanisms import choose

SLASH = ('杀', '火杀', '雷杀')
BASIC = ('杀', '火杀', '雷杀', '闪', '桃', '酒')
EQUIP_CATEGORIES = ('武器', '防具', '坐骑（-1）', '坐骑（+1）', '宝物')

SKILL_WUSHENG = 'myriad.关银屏.skill_4'
SKILL_ZHIXI = 'myriad.孙鲁育.skill_2'


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _others(w, owner):
    return [pid for pid in _living(w) if pid != owner]


def _state(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict):
        state = {}
        w.players[owner].character.skill_state[sid] = state
    return state


def _peek(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid)
    return state if isinstance(state, dict) else {}


def _turn_start_index(w):
    start = 0
    for index, event in enumerate(w.events):
        if event.event_type == 'TURN_START':
            start = index
    return start


def _category(w, uid, player):
    return w.effective(uid, 'category', player)


def _name(w, uid, player):
    return w.effective(uid, 'name', player)


def _pool(w, owner):
    return w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])


# ---------------- 关银屏 ----------------

def xuehen_ready(w, owner):
    return any(not w.players[p].chained for p in _living(w))


def xuehen(rt, w, ctx, sid, effect):
    """雪恨：令至多X名角色进入连环状态，再对其中一名造成1点火焰伤害。"""
    owner = ctx['owner']
    limit = max(1, w.players[owner].max_hp - w.players[owner].hp)
    candidates = [p for p in _living(w) if not w.players[p].chained]
    if not candidates:
        return
    chosen = []
    for pid in candidates:
        if len(chosen) >= limit:
            break
        answer = choose(w, ctx, sid, 'choose_mode',
                        options=[{'chained': True, 'target': pid}, {'chained': False}])
        flag = answer.get('chained') if isinstance(answer, dict) else None
        if flag not in (True, False):
            raise RuleError('雪恨 requires an explicit chain choice')
        if flag:
            chosen.append(pid)
    if not chosen:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=chosen)
    if target not in chosen:
        raise RuleError('雪恨 damage target must be one of the chained characters')
    for pid in chosen:
        w.set_chained(pid, True)
    if w.players[target].alive:
        w.damage(owner, target, 1, nature='FIRE', skill=sid)


def huxiao(rt, w, ctx, sid, effect):
    """虎啸：对一名角色造成火焰伤害后，你与其各摸一张；本回合你对其他角色
    使用牌不受次数限制（引擎仅有【杀】次数上限，按【杀】次数豁免实现）。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if w.players[owner].alive:
        w.draw(owner, 1, reason='huxiao')
    if target in w.players and w.players[target].alive:
        w.draw(target, 1, reason='huxiao')
    w.add_modifier(property='slash_limit', value=None, player=owner,
                   expires='TURN_END', source_skill=sid)


def _damage_dealt_this_turn(w, owner):
    total = 0
    for event in w.events[_turn_start_index(w):]:
        if event.event_type != 'DAMAGE' or event.cancelled or event.source != owner:
            continue
        total += event.payload.get('final_amount', 0)
    return total


def wuji_ready(w, owner):
    return _damage_dealt_this_turn(w, owner) >= 3


def wuji(rt, w, ctx, sid, effect):
    """武继：觉醒技，本回合造成过3点伤害后加1点体力上限、回复1点并获得武圣。"""
    owner = ctx['owner']
    w.change_max_hp(owner, 1)
    if w.players[owner].alive:
        w.recover(owner, 1, source=owner)
    template_id = w.players[owner].character.template_id
    if SKILL_WUSHENG not in w.players[owner].character.acquired_skills:
        w.acquire_skill(owner, template_id, SKILL_WUSHENG)


# ---------------- 孙鲁育 ----------------

def meibu_ready(w, owner, event):
    source = event.source
    if source not in w.players or source == owner or not w.players[source].alive:
        return False
    if not _pool(w, owner):
        return False
    return w.distance(source, owner) <= w.attack_range(source)


def meibu(rt, w, ctx, sid, effect):
    """魅步：弃一张牌，令本回合的行动角色视为拥有技能[止息]。"""
    owner = ctx['owner']
    target = ctx['event'].source
    if target not in w.players or not w.players[target].alive or target == owner:
        return
    pool = _pool(w, owner)
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', target=owner, candidates=pool)
    if uid not in pool:
        raise RuleError('魅步 requires one card of the owner')
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner,
                 source_skill=sid)
    character = w.players[target].character
    zhixi = character.skill_state.setdefault(SKILL_ZHIXI, {})
    zhixi['beneficiary'] = owner
    zhixi['turn'] = w.turn_state['number']
    if SKILL_ZHIXI not in character.acquired_skills:
        character.acquired_skills.append(SKILL_ZHIXI)
    if (target, SKILL_ZHIXI) not in w.standard_runtime.installed:
        w.standard_runtime.install(w, target, [SKILL_ZHIXI],
                                   template_id=w.players[owner].character.template_id)
    state = _state(w, owner, sid)
    granted = state.setdefault('granted', [])
    if target not in granted:
        granted.append(target)
    state['turn'] = w.turn_state['number']


def meibu_ready_cleanup(w, owner, sid):
    state = _peek(w, owner, sid)
    return bool(state.get('granted')) \
        and state.get('turn') == w.turn_state['number']


def meibu_cleanup(rt, w, ctx, sid, effect):
    """魅步：临时授予的[止息]在本回合结束后失效。"""
    owner = ctx['owner']
    state = _state(w, owner, sid)
    for pid in list(state.get('granted') or []):
        character = w.players[pid].character
        if SKILL_ZHIXI in character.acquired_skills:
            character.acquired_skills.remove(SKILL_ZHIXI)
        character.skill_state.pop(SKILL_ZHIXI, None)
    state['granted'] = []


def zhixi(rt, w, ctx, sid, effect):
    """止息：使用【杀】或锦囊牌时须弃一张手牌，否则此牌无效；
    因止息弃置的牌由授予者获得。"""
    owner = ctx['owner']
    event = ctx['event']
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        event.payload['li_nullified'] = True
        return
    uid = choose(w, ctx, sid, 'select_skill_card', target=owner, candidates=hand)
    if uid not in hand:
        raise RuleError('止息 requires one hand card')
    beneficiary = _peek(w, owner, sid).get('beneficiary')
    if beneficiary in w.players and w.players[beneficiary].alive \
            and beneficiary != owner:
        w.move_cards([uid], 'HAND', beneficiary, reason='zhixi', actor=owner,
                     source_skill=sid)
    else:
        w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner,
                     source_skill=sid)


def zhixi_nullify_ready(w, owner, event):
    use_id = event.payload.get('use_id')
    if not use_id:
        return False
    use = next((item for item in w.events if item.event_id == use_id), None)
    return bool(use is not None and use.payload.get('li_nullified'))


def zhixi_nullify(rt, w, ctx, sid, effect):
    """止息：未弃牌的牌对当前目标无效。"""
    event = ctx['event']
    use_id = event.payload.get('use_id')
    use = next((item for item in w.events if item.event_id == use_id), None)
    if use is not None and use.payload.get('li_nullified'):
        event.payload['effect_nullified'] = True


def _equipment_on_field(w):
    return [(pid, uid) for pid in w.players
            for uid in w.players[pid].equipment_slots.values()]


def mumu_ready(w, owner):
    return bool(_equipment_on_field(w))


def mumu(rt, w, ctx, sid, effect):
    """穆穆：选择弃置场上装备（本阶段出杀次数+1）或获得场上装备。"""
    owner = ctx['owner']
    slots = _equipment_on_field(w)
    if not slots:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'discard'}, {'mode': 'gain'}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in ('discard', 'gain'):
        raise RuleError('穆穆 requires one of the two modes')
    options = [{'player': pid, 'card': uid} for pid, uid in slots]
    pick = choose(w, ctx, sid, 'choose_mode', options=options)
    if not isinstance(pick, dict):
        raise RuleError('穆穆 requires one equipment card')
    pid, uid = pick.get('player'), pick.get('card')
    if (pid, uid) not in slots:
        raise RuleError('穆穆 requires an equipment card on the field')
    if mode == 'discard':
        w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner,
                     source_skill=sid)
        w.add_modifier(property='slash_limit', operation='ADD', value=1,
                       player=owner, expires='PHASE_END', source_skill=sid)
    else:
        w.move_cards([uid], 'HAND', owner, reason='skill_gain', actor=owner,
                     source_skill=sid)


# ---------------- 星周不疑 ----------------

def huiyao_ready(w, owner):
    return bool(_others(w, owner))


def huiyao(rt, w, ctx, sid, effect):
    """慧夭：受到1点无来源伤害，摸一张且本回合手牌上限+1；
    然后令一名其他角色视为对另一名角色造成过1点伤害。"""
    owner = ctx['owner']
    others = _others(w, owner)
    if not others:
        return
    first = choose(w, ctx, sid, 'select_player', candidates=others)
    if first not in others:
        raise RuleError('慧夭 requires another living character')
    second_pool = [p for p in _living(w) if p != first]
    if not second_pool:
        return
    second = choose(w, ctx, sid, 'select_player', candidates=second_pool)
    if second not in second_pool:
        raise RuleError('慧夭 requires a second character')
    w.damage(None, owner, 1, skill=sid)
    if w.players[owner].alive:
        w.draw(owner, 1, reason='huiyao')
        w.add_modifier(property='hand_limit', operation='ADD', value=1,
                       player=owner, expires='TURN_END', source_skill=sid)
    history = w._new('DAMAGE', source=first, target=second,
                     payload={'amount': 0, 'final_amount': 1, 'history_only': True,
                              'counts_as_damage_history': True}, skill=sid)
    w._end(history)


def _took_damage_this_turn(w, owner):
    for event in w.events[_turn_start_index(w):]:
        if event.event_type == 'DAMAGE' and not event.cancelled \
                and event.target == owner and event.payload.get('final_amount', 0) > 0:
            return True
    return False


def quesong_ready(w, owner):
    return _took_damage_this_turn(w, owner) and bool(_living(w))


def quesong(rt, w, ctx, sid, effect):
    """雀颂：令一名角色选择摸三张并复原武将牌，或回复1点体力。"""
    owner = ctx['owner']
    candidates = _living(w)
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('雀颂 requires a living character')
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                    options=[{'mode': 'draw'}, {'mode': 'recover'}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'draw':
        if not w.players[target].alive:
            return
        if not w.players[target].face_up:
            w.turn_over(target)
        if w.players[target].chained:
            w.set_chained(target, False)
        w.draw(target, 3, reason='quesong')
    elif mode == 'recover':
        if w.players[target].alive:
            w.recover(target, 1, source=owner)
    else:
        raise RuleError('雀颂 requires draw or recover')


# ---------------- 李典 ----------------

def xunxun_ready(w, owner):
    return bool(w.zones[('DRAW_PILE', None, None)])


def xunxun(rt, w, ctx, sid, effect):
    """恂恂：观看牌堆顶四张，将其中两张置于牌堆顶，其余置于牌堆底。"""
    owner = ctx['owner']
    pile = w.zones[('DRAW_PILE', None, None)]
    cards = list(pile[:4])
    if not cards:
        return
    view = w._new('PRIVATE_VIEW', source=owner,
                  payload={'cards': list(cards), 'visible_to': [owner]}, skill=sid)
    w._stage(view, 'PRIVATE_VIEW')
    w._end(view)
    top_count = min(2, len(cards))
    answer = choose(w, ctx, sid, 'guanxing_plan', cards=list(cards))
    if not isinstance(answer, dict):
        raise RuleError('恂恂 requires a top/bottom arrangement')
    top = list(answer.get('top') or [])
    bottom = list(answer.get('bottom') or [])
    if len(top) + len(bottom) != len(cards) or set(top + bottom) != set(cards):
        raise RuleError('恂恂 must arrange exactly the viewed cards')
    if len(top) != top_count:
        raise RuleError('恂恂 must keep the declared number of cards on top')
    pile[:] = top + [uid for uid in pile if uid not in cards] + bottom


def xunxun_bottom(rt, w, ctx, sid, effect):
    """恂恂：结束阶段获得牌堆底的两张牌。"""
    owner = ctx['owner']
    w.draw(owner, 2, reason='xunxun', edge='BOTTOM')


def wangxi_ready(w, owner, event):
    if event.payload.get('final_amount', 0) <= 0:
        return False
    source, target = event.source, event.target
    if source == owner and target in w.players and target != owner:
        return True
    if target == owner and source in w.players and source != owner:
        return True
    return False


def wangxi(rt, w, ctx, sid, effect):
    """忘隙：对另一角色造成伤害或受到另一角色伤害后，各摸一张。"""
    owner = ctx['owner']
    event = ctx['event']
    source, target = event.source, event.target
    if source == owner and target != owner:
        other = target
    elif target == owner and source != owner:
        other = source
    else:
        return
    w.draw(owner, 1, reason='wangxi')
    if other in w.players and w.players[other].alive:
        w.draw(other, 1, reason='wangxi')


# ---------------- 潘濬 ----------------

def _used_cards_this_turn(w, actor):
    return [event for event in w.events[_turn_start_index(w):]
            if event.event_type == 'CARD_USE' and not event.cancelled
            and event.source == actor
            and 'CARD_USING' in event.payload.get('timings', [])]


def guanwei_ready(w, owner, event):
    actor = event.source
    if actor not in w.players or not w.players[actor].alive:
        return False
    uses = _used_cards_this_turn(w, actor)
    if len(uses) <= 1:
        return False
    suits = {use.payload.get('card_view', {}).get('suit') for use in uses}
    if None in suits or len(suits) != 1:
        return False
    return bool(_pool(w, owner))


def guanwei(rt, w, ctx, sid, effect):
    """观微：弃一张牌，令该角色摸两张，然后获得一个额外出牌阶段。"""
    owner = ctx['owner']
    target = ctx['event'].source
    pool = _pool(w, owner)
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', target=owner, candidates=pool)
    if uid not in pool:
        raise RuleError('观微 requires one card of the owner')
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner,
                 source_skill=sid)
    if target in w.players and w.players[target].alive:
        w.draw(target, 2, reason='guanwei')
    state = _state(w, owner, sid)
    state.setdefault('extra_play', []).append(
        {'player': target, 'turn': w.turn_state['number']})


def gongqing_ready(w, owner, event):
    source = event.source
    if source not in w.players or source == owner:
        return False
    if event.payload.get('amount', 0) <= 0:
        return False
    return w.attack_range(source) != 3


def gongqing(rt, w, ctx, sid, effect):
    """公清：伤害来源攻击范围小于3时只受1点，大于3时伤害+1。"""
    ctx['event'].payload['amount'] = (
        1 if w.attack_range(ctx['event'].source) < 3
        else ctx['event'].payload['amount'] + 1)


# ---------------- 苏飞 ----------------

def zhengjian(rt, w, ctx, sid, effect):
    """诤荐：结束阶段选择一名角色，下回合开始时按其期间用牌数摸牌。"""
    owner = ctx['owner']
    candidates = _living(w)
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('诤荐 requires a living character')
    state = _state(w, owner, sid)
    state['target'] = target
    state['turn'] = w.turn_state['number']
    state['index'] = len(w.events)


def zhengjian_resolve_ready(w, owner, sid):
    state = _peek(w, owner, sid)
    return state.get('target') in w.players \
        and w.turn_state['number'] > state.get('turn', w.turn_state['number'])


def zhengjian_resolve(rt, w, ctx, sid, effect):
    """诤荐：下个回合开始时结算该角色摸牌。"""
    owner = ctx['owner']
    state = _state(w, owner, sid)
    target = state.pop('target', None)
    start = state.pop('index', 0)
    state.pop('turn', None)
    if target not in w.players or not w.players[target].alive:
        return
    count = 0
    for event in w.events[start:]:
        if event.cancelled or event.source != target:
            continue
        if event.event_type == 'CARD_USE' \
                and 'CARD_USING' in event.payload.get('timings', []):
            count += 1
        elif event.event_type == 'CARD_RESPONSE' and event.payload.get('card_view'):
            count += 1
    amount = min(count, w.players[target].max_hp, 5)
    if amount > 0:
        w.draw(target, amount, reason='zhengjian')


def gaoyuan_ready(w, owner, sid, event):
    state = _peek(w, owner, sid)
    target = state.get('target')
    if target not in w.players or not w.players[target].alive:
        return False
    if target == owner or event.target != owner:
        return False
    use_id = event.payload.get('use_id')
    use = next((item for item in w.events if item.event_id == use_id), None)
    if use is not None and use.source == target:
        return False
    return bool(_pool(w, owner))


def gaoyuan(rt, w, ctx, sid, effect):
    """告援：弃一张牌，将此【杀】转移给有“诤荐”标记的角色。"""
    owner = ctx['owner']
    event = ctx['event']
    target = _peek(w, owner, sid).get('target')
    pool = _pool(w, owner)
    if not pool or target not in w.players or not w.players[target].alive:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', target=owner, candidates=pool)
    if uid not in pool:
        raise RuleError('告援 requires one card of the owner')
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner,
                 source_skill=sid)
    event.target = target


# ---------------- 董承 ----------------

def _gained_hand_this_turn(w, owner):
    total = 0
    for event in w.events[_turn_start_index(w):]:
        if event.event_type != 'CARD_MOVE' or event.cancelled or event.target != owner:
            continue
        destination = tuple(event.payload.get('to') or ())
        if destination and destination[0] == 'HAND':
            total += len(event.payload.get('cards') or [])
    return total


def chengzhao_ready(w, owner):
    if _gained_hand_this_turn(w, owner) < 2:
        return False
    if not w.cards_in(owner, '手牌'):
        return False
    return any(p != owner and w.players[p].alive and w.cards_in(p, '手牌')
               for p in w.players)


def chengzhao(rt, w, ctx, sid, effect):
    """承诏：与一名角色拼点，赢则视为对其使用一张无视防具的【杀】。"""
    owner = ctx['owner']
    own = list(w.cards_in(owner, '手牌'))
    candidates = [p for p in _others(w, owner) if w.cards_in(p, '手牌')]
    if not own or not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('承诏 requires a character with hand cards')
    own_card = choose(w, ctx, sid, 'select_skill_card', target=owner,
                      candidates=own)
    if own_card not in own:
        raise RuleError('承诏 requires one own hand card')
    their_hand = list(w.cards_in(target, '手牌'))
    their_card = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                        target=target, candidates=their_hand)
    if their_card not in their_hand:
        raise RuleError('承诏 requires one hand card of the target')
    result = w.pindian(owner, target, own_card, their_card)
    if result != 'WIN' or not w.players[target].alive:
        return
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, rank_verification='pending')
    permission = {'owner': owner, 'skill_id': sid, 'name': '杀',
                  'authorized_stage': 'SKILL_REQUEST', 'ignore_distance': True,
                  'ignore_limit': True, 'declared_targets': [target]}
    previous = getattr(w, '_active_skill_use_permission', None)
    w.add_modifier(property='ignore_armor', value=True, player=owner,
                   expires='PHASE_END', source_skill=sid)
    w._active_skill_use_permission = permission
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


# ---------------- 陈琳 ----------------

def _bifa_marks(w, owner, sid):
    return _peek(w, owner, sid).get('marks') or {}


def bifa_ready(w, owner, sid):
    if not w.cards_in(owner, '手牌'):
        return False
    marks = _bifa_marks(w, owner, sid)
    return any(p != owner and not marks.get(p) for p in _living(w))


def bifa(rt, w, ctx, sid, effect):
    """笔伐：将一张手牌扣置在没有“笔伐”牌的一名其他角色武将旁。"""
    owner = ctx['owner']
    state = _state(w, owner, sid)
    marks = state.setdefault('marks', {})
    candidates = [p for p in _others(w, owner) if not marks.get(p)]
    hand = list(w.cards_in(owner, '手牌'))
    if not candidates or not hand:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('笔伐 requires a character without a 笔伐 card')
    uid = choose(w, ctx, sid, 'select_skill_card', target=owner, candidates=hand)
    if uid not in hand:
        raise RuleError('笔伐 requires one own hand card')
    w.move_cards([uid], 'SPECIAL_ZONE', target, reason='bifa', actor=owner,
                 source_skill=sid)
    marks[target] = [uid]


def bifa_pending_ready(w, owner, sid, event):
    target = event.source
    marks = _bifa_marks(w, owner, sid)
    uids = [uid for uid in (marks.get(target) or [])
            if w.locate(uid)[:2] == ('SPECIAL_ZONE', target)]
    return bool(uids)


def bifa_resolve(rt, w, ctx, sid, effect):
    """笔伐：目标准备阶段观看笔伐牌，选择交同类手牌并获得，或移去并失去1点体力。"""
    owner = ctx['owner']
    target = ctx['event'].source
    state = _state(w, owner, sid)
    marks = state.setdefault('marks', {})
    uids = [uid for uid in (marks.get(target) or [])
            if w.locate(uid)[:2] == ('SPECIAL_ZONE', target)]
    if not uids:
        marks.pop(target, None)
        return
    uid = uids[0]
    view = w._new('PRIVATE_VIEW', source=target,
                  payload={'cards': [uid], 'visible_to': [target]}, skill=sid)
    w._stage(view, 'PRIVATE_VIEW')
    w._end(view)
    category = _category(w, uid, target)
    matching = [u for u in w.cards_in(target, '手牌')
                if _category(w, u, target) == category]
    options = ([{'mode': 'give'}] if matching else []) + [{'mode': 'lose_hp'}]
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                    options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'give':
        pick = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                      target=target, candidates=matching)
        if pick not in matching:
            raise RuleError('笔伐 requires one same-category hand card')
        w.move_cards([pick], 'HAND', owner, reason='bifa_gain', actor=target,
                     source_skill=sid)
        w.move_cards([uid], 'HAND', target, reason='bifa_gain', actor=target,
                     source_skill=sid)
    elif mode == 'lose_hp':
        w.move_cards([uid], 'DISCARD_PILE', reason='bifa', actor=target,
                     source_skill=sid)
        if w.players[target].alive:
            w.lose_hp(target, 1, source=owner)
    else:
        raise RuleError('笔伐 requires one of the two options')
    marks.pop(target, None)


def songci_ready(w, owner, sid):
    for pid in _living(w):
        if w.usage_counter.get((owner, sid, 'target', pid), 0):
            continue
        hand = len(w.cards_in(pid, '手牌'))
        if hand != w.players[pid].hp:
            return True
    return False


def songci(rt, w, ctx, sid, effect):
    """颂词：手牌少于体力的角色摸两张，或手牌多于体力的角色弃两张；每名角色限一次。"""
    owner = ctx['owner']
    candidates = [p for p in _living(w)
                  if not w.usage_counter.get((owner, sid, 'target', p), 0)
                  and len(w.cards_in(p, '手牌')) != w.players[p].hp]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('颂词 requires an eligible character')
    hand = len(w.cards_in(target, '手牌'))
    if hand < w.players[target].hp:
        w.draw(target, 2, reason='songci')
    else:
        pool = list(w.cards_in(target, '手牌'))
        if len(pool) < 2:
            return
        answer = choose(w, ctx, sid, 'select_cards', choice_owner=target,
                        target=target, candidates=pool, min=2, max=2)
        picked = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(picked, list) or len(picked) != 2 \
                or not set(picked) <= set(pool):
            raise RuleError('颂词 requires exactly two hand cards')
        w.move_cards(picked, 'DISCARD_PILE', reason='discard', actor=target,
                     source_skill=sid)
    w.usage_counter[(owner, sid, 'target', target)] = 1


# ---------------- 陶谦 ----------------

def zhaohuo(rt, w, ctx, sid, effect):
    """招祸：有角色进入濒死时，体力上限变为1并摸X张（减少的上限，至少1）。"""
    owner = ctx['owner']
    old = w.players[owner].max_hp
    delta = 1 - old
    if delta:
        w.change_max_hp(owner, delta)
    amount = max(1, old - 1)
    if w.players[owner].alive:
        w.draw(owner, amount, reason='zhaohuo')


def yixiang_ready(w, owner):
    names = {_name(w, uid, owner) for uid in w.cards_in(owner, '手牌')}
    return any(_category(w, uid, owner) == '基本牌'
               and _name(w, uid, owner) not in names
               for uid in w.zones[('DRAW_PILE', None, None)])


def yixiang(rt, w, ctx, sid, effect):
    """义襄：随机获得牌堆里一张自己没有的基本牌。"""
    owner = ctx['owner']
    names = {_name(w, uid, owner) for uid in w.cards_in(owner, '手牌')}
    pool = [uid for uid in w.zones[('DRAW_PILE', None, None)]
            if _category(w, uid, owner) == '基本牌'
            and _name(w, uid, owner) not in names]
    if not pool:
        return
    uid = w.rng.choice(pool)
    w.move_cards([uid], 'HAND', owner, reason='yixiang', actor=owner,
                 source_skill=sid)


def yirang_ready(w, owner):
    return any(p != owner and w.players[p].max_hp > w.players[owner].max_hp
               for p in _living(w))


def yirang(rt, w, ctx, sid, effect):
    """揖让：将所有非基本牌交给体力上限更大的一名其他角色，
    调整体力上限至与其相同，并回复等量体力。"""
    owner = ctx['owner']
    candidates = [p for p in _others(w, owner)
                  if w.players[p].max_hp > w.players[owner].max_hp]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('揖让 requires a character with a larger max HP')
    cards = [uid for uid in w.cards_in(owner, '手牌')
             if _category(w, uid, owner) != '基本牌']
    if cards:
        w.move_cards(cards, 'HAND', target, reason='give', actor=owner,
                     source_skill=sid)
    delta = w.players[target].max_hp - w.players[owner].max_hp
    if delta > 0:
        w.change_max_hp(owner, delta)
    if cards and w.players[owner].alive:
        w.recover(owner, len(cards), source=owner)


EFFECTS = {
    'LI_XUEHEN': xuehen,
    'LI_HUXIAO': huxiao,
    'LI_WUJI': wuji,
    'LI_MEIBU': meibu,
    'LI_MEIBU_CLEANUP': meibu_cleanup,
    'LI_ZHIXI': zhixi,
    'LI_ZHIXI_NULLIFY': zhixi_nullify,
    'LI_MUMU': mumu,
    'LI_HUIYAO': huiyao,
    'LI_QUESONG': quesong,
    'LI_XUNXUN': xunxun,
    'LI_XUNXUN_BOTTOM': xunxun_bottom,
    'LI_WANGXI': wangxi,
    'LI_GUANWEI': guanwei,
    'LI_GONGQING': gongqing,
    'LI_ZHENGJIAN': zhengjian,
    'LI_ZHENGJIAN_RESOLVE': zhengjian_resolve,
    'LI_GAOYUAN': gaoyuan,
    'LI_CHENGZHAO': chengzhao,
    'LI_BIFA': bifa,
    'LI_BIFA_RESOLVE': bifa_resolve,
    'LI_SONGCI': songci,
    'LI_ZHAOHUO': zhaohuo,
    'LI_YIXIANG': yixiang,
    'LI_YIRANG': yirang,
}

EXPRESSIONS = {
    'LI_XUEHEN_READY': lambda w, ctx, args: xuehen_ready(w, args[0]),
    'LI_WUJI_READY': lambda w, ctx, args: wuji_ready(w, args[0]),
    'LI_MEIBU_READY': lambda w, ctx, args: meibu_ready(w, args[0], ctx['event']),
    'LI_MEIBU_CLEANUP_READY': lambda w, ctx, args: meibu_ready_cleanup(
        w, args[0], args[1]),
    'LI_ZHIXI_NULLIFY_READY': lambda w, ctx, args: zhixi_nullify_ready(
        w, args[0], ctx['event']),
    'LI_MUMU_READY': lambda w, ctx, args: mumu_ready(w, args[0]),
    'LI_HUIYAO_READY': lambda w, ctx, args: huiyao_ready(w, args[0]),
    'LI_QUESONG_READY': lambda w, ctx, args: quesong_ready(w, args[0]),
    'LI_XUNXUN_READY': lambda w, ctx, args: xunxun_ready(w, args[0]),
    'LI_WANGXI_READY': lambda w, ctx, args: wangxi_ready(
        w, args[0], ctx['event']),
    'LI_GUANWEI_READY': lambda w, ctx, args: guanwei_ready(
        w, args[0], ctx['event']),
    'LI_GONGQING_READY': lambda w, ctx, args: gongqing_ready(
        w, args[0], ctx['event']),
    'LI_ZHENGJIAN_RESOLVE_READY': lambda w, ctx, args: zhengjian_resolve_ready(
        w, args[0], args[1]),
    'LI_GAOYUAN_READY': lambda w, ctx, args: gaoyuan_ready(
        w, args[0], args[1], ctx['event']),
    'LI_CHENGZHAO_READY': lambda w, ctx, args: chengzhao_ready(w, args[0]),
    'LI_BIFA_READY': lambda w, ctx, args: bifa_ready(w, args[0], args[1]),
    'LI_BIFA_PENDING': lambda w, ctx, args: bifa_pending_ready(
        w, args[0], args[1], ctx['event']),
    'LI_SONGCI_READY': lambda w, ctx, args: songci_ready(w, args[0], args[1]),
    'LI_YIXIANG_READY': lambda w, ctx, args: yixiang_ready(w, args[0]),
    'LI_YIRANG_READY': lambda w, ctx, args: yirang_ready(w, args[0]),
}
