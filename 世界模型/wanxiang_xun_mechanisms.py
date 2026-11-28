"""万象·巽 技能机制。

只有通用原语：程序声明参数（目标数、限制、分支状态），这里实现
“先完成全部选择，再写入副作用”的执行体、合法选项枚举与被动查询。
角色身份不参与分发。
"""
from .core import RuleError
from .advanced_mechanisms import choose

SLASH = ['杀', '火杀', '雷杀']
SUITS = ('spade', 'heart', 'club', 'diamond')
DAMAGE_TRICKS = ['决斗', '南蛮入侵', '万箭齐发', '火攻']

SKILL_MIAOJIAN = 'myriad.孙寒华.skill_2'
SKILL_LIANHUA = 'myriad.孙寒华.skill_3'
SKILL_JIANXIONG = 'myriad.曹婴.skill_3'
SKILL_XINGSHANG = 'myriad.曹婴.skill_4'
FENG = '锋'


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _state(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict):
        state = {}
        w.players[owner].character.skill_state[sid] = state
    return state


def _level(w, owner, sid):
    level = _state(w, owner, sid).get('level', 1)
    return level if type(level) is int and 1 <= level <= 3 else 1


def _round_number(w):
    from .active_mechanisms import round_info
    return round_info(w)[0]


def _charge_round(w, owner, sid, program):
    """每轮限一次：活动与响应共用同一回合计数。"""
    limit = program.get('xun_round_limit')
    if limit is None:
        return
    key = (owner, sid, 'round', _round_number(w))
    if w.usage_counter.get(key, 0) >= limit:
        raise RuleError('Skill round quota exhausted')
    w.usage_counter[key] = w.usage_counter.get(key, 0) + 1


# --- 孙寒华 ---------------------------------------------------------------

def _target_id(value):
    if isinstance(value, (list, tuple)):
        return value[0] if len(value) == 1 else None
    return value


def chongxu(rt, w, ctx, sid, effect):
    """冲虚：准备阶段至多选择两项；仅选一项时额外摸两张牌。"""
    owner = ctx['owner']
    picked = []
    for _ in range(2):
        available = []
        if _level(w, owner, SKILL_MIAOJIAN) < 3:
            available.append(1)
        if _level(w, owner, SKILL_LIANHUA) < 3:
            available.append(2)
        available.append(3)
        available = [pick for pick in available if pick not in picked]
        options = [{'pick': pick} for pick in available] + [{'pick': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        pick = answer.get('pick') if isinstance(answer, dict) else None
        if pick is None:
            break
        if pick not in available:
            raise RuleError('冲虚 requires an enumerated option')
        picked.append(pick)
    if not picked:
        raise RuleError('冲虚 requires at least one option')
    if 1 in picked:
        _state(w, owner, SKILL_MIAOJIAN)['level'] = min(3, _level(w, owner, SKILL_MIAOJIAN) + 1)
    if 2 in picked:
        _state(w, owner, SKILL_LIANHUA)['level'] = min(3, _level(w, owner, SKILL_LIANHUA) + 1)
    if 3 in picked:
        w.draw(owner, 2, reason='chongxu')
    if len(picked) == 1:
        w.draw(owner, 2, reason='chongxu_extra')


def _miaojian_output(w, owner, uid, level):
    category = w.effective(uid, 'category', owner)
    name = w.effective(uid, 'name', owner)
    if level == 1:
        if name in SLASH:
            return '杀'
        if category == '锦囊牌':
            return '无中生有'
        return None
    if level == 2:
        return '杀' if category == '基本牌' else '无中生有'
    return None


def miaojian(rt, w, ctx, sid, effect):
    """妙剑：按等级将材料当【刺杀】（合法简化为无距离【杀】）或【无中生有】。"""
    owner = ctx['owner']
    args = ctx['args']
    level = _level(w, owner, sid)
    cards = list(args.get('cards') or [])
    reward = args.get('reward') if isinstance(args.get('reward'), dict) else {}
    if level >= 3:
        if cards:
            raise RuleError('妙剑三级 does not take materials')
        name = reward.get('name')
        if name not in ('杀', '无中生有'):
            raise RuleError('妙剑 requires a declared output')
    else:
        if len(cards) != 1:
            raise RuleError('妙剑 requires exactly one material card')
        name = _miaojian_output(w, owner, cards[0], level)
        if name is None:
            raise RuleError('妙剑 material does not match its current level')
    target = _target_id(args.get('target'))
    if name == '杀':
        if target not in w.players or target == owner or not w.players[target].alive:
            raise RuleError('妙剑 requires another living target')
    else:
        target = owner
    virtual = w.virtual_card(name, cards)
    virtual.update(source_skill=sid, rank_verification='pending')
    if name == '杀':
        # 原文的[刺杀]：目标用【闪】抵消后须弃一张手牌，否则仍受 1 点伤害。
        virtual['assassinate'] = True
    elif level >= 3:
        virtual['no_response'] = True
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': name,
                                      'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': True,
                                      'ignore_distance': level >= 3}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


def assassinate_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'CARD_RESPONSE':
        return False
    if event.payload.get('name') != '闪':
        return False
    window = next((x for x in w.response_windows
                   if x.window_id == event.payload.get('window_id')), None)
    if window is None:
        return False
    use = next((x for x in w.events if x.event_id == window.source_event), None)
    if use is None or use.source != owner:
        return False
    return bool((use.payload.get('card_view') or {}).get('assassinate'))


def assassinate(rt, w, ctx, sid, effect):
    """刺杀：目标用【闪】后须弃一张手牌，否则仍受到 1 点伤害。"""
    event = ctx['event']
    responder = event.source
    if responder not in w.players or not w.players[responder].alive:
        return
    window = next((x for x in w.response_windows
                   if x.window_id == event.payload.get('window_id')), None)
    use = next((x for x in w.events if x.event_id == (window.source_event if window else None)), None)
    if use is None:
        return
    hand = list(w.cards_in(responder, '手牌'))
    if hand:
        uid = hand[0] if len(hand) == 1 else choose(
            w, ctx, sid, 'select_skill_card', choice_owner=responder,
            target=responder, candidates=hand)
        if uid not in hand:
            raise RuleError('刺杀 requires one hand card')
        w.move_cards([uid], 'DISCARD_PILE', None, reason='discard',
                     actor=responder, source_skill=sid)
        return
    w.damage(use.source, responder, amount=1,
             card_view=use.payload.get('card_view'),
             subcards=use.payload.get('subcards'), card_use=use.event_id)


def lianhua(rt, w, ctx, sid, effect):
    """莲华：成为其他角色【杀】的目标时摸一张，并按等级判定/弃牌取消。"""
    owner = ctx['owner']
    event = ctx['event']
    level = _level(w, owner, sid)
    cancel = False
    discarded = None
    if level >= 3:
        source = event.source
        pool = list(w.cards_in(source, '手牌')) if source in w.players \
            and w.players[source].alive else []
        if pool:
            answer = choose(w, ctx, sid, 'choose_mode', choice_owner=source,
                            options=[{'discard': True}, {'discard': False}])
            if isinstance(answer, dict) and answer.get('discard'):
                picked = choose(w, ctx, sid, 'select_skill_card', choice_owner=source,
                                candidates=pool)
                if picked not in pool:
                    raise RuleError('莲华 discard must belong to the slash source')
                discarded = picked
        cancel = discarded is None
    w.draw(owner, 1, reason='lianhua')
    if level == 2:
        judgment = w.judge(owner, retain=False,
                           purpose={'kind': 'SKILL', 'source_skill': sid,
                                    'source_player': owner})
        cancel = judgment.get('suit') == 'spade'
    if discarded is not None:
        w.move_cards([discarded], 'DISCARD_PILE', reason='discard',
                     actor=event.source, source_skill=sid)
    if cancel:
        event.payload['effect_nullified'] = True


# --- 曹婴 ---------------------------------------------------------------

def lingren_ready(w, ctx, args):
    owner = args[0]
    event = ctx.get('event')
    if event is None or event.event_type != 'TARGET':
        return False
    use = next((x for x in w.events if x.event_id == event.payload.get('use_id')), None)
    if use is None or use.source != owner:
        return False
    name = (use.payload.get('card_view') or {}).get('name')
    if name not in SLASH and name not in DAMAGE_TRICKS:
        return False
    # 同一张牌只结算一次凌人：仅在其第一个目标确认时触发，由玩家在其中选择目标。
    return not any(item.event_type == 'TARGET'
                   and item.event_id != event.event_id
                   and item.payload.get('use_id') == use.event_id
                   for item in w.events)


def lingren(rt, w, ctx, sid, effect):
    """凌人：猜测目标手牌类别，按猜对项数加伤/摸牌/临时获得技能。"""
    owner = ctx['owner']
    event = ctx['event']
    use = next((x for x in w.events if x.event_id == event.payload.get('use_id')), None)
    candidates = []
    if use is not None:
        candidates = [p for p in (use.payload.get('targets') or [])
                      if p != owner and p in w.players and w.players[p].alive]
    if not candidates:
        return
    target = candidates[0] if len(candidates) == 1 else choose(
        w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('凌人 requires one of the card targets')
    actual = set()
    for uid in w.cards_in(target, '手牌'):
        category = w.effective(uid, 'category', target)
        if category == '基本牌':
            actual.add('basic')
        elif category == '锦囊牌':
            actual.add('trick')
        else:
            actual.add('equip')
    options = [{'basic': basic, 'trick': trick, 'equip': equip}
               for basic in (False, True) for trick in (False, True)
               for equip in (False, True)]
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    if not isinstance(answer, dict):
        raise RuleError('凌人 requires a complete guess')
    correct = sum(1 for key in ('basic', 'trick', 'equip')
                  if bool(answer.get(key)) == (key in actual))
    use = next((x for x in w.events if x.event_id == event.payload.get('use_id')), None)
    if correct >= 1 and use is not None:
        use.payload['liegong_bonus'] = use.payload.get('liegong_bonus', 0) + 1
    if correct >= 2:
        w.draw(owner, 2, reason='lingren')
    if correct == 3:
        template = w.players[owner].character.template_id
        for gained in (SKILL_JIANXIONG, SKILL_XINGSHANG):
            w.acquire_skill(owner, template, gained)
        _state(w, owner, sid)['temp_since'] = w.turn_state['number']


def lingren_release_ready(w, ctx, args):
    owner = ctx['owner']
    if w.turn_state.get('actor') != owner:
        return False
    state = w.players[owner].character.skill_state.get(ctx['skill_id']) or {}
    since = state.get('temp_since')
    return since is not None and since != w.turn_state['number']


def lingren_release(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = _state(w, owner, sid)
    state.pop('temp_since', None)
    for gained in (SKILL_JIANXIONG, SKILL_XINGSHANG):
        _release_skill(w, owner, gained)


def _release_skill(w, pid, sid):
    data = w.standard_runtime.installed.pop((pid, sid), None)
    if not data:
        return
    if sid in w.players[pid].character.acquired_skills:
        w.players[pid].character.acquired_skills.remove(sid)
    for stage, handlers in list(w.triggers.handlers.items()):
        w.triggers.handlers[stage] = [
            item for item in handlers if not (item[1] == sid and item[3] == pid)]


def fujian_ready(w, ctx, args):
    owner = ctx['owner']
    alive = _living(w)
    if not alive or any(not w.cards_in(pid, '手牌') for pid in alive):
        return False
    return any(pid != owner for pid in alive)


def fujian(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    alive = _living(w)
    if not alive or any(not w.cards_in(pid, '手牌') for pid in alive):
        return
    count = min(len(w.cards_in(pid, '手牌')) for pid in alive)
    others = [pid for pid in alive if pid != owner and w.cards_in(pid, '手牌')]
    if not others or count <= 0:
        return
    target = w.rng.choice(others)
    cards = list(w.cards_in(target, '手牌'))
    shown = w.rng.sample(cards, min(count, len(cards)))
    event = w._new('PRIVATE_VIEW', source=target,
                   payload={'cards': shown, 'visible_to': [owner], 'hand_owner': target},
                   skill=sid)
    w._stage(event, 'PRIVATE_VIEW')
    w._end(event)


def xingshang_ready(w, ctx, args):
    owner = ctx['owner']
    target = ctx['event'].target
    if target == owner or target not in w.players:
        return False
    return any(values for key, values in w.zones.items() if key[1] == target)


def xingshang(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['event'].target
    if target not in w.players or target == owner:
        return
    cards = [uid for key, values in w.zones.items() if key[1] == target for uid in values]
    if cards:
        w.move_cards(cards, 'HAND', owner, reason='skill_gain', actor=owner,
                     source_skill=sid)


# --- 李傕 ---------------------------------------------------------------

def langxi_ready(w, ctx, args):
    owner = ctx['owner']
    hp = w.players[owner].hp
    return any(pid != owner and w.players[pid].hp <= hp for pid in _living(w))


def langxi(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    hp = w.players[owner].hp
    others = [pid for pid in _living(w) if pid != owner and w.players[pid].hp <= hp]
    if not others:
        raise RuleError('狼袭 requires another living character with HP not greater')
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('狼袭 requires an enumerated target')
    amount = w.rng.randint(0, 2)
    ctx['event'].payload['langxi_amount'] = amount
    if amount:
        w.damage(owner, target, amount=amount, skill=sid)


def yisuan_ready(w, ctx, args):
    owner = ctx['owner']
    event = ctx['event']
    payload = event.payload
    if w.players[owner].max_hp <= 1:
        return False
    if payload.get('reason') != 'use_cleanup':
        return False
    if (payload.get('to') or ('',))[0] != 'DISCARD_PILE':
        return False
    parent = next((x for x in w.events if x.event_id == event.parent_event), None)
    if parent is None or parent.event_type != 'CARD_USE' or parent.source != owner:
        return False
    return any(uid in w.cards and w.cards[uid].category == '锦囊牌'
               for uid in (payload.get('cards') or []))


def yisuan(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    pool = [uid for uid in (event.payload.get('cards') or [])
            if uid in w.cards and w.cards[uid].category == '锦囊牌']
    if not pool:
        raise RuleError('亦算 requires a trick card entering the discard pile')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('亦算 requires an enumerated card')
    if w.players[owner].max_hp <= 1:
        raise RuleError('亦算 cannot reduce max HP below one')
    w.change_max_hp(owner, -1)
    w.move_cards([uid], 'HAND', owner, reason='skill_gain', actor=owner, source_skill=sid)


# --- 李通 ---------------------------------------------------------------

def _feng_pool(w, event):
    return [uid for uid in (event.payload.get('subcards') or [])
            if uid in w.cards and w.locate(uid)[0] in ('PROCESSING', 'DISCARD_PILE', 'TABLE')]


def feng_ready(w, ctx, args):
    return ctx['event'].target == ctx['owner'] and bool(_feng_pool(w, ctx['event']))


def feng_count(w, ctx, args):
    return len(w.zones.get(('SPECIAL_ZONE', args[0], FENG), []))


def feng_place(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    pool = _feng_pool(w, ctx['event'])
    if not pool:
        raise RuleError('推锋 requires a damaging card')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('推锋 requires an enumerated damaging card')
    w.move_cards([uid], 'SPECIAL_ZONE', owner, special=FENG, reason='feng',
                 actor=owner, source_skill=sid)


def feng_harvest(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = list(w.zones.get(('SPECIAL_ZONE', owner, FENG), []))
    if not cards:
        return
    w.move_cards(cards, 'HAND', owner, reason='skill_gain', actor=owner, source_skill=sid)
    w.draw(owner, len(cards), reason='tuifeng')
    w.add_modifier(property='slash_limit', operation='ADD', value=len(cards),
                   player=owner, expires='TURN_END', source_skill=sid)


# --- 毛玠 ---------------------------------------------------------------

def bingqing_ready(w, ctx, args):
    owner = ctx['owner']
    event = ctx['event']
    if event.source != owner:
        return False
    if w.turn_state['actor'] != owner or w.phase_state['phase'] != 'PLAY':
        return False
    suit = (event.payload.get('card_view') or {}).get('suit')
    if suit not in SUITS:
        return False
    state = w.players[owner].character.skill_state.get(ctx['skill_id']) or {}
    suits = state.get('suits') if state.get('phase') == w.phase_state['number'] else []
    return suit not in (suits or [])


def bingqing(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    event = ctx['event']
    suit = (event.payload.get('card_view') or {}).get('suit')
    state = _state(w, owner, sid)
    if state.get('phase') != w.phase_state['number']:
        state.clear()
        state['phase'] = w.phase_state['number']
        state['suits'] = []
    suits = state['suits']
    count = len(suits) + 1
    options = [{'mode': 'pass'}]
    if count >= 2:
        options.append({'mode': 'draw'})
    if count >= 3:
        options.append({'mode': 'discard'})
    if count >= 4:
        options.append({'mode': 'damage'})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'draw':
        target = choose(w, ctx, sid, 'select_player', candidates=_living(w))
        if target not in w.players or not w.players[target].alive:
            raise RuleError('秉清 draw requires an enumerated living character')
        w.draw(target, 2, reason='bingqing')
    elif mode == 'discard':
        pool = [pid for pid in _living(w) if w.cards_in(pid, '区域内的牌')]
        if not pool:
            raise RuleError('秉清 has no character with a discardable area card')
        target = choose(w, ctx, sid, 'select_player', candidates=pool)
        if target not in pool:
            raise RuleError('秉清 discard requires an enumerated character')
        cards = list(w.cards_in(target, '区域内的牌'))
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=cards)
        if uid not in cards:
            raise RuleError('秉清 discard requires an enumerated card')
        w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    elif mode == 'damage':
        others = [pid for pid in _living(w) if pid != owner]
        if not others:
            raise RuleError('秉清 damage requires another living character')
        target = choose(w, ctx, sid, 'select_player', candidates=others)
        if target not in others:
            raise RuleError('秉清 damage requires an enumerated target')
        w.damage(owner, target, amount=1, skill=sid)
    elif mode != 'pass':
        raise RuleError('秉清 requires an enumerated option')
    if suit not in suits:
        suits.append(suit)


# --- 诸葛果 -------------------------------------------------------------

def qirang_ready(w, ctx, args):
    return any(w.cards[uid].category == '锦囊牌'
               for uid in w.zones.get(('DRAW_PILE', None, None), []))


def qirang(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    pile = list(w.zones.get(('DRAW_PILE', None, None), []))
    pool = [uid for uid in pile if w.cards[uid].category == '锦囊牌']
    if not pool:
        raise RuleError('祈禳 requires a trick card in the draw pile')
    uid = w.rng.choice(pool)
    w.move_cards([uid], 'HAND', owner, reason='skill_gain', actor=owner, source_skill=sid)
    state = _state(w, owner, sid)
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['cards'] = []
    state.setdefault('cards', []).append(uid)


# --- 鲁芝 ---------------------------------------------------------------

def qingzhong(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    w.draw(owner, 2, reason='qingzhong')
    state = _state(w, owner, sid)
    state['phase'] = w.phase_state['number']
    state['ready'] = True


def qingzhong_ready(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(ctx['skill_id']) or {}
    return bool(state.get('ready')) and state.get('phase') == w.phase_state['number']


def qingzhong_swap(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = _state(w, owner, sid)
    state['ready'] = False
    living = _living(w)
    if len(living) < 2:
        return
    counts = {pid: len(w.cards_in(pid, '手牌')) for pid in living}
    low = min(counts.values())
    candidates = [pid for pid in w.seat_order if pid != owner and pid in counts
                  and counts[pid] == low]
    if not candidates:
        return
    w.swap_hands(owner, candidates[0], skill=sid)


def weijing_slash(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    program = rt.installed[(owner, sid)]['program']
    target = _target_id(ctx['args'].get('target'))
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('卫境 requires another living target')
    _charge_round(w, owner, sid, program)
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': '杀',
                                      'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': True}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


# --- 合法选项枚举 -------------------------------------------------------

def active_options(w, owner, sid, program):
    """妙剑：按等级枚举材料、输出与目标（其余程序返回 None 交给通用枚举）。"""
    if program.get('xun_active') != 'miaojian':
        return None
    level = _level(w, owner, sid)
    others = [pid for pid in _living(w) if pid != owner]
    options = []
    if level >= 3:
        for target in others:
            options.append({'cards': [], 'target': target, 'reward': {'name': '杀'}})
        options.append({'cards': [], 'target': owner, 'reward': {'name': '无中生有'}})
        return options
    for uid in w.cards_in(owner, '手牌'):
        name = _miaojian_output(w, owner, uid, level)
        if name is None:
            continue
        if name == '杀':
            for target in others:
                if w.distance(owner, target) > w.attack_range(owner):
                    continue
                options.append({'cards': [uid], 'target': target, 'reward': {'name': '杀'}})
        else:
            options.append({'cards': [uid], 'target': owner,
                            'reward': {'name': '无中生有'}})
    return options


EFFECTS = {
    'XUN_CHONGXU': chongxu,
    'XUN_MIAOJIAN': miaojian,
    'XUN_ASSASSINATE': assassinate,
    'XUN_LIANHUA': lianhua,
    'XUN_LINGREN': lingren,
    'XUN_LINGREN_RELEASE': lingren_release,
    'XUN_FUJIAN': fujian,
    'XUN_XINGSHANG': xingshang,
    'XUN_LANGXI': langxi,
    'XUN_YISUAN': yisuan,
    'XUN_FENG_PLACE': feng_place,
    'XUN_FENG_HARVEST': feng_harvest,
    'XUN_BINGQING': bingqing,
    'XUN_QIRANG': qirang,
    'XUN_QINGZHONG': qingzhong,
    'XUN_QINGZHONG_SWAP': qingzhong_swap,
    'XUN_WEIJING_SLASH': weijing_slash,
}

EXPRESSIONS = {
    'XUN_LANGXI_READY': langxi_ready,
    'XUN_YISUAN_READY': yisuan_ready,
    'XUN_FENG_READY': feng_ready,
    'XUN_FENG_COUNT': feng_count,
    'XUN_BINGQING_READY': bingqing_ready,
    'XUN_QIRANG_READY': qirang_ready,
    'XUN_QINGZHONG_READY': qingzhong_ready,
    'XUN_FUJIAN_READY': fujian_ready,
    'XUN_XINGSHANG_READY': xingshang_ready,
    'XUN_LINGREN_READY': lingren_ready,
    'XUN_ASSASSINATE_READY': assassinate_ready,
    'XUN_LINGREN_RELEASE_READY': lingren_release_ready,
}
