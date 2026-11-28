"""一将成名系列机制函数与表达式。"""
from .advanced_mechanisms import choose
from .core import RuleError

MODE_KEY = '#jiangchi'


def jiangchi_mode(rt, w, ctx, sid, node):
    """将驰：选择一项——1 摸两张且本阶段不能使用杀；2 杀无距离且可多使用一张杀。"""
    owner = ctx['owner']
    answer = choose(w, ctx, sid, 'jiangchi_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in (1, 2):
        raise RuleError('将驰 requires mode 1 or mode 2')
    # 阶段内有效：标记随回合清理，查询在 杀 的合法动作生成处读取。
    w.turn_marks[(owner, MODE_KEY, 'mode')] = mode
    if mode == 1:
        w.draw(owner, 2, reason='jiangchi')
        w.add_modifier(property='card_name_prohibited',
                       value={'names': ['杀'], 'operations': ['USE', 'PLAY']},
                       player=owner, expires='PHASE_END', source_skill=sid)


def longyin_continue(rt, w, ctx, sid, node):
    """龙吟：弃一张牌，令使用杀的角色本阶段可继续使用杀；红色杀则摸一张。"""
    from .core import Zone
    owner = ctx['owner']
    event = ctx['event']
    source = event.source
    if w.phase_state.get('phase') != 'PLAY' or not source or source not in w.players:
        return
    pool = list(w.cards_in(owner, '手牌和装备区的牌'))
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('龙吟 requires discarding one own card')
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='longyin', actor=owner, source_skill=sid)
    w.grant_rule_charge(source, 'slash_limit_unlimited', 1)
    if (event.payload.get('card_view') or {}).get('color') == 'red':
        w.draw(owner, 1, reason='longyin')


def _damage_involves_owner(w, ctx, args):
    event = ctx['event']
    return ctx['owner'] in (event.source, event.target)


def yaoming_choice(rt, w, ctx, sid, node):
    """邀名：伤害后二选一——弃手牌数≥你的其他角色一张手牌，或令手牌数≤你的角色摸一张。"""
    from .core import Zone
    owner = ctx['owner']
    mine = len(w.cards_in(owner, '手牌'))
    rich = [p for p in w.players if p != owner and w.players[p].alive
            and len(w.cards_in(p, '手牌')) >= mine and w.cards_in(p, '手牌')]
    poor = [p for p in w.players if w.players[p].alive and len(w.cards_in(p, '手牌')) <= mine]
    modes = ([{'mode': 1}] if rich else []) + ([{'mode': 2}] if poor else [])
    if not modes:
        return
    answer = choose(w, ctx, sid, 'yaoming_mode', options=modes)
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 1:
        target = choose(w, ctx, sid, 'yaoming_target', candidates=rich)
        hand = list(w.cards_in(target, '手牌'))
        uid = choose(w, ctx, sid, 'yaoming_card', options=hand)
        if uid not in hand:
            raise RuleError('邀名 requires an existing hand card')
        w.move_cards([uid], Zone.DISCARD_PILE, None, reason='yaoming', actor=owner, source_skill=sid)
    elif mode == 2:
        target = choose(w, ctx, sid, 'yaoming_target', candidates=poor)
        w.draw(target, 1, reason='yaoming')
    else:
        raise RuleError('邀名 requires mode 1 or mode 2')


def wanglie_count(rt, w, ctx, sid, node):
    """往烈：记录出牌阶段已使用牌数（第一张牌享受无距离限制）。"""
    owner = ctx['owner']
    if w.phase_state.get('phase') != 'PLAY':
        return
    w.turn_marks[(owner, '#wanglie', 'n')] = w.turn_marks.get((owner, '#wanglie', 'n'), 0) + 1


def wanglie_seal(rt, w, ctx, sid, node):
    """往烈：令此牌不能被响应，然后本回合不能再使用牌。"""
    owner = ctx['owner']
    event = ctx['event']
    if event.source != owner or w.phase_state.get('phase') != 'PLAY':
        return
    event.payload['no_response'] = True
    w.add_modifier(property='card_use_prohibited', value=True, player=owner,
                   expires='TURN_END', source_skill=sid)


def _first_card_of_play(w, ctx, args):
    owner = ctx['owner']
    return w.phase_state.get('phase') == 'PLAY' and w.turn_marks.get((owner, '#wanglie', 'n'), 0) == 0


def _mode_two(w, ctx, args):
    return w.turn_marks.get((ctx['owner'], MODE_KEY, 'mode')) == 2


# ---------------- 一将·将1 ----------------

SLASH = ('杀', '火杀', '雷杀')
EQUIP = ('武器', '防具', '坐骑（-1）', '坐骑（+1）')


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _zone_pool(w, pid):
    return w.cards_in_zones(pid, ['HAND', 'EQUIPMENT', 'JUDGE'])


def _phase_start(w, phase):
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'PHASE_START' and item.payload.get('phase') == phase:
            start = index
    return start


def _always(w, ctx, args):
    return True


# 凌统 旋风

def xuanfeng_discard_ready(w, owner):
    total = 0
    for item in w.events[_phase_start(w, 'DISCARD'):]:
        if item.event_type != 'CARD_MOVE' or item.stage != 'AFTER_CARD_MOVE':
            continue
        if item.payload.get('reason') not in ('discard', '弃置'):
            continue
        for uid, old in (item.payload.get('from') or {}).items():
            if old[0] == 'HAND' and old[1] == owner:
                total += 1
    return total >= 2


def xuanfeng_lost_equip(w, ctx, args):
    owner = args[0]
    event = ctx['event']
    if event is None or event.event_type != 'CARD_MOVE' \
            or event.stage != 'AFTER_CARD_MOVE':
        return False
    for uid, old in (event.payload.get('from') or {}).items():
        if old[0] == 'EQUIPMENT' and old[1] == owner:
            return True
    return False


def xuanfeng(rt, w, ctx, sid, node):
    """旋风：弃置至多两名其他角色的共计两张牌，若在回合内则对其一造成1点伤害。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('last') == event.event_id:
        return
    state['last'] = event.event_id
    others = [p for p in _living(w) if p != owner and _zone_pool(w, p)]
    if not others:
        return
    first = choose(w, ctx, sid, 'select_player', candidates=others)
    if first not in others:
        raise RuleError('旋风 requires a character with cards')
    pool = _zone_pool(w, first)
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=first,
                 target=first, candidates=pool)
    if uid not in pool:
        raise RuleError('旋风 requires one card of the target')
    picked = [uid]
    owners = [first]
    second_pool = []
    for pid in _living(w):
        if pid == owner:
            continue
        remaining = _zone_pool(w, pid)
        if pid == first:
            if len(remaining) > 1:
                second_pool.append(pid)
        elif remaining:
            second_pool.append(pid)
    if second_pool:
        answer = choose(w, ctx, sid, 'choose_mode',
                        options=[{'second': True}, {'second': False}])
        if (answer.get('second') if isinstance(answer, dict) else None):
            second = choose(w, ctx, sid, 'select_player', candidates=second_pool)
            if second not in second_pool:
                raise RuleError('旋风 second target is not a legal candidate')
            pool2 = [u for u in _zone_pool(w, second) if u != uid]
            uid2 = choose(w, ctx, sid, 'select_skill_card', choice_owner=second,
                          target=second, candidates=pool2)
            if uid2 not in pool2:
                raise RuleError('旋风 requires a second card')
            picked.append(uid2)
            owners.append(second)
    w.move_cards(picked, 'DISCARD_PILE', None, reason='discard',
                 actor=owner, source_skill=sid)
    if w.turn_state.get('actor') == owner:
        unique = []
        for pid in owners:
            if pid not in unique:
                unique.append(pid)
        victim = unique[0] if len(unique) == 1 else choose(
            w, ctx, sid, 'select_player', candidates=unique)
        if victim not in unique:
            raise RuleError('旋风 damage target must be one of the involved characters')
        w.damage(owner, victim, 1, skill=sid)


# 吴国太 甘露/补益

def ganlu_ready(w, owner):
    pile = w.zones[('DRAW_PILE', None, None)]
    if any(w.effective(u, 'category', owner) in EQUIP for u in pile):
        return True
    return any(p != owner and w.players[p].alive and w.cards_in(p, '装备区的牌')
               for p in w.players)


def ganlu(rt, w, ctx, sid, node):
    """甘露：弃一张手牌，随机置入装备牌或移动场上一张装备牌。"""
    owner = ctx['owner']
    pile = w.zones[('DRAW_PILE', None, None)]
    random_pool = [u for u in pile if w.effective(u, 'category', owner) in EQUIP]
    moves = [(p, u) for p in w.players if p != owner and w.players[p].alive
             for u in w.cards_in(p, '装备区的牌')]
    options = ([{'mode': 'random'}] if random_pool else []) + \
              ([{'mode': 'move'}] if moves else [])
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'random':
        uid = w.rng.choice(random_pool)
        w.move_cards([uid], 'HAND', owner, reason='ganlu',
                     actor=owner, source_skill=sid)
        w.equip(owner, uid)
    elif mode == 'move':
        targets = sorted({p for p, _ in moves})
        target = choose(w, ctx, sid, 'select_player', candidates=targets)
        if target not in targets:
            raise RuleError('甘露 move requires an equipment owner')
        pool = [u for p, u in moves if p == target]
        uid = choose(w, ctx, sid, 'select_skill_card', target=target, candidates=pool)
        if uid not in pool:
            raise RuleError('甘露 requires one equipment card on the field')
        w.move_cards([uid], 'PROCESSING', None, reason='ganlu',
                     actor=owner, source_skill=sid)
        w.equip(owner, uid)
    else:
        raise RuleError('甘露 requires a mode')


def buyi(rt, w, ctx, sid, node):
    """补益：展示濒死角色一张手牌，非基本牌则弃置之并回复1点体力。"""
    owner = ctx['owner']
    target = ctx['event'].target
    if target not in w.players:
        return
    hand = list(w.cards_in(target, '手牌'))
    if not hand:
        return
    if w.players[target].team == w.players[owner].team:
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=owner,
                     target=target, candidates=hand)
    else:
        # 对手手牌不可见：由系统随机展示一张，不能由自己挑选。
        uid = w.rng.choice(hand)
    if uid not in hand:
        raise RuleError('补益 requires one hand card of the dying character')
    reveal = w._new('CARD_REVEAL', source=target,
                    payload={'cards': [uid], 'visible_to': list(w.players)},
                    skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    if w.effective(uid, 'category', target) == '基本牌':
        return
    w.move_cards([uid], 'DISCARD_PILE', None, reason='discard',
                 actor=target, source_skill=sid)
    w.recover(target, 1, source=owner)


# 徐庶 无言/举荐

def wuyan(rt, w, ctx, sid, node):
    """无言：受到锦囊牌造成的伤害时防止之。"""
    event = ctx['event']
    if event.target != ctx['owner']:
        return
    if (event.payload.get('card_view') or {}).get('category') != '锦囊牌':
        return
    event.payload['amount'] = 0


def jujian_ready(w, owner):
    return any(w.effective(u, 'category', owner) != '基本牌'
               for u in w.cards_in(owner, '手牌'))


def jujian(rt, w, ctx, sid, node):
    """举荐：弃一张非基本牌，令一名角色选择摸两张或回复1点。"""
    owner = ctx['owner']
    pool = [u for u in w.cards_in(owner, '手牌')
            if w.effective(u, 'category', owner) != '基本牌']
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('举荐 requires a non-basic hand card')
    targets = _living(w)
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('举荐 requires a living target')
    options = [{'mode': 'draw'}]
    if w.players[target].hp < w.players[target].max_hp:
        options.append({'mode': 'recover'})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                    options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in ('draw', 'recover'):
        raise RuleError('举荐 requires draw or recover')
    w.move_cards([uid], 'DISCARD_PILE', None, reason='discard',
                 actor=owner, source_skill=sid)
    if mode == 'draw':
        w.draw(target, 2, reason='jujian')
    else:
        w.recover(target, 1, source=owner)


# 徐盛 破军

def pojun_ready(w, ctx, args):
    owner = args[0]
    event = ctx['event']
    target = event.target
    if target == owner or target not in w.players or not w.players[target].alive:
        return False
    if w.players[target].hp <= 0:
        return False
    return bool(_zone_pool(w, target))


def pojun(rt, w, ctx, sid, node):
    """破军：将目标至多X张牌扣置于其武将牌旁，当前回合结束后其获得之。"""
    owner = ctx['owner']
    target = ctx['event'].target
    if target == owner or target not in w.players:
        return
    pool = _zone_pool(w, target)
    limit = w.players[target].hp
    if not pool or limit <= 0:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=pool,
                    min=0, max=min(limit, len(pool)))
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or len(set(picked)) != len(picked) \
            or not set(picked) <= set(pool) or len(picked) > limit:
        raise RuleError('破军 requires up to HP cards of the target')
    if not picked:
        return
    w.move_cards(picked, 'SPECIAL_ZONE', target, reason='pojun',
                 actor=owner, source_skill=sid)
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    state.setdefault('held', []).append({'target': target, 'cards': picked})


def pojun_return(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid) or {}
    for item in state.get('held') or []:
        target = item.get('target')
        cards = [u for u in item.get('cards') or []
                 if w.locate(u)[:2] == ('SPECIAL_ZONE', target)]
        if cards:
            w.move_cards(cards, 'HAND', target, reason='pojun_return',
                         actor=owner, source_skill=sid)
    state['held'] = []


# 曹植 落英

def _luoying_cards(w, owner, event):
    if event.event_type != 'CARD_MOVE' or event.stage != 'AFTER_CARD_MOVE':
        return []
    if event.payload.get('reason') not in ('discard', '弃置',
                                           'judgment_cleanup', 'judgment'):
        return []
    destination = tuple(event.payload.get('to') or ())
    if not destination or destination[0] != 'DISCARD_PILE':
        return []
    return [uid for uid, old in (event.payload.get('from') or {}).items()
            if old[1] != owner and uid in w.cards
            and w.effective(uid, 'suit', owner) == 'club']


def luoying_ready(w, ctx, args):
    return bool(_luoying_cards(w, args[0], ctx['event']))


def luoying(rt, w, ctx, sid, node):
    """落英：其他角色的梅花牌因弃置或判定进入弃牌堆时获得之。"""
    owner = ctx['owner']
    cards = _luoying_cards(w, owner, ctx['event'])
    if not cards:
        return
    w.move_cards(cards, 'HAND', owner, reason='luoying',
                 actor=owner, source_skill=sid)
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    state['gained'] = list(state.get('gained') or []) + cards


def luoying_exempt(w, ctx, args):
    owner, sid = args[0], args[1]
    state = w.players[owner].character.skill_state.get(sid) or {}
    return [u for u in state.get('gained') or []
            if w.locate(u) == ('HAND', owner, None)]


# 陈宫 明策/智迟

def mingce_ready(w, owner):
    pool = [u for u in w.cards_in(owner, '手牌')
            if w.effective(u, 'category', owner) == '装备牌'
            or w.effective(u, 'name', owner) in SLASH]
    return bool(pool and any(p != owner and w.players[p].alive for p in w.players))


def mingce(rt, w, ctx, sid, node):
    """明策：交给一名其他角色一张装备或【杀】，其视为对指定角色使用【杀】或摸一张。"""
    owner = ctx['owner']
    pool = [u for u in w.cards_in(owner, '手牌')
            if w.effective(u, 'category', owner) == '装备牌'
            or w.effective(u, 'name', owner) in SLASH]
    others = [p for p in _living(w) if p != owner]
    if not pool or not others:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('明策 requires an equipment or slash card')
    recipient = choose(w, ctx, sid, 'select_player', candidates=others)
    if recipient not in others:
        raise RuleError('明策 requires another living character')
    victims = [p for p in _living(w) if p != recipient and p != owner]
    victim = None
    if victims:
        victim = choose(w, ctx, sid, 'select_player', candidates=victims)
        if victim not in victims:
            raise RuleError('明策 requires a designated character')
    options = []
    if victim is not None and w.slash_reach_ok(recipient, victim):
        options.append({'mode': 'slash'})
    options.append({'mode': 'draw'})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=recipient,
                    options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in ('slash', 'draw'):
        raise RuleError('明策 requires slash or draw')
    w.move_cards([uid], 'HAND', recipient, reason='mingce',
                 actor=owner, source_skill=sid)
    if mode == 'slash':
        virtual = w.virtual_card('杀', [])
        virtual.update(source_skill=sid, category='基本牌',
                       rank_verification='pending')
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {'owner': recipient, 'skill_id': sid,
                                          'name': '杀',
                                          'authorized_stage': 'SKILL_REQUEST'}
        try:
            w.use_card(recipient, virtual, [victim])
        finally:
            w._active_skill_use_permission = previous
    else:
        w.draw(recipient, 1, reason='mingce')


def zhichi_mark(rt, w, ctx, sid, node):
    w.players[ctx['owner']].character.skill_state.setdefault(sid, {})[
        'turn'] = w.turn_state['number']


def zhichi_active(w, ctx, args):
    owner, sid = args[0], args[1]
    state = w.players[owner].character.skill_state.get(sid) or {}
    return state.get('turn') == w.turn_state['number']


def zhichi_outside(w, ctx, args):
    return w.turn_state.get('actor') != args[0]


def zhichi_card(w, ctx, args):
    view = (ctx['event'].payload.get('card_view') or {})
    if view.get('name') in SLASH:
        return True
    return view.get('category') == '锦囊牌' and view.get(
        'name') not in ('乐不思蜀', '兵粮寸断', '闪电')


def zhichi_clear(rt, w, ctx, sid, node):
    w.players[ctx['owner']].character.skill_state.pop(sid, None)


# 马谡 散谣（制蛮复用万象·乾的 ZHIMAN / TARGET_HAS_CARDS）

def _sanyao_key(w, owner, mode):
    return (owner, '#sanyao', mode, w.phase_state['number'])


def sanyao_used(w, owner, mode):
    return bool(w.turn_marks.get(_sanyao_key(w, owner, mode)))


def sanyao_ready(w, owner):
    if not any(not sanyao_used(w, owner, mode) for mode in (1, 2)):
        return False
    return bool(w.cards_in(owner, '手牌和装备区的牌'))


def sanyao(rt, w, ctx, sid, node):
    """散谣：体力值最大/手牌数最多的角色各限一次，弃一张牌对其造成1点伤害。"""
    owner = ctx['owner']
    options = [{'mode': mode} for mode in (1, 2) if not sanyao_used(w, owner, mode)]
    pool = list(w.cards_in(owner, '手牌和装备区的牌'))
    if not options or not pool:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in (1, 2) or sanyao_used(w, owner, mode):
        raise RuleError('散谣 requires an unused mode')
    living = _living(w)
    if mode == 1:
        best = max(w.players[p].hp for p in living)
        candidates = [p for p in living if w.players[p].hp == best]
    else:
        best = max(len(w.cards_in(p, '手牌')) for p in living)
        candidates = [p for p in living if len(w.cards_in(p, '手牌')) == best]
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('散谣 target does not satisfy the chosen mode')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('散谣 requires discarding one card')
    w.turn_marks[_sanyao_key(w, owner, mode)] = 1
    w.move_cards([uid], 'DISCARD_PILE', None, reason='discard',
                 actor=owner, source_skill=sid)
    w.damage(owner, target, 1, skill=sid)


# 高顺 陷阵/禁酒

def xianzhen_win(rt, w, ctx, sid, node):
    w.players[ctx['owner']].character.skill_state.setdefault(sid, {})[
        'turn'] = w.turn_state['number']


def xianzhen_armor(w, ctx, args):
    owner, sid = args[0], args[1]
    state = w.players[owner].character.skill_state.get(sid) or {}
    return state.get('turn') == w.turn_state['number']


def xianzhen_lose(rt, w, ctx, sid, node):
    w.add_modifier(property='card_name_prohibited',
                   value={'names': list(SLASH), 'operations': ['USE', 'PLAY']},
                   player=ctx['owner'], expires='TURN_END', source_skill=sid)


def xianzhen(rt, w, ctx, sid, node):
    """陷阵：拼点，赢则无视其防具且对其用牌无距离次数限制，没赢则本回合不能使用【杀】。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('陷阵 requires a living other target')
    mine = list(w.cards_in(owner, '手牌'))
    theirs = list(w.cards_in(target, '手牌'))
    if not mine or not theirs:
        return
    own_card = choose(w, ctx, sid, 'select_skill_card', candidates=mine)
    if own_card not in mine:
        raise RuleError('陷阵 requires one own hand card')
    other_card = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                        target=target, candidates=theirs)
    if other_card not in theirs:
        raise RuleError('陷阵 requires one target hand card')
    result = w.pindian(owner, target, own_card, other_card)
    if result == 'WIN':
        w.add_modifier(property='slash_distance_unlimited_against',
                       value=[target], player=owner, expires='TURN_END',
                       source_skill=sid)
        w.add_modifier(property='slash_limit_unlimited_against',
                       value=[target], player=owner, expires='TURN_END',
                       source_skill=sid)
        w.add_modifier(property='trick_distance_unlimited_against',
                       value=[target], player=owner, expires='TURN_END',
                       source_skill=sid)
        w.add_modifier(property='ignore_armor_against',
                       value=[target], player=owner, expires='TURN_END',
                       source_skill=sid)
        xianzhen_win(rt, w, ctx, sid, node)
    else:
        xianzhen_lose(rt, w, ctx, sid, node)


def jinjiu_gain(rt, w, ctx, sid, node):
    """禁酒：其他角色使用【酒】结算后，你获得之。"""
    owner = ctx['owner']
    event = ctx['event']
    if event.source == owner:
        return
    if (event.payload.get('card_view') or {}).get('name') != '酒':
        return
    cards = [event.card] if event.card in w.cards else \
        [u for u in (event.payload.get('subcards') or []) if u in w.cards]
    for uid in cards:
        if w.locate(uid)[0] in ('DISCARD_PILE', 'PROCESSING', 'HAND') \
                and w.locate(uid)[1] != owner:
            w.move_cards([uid], 'HAND', owner, reason='jinjiu',
                         actor=owner, source_skill=sid)


EFFECTS = {'JIANGCHI_MODE': jiangchi_mode, 'LONGYIN_CONTINUE': longyin_continue,
           'YAOMING_CHOICE': yaoming_choice, 'WANGLIE_COUNT': wanglie_count,
           'WANGLIE_SEAL': wanglie_seal,
           'XUANFENG': xuanfeng, 'GANLU': ganlu, 'BUYI': buyi,
           'WUYAN': wuyan, 'JUJIAN': jujian,
           'POJUN': pojun, 'POJUN_RETURN': pojun_return,
           'LUOYING': luoying,
           'MINGCE': mingce, 'ZHICHI_MARK': zhichi_mark,
           'ZHICHI_CLEAR': zhichi_clear,
           'SANYAO': sanyao,
           'XIANZHEN': xianzhen, 'JINJIU_GAIN': jinjiu_gain}
EXPRESSIONS = {'JIANGCHI_MODE_TWO': _mode_two, 'DAMAGE_INVOLVES_OWNER': _damage_involves_owner,
               'FIRST_CARD_OF_PLAY': _first_card_of_play,
               'YI_ALWAYS': _always,
               'XUANFENG_DISCARD_READY': lambda w, ctx, args: xuanfeng_discard_ready(
                   w, args[0]),
               'XUANFENG_LOST_EQUIP': xuanfeng_lost_equip,
               'GANLU_READY': lambda w, ctx, args: ganlu_ready(w, args[0]),
               'TARGET_HAS_HAND': lambda w, ctx, args: bool(
                   ctx['event'].target and ctx['event'].target in w.players
                   and w.cards_in(ctx['event'].target, '手牌')),
               'JUJIAN_READY': lambda w, ctx, args: jujian_ready(w, args[0]),
               'POJUN_READY': pojun_ready,
               'LUOYING_READY': luoying_ready,
               'LUOYING_EXEMPT': luoying_exempt,
               'MINGCE_READY': lambda w, ctx, args: mingce_ready(w, args[0]),
               'ZHICHI_ACTIVE': zhichi_active,
               'ZHICHI_OUTSIDE': zhichi_outside,
               'ZHICHI_CARD': zhichi_card,
               'SANYAO_READY': lambda w, ctx, args: sanyao_ready(w, args[0]),
               'XIANZHEN_ARMOR': xianzhen_armor}
