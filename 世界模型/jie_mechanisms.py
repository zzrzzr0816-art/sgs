"""界限突破系列机制函数：只描述规则原语，不改共享内核。"""
import itertools

from .advanced_mechanisms import choose
from .core import Zone, RuleError, UnsupportedRule


def tuxi_draw_replace(rt, w, ctx, sid, node):
    """摸牌阶段：少摸任意张牌，改为获得等量其他角色各一张手牌。"""
    owner = ctx['owner']
    player = w.players[owner]
    base = 1 if (player.initial_position == 1 and player.normal_turns == 1
                 and not w.turn_state['extra']) else 2
    others = [pid for pid in w.players
              if pid != owner and w.players[pid].alive and w.cards_in(pid, '手牌')]
    k_max = min(base, len(others))
    options = [{'targets': list(combo)}
               for k in range(1, k_max + 1)
               for combo in itertools.combinations(others, k)]
    if not options:
        return
    answer = choose(w, ctx, sid, 'tuxi_plan', options=options)
    targets = list(answer.get('targets') or [])
    if not targets or len(targets) > k_max:
        raise RuleError('突袭 requires 1..n other players with hand cards')
    # 少摸的牌由本次效果替代，摸牌阶段不再自动摸牌。
    ctx['event'].payload['phase_draw_replaced'] = True
    for pid in targets:
        uid = w.rng.choice(sorted(w.cards_in(pid, '手牌')))
        w.move_cards([uid], Zone.HAND, owner,
                     reason='tuxi_gain', actor=owner, source_skill=sid)
    if base - len(targets) > 0:
        w.draw(owner, base - len(targets), reason='tuxi_draw')


def jieyue_resolve(rt, w, ctx, sid, node):
    """节钺：目标二选一——保留一张手牌和一张装备区的牌并弃置其余，或令你摸三张。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        return
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target, target=target,
                    options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 2:
        w.draw(owner, 3, reason='jieyue')
        return
    if mode != 1:
        raise RuleError('节钺 requires mode 1 or mode 2')
    hand = list(w.cards_in(target, '手牌'))
    equip = list(w.cards_in(target, '装备区的牌'))
    keep = []
    if len(hand) > 1:
        keep.append(choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                           candidates=hand))
    elif hand:
        keep.append(hand[0])
    if len(equip) > 1:
        keep.append(choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                           candidates=equip))
    elif equip:
        keep.append(equip[0])
    discarded = [uid for uid in hand + equip if uid not in keep]
    if discarded:
        w.move_cards(discarded, Zone.DISCARD_PILE, None, reason='jieyue_discard',
                     actor=target, source_skill=sid)


def fanjian_reveal_give(rt, w, ctx, sid, node):
    """界反间：展示一张手牌交给目标；目标展示所有手牌并弃置同花色牌，或失去1点体力。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    uid = (ctx['args'].get('cards') or [None])[0]
    if target not in w.players or not w.players[target].alive or uid not in w.cards_in(owner, '手牌'):
        raise RuleError('界反间 requires one own hand card and a living target')
    suit = w.effective(uid, 'suit', owner)
    reveal = w._new('CARD_REVEAL', source=owner, target=target,
                    payload={'cards': [uid], 'visible_to': list(w.players)}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    w.move_cards([uid], Zone.HAND, target, reason='skill_gain', actor=target)
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target, target=target,
                    options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 2:
        w.lose_hp(target, 1, source=owner)
        return
    if mode != 1:
        raise RuleError('界反间 requires mode 1 or mode 2')
    hand = list(w.cards_in(target, '手牌'))
    show = w._new('CARD_REVEAL', source=target,
                  payload={'cards': list(hand), 'visible_to': list(w.players), 'full_hand': True},
                  skill=sid)
    w._stage(show, 'CARD_REVEALED')
    w._end(show)
    same = [uid for uid in hand if w.effective(uid, 'suit', target) == suit]
    if same:
        w.move_cards(same, Zone.DISCARD_PILE, None, reason='discard', actor=target,
                     source_skill=sid)


def yijue_reveal(rt, w, ctx, sid, node):
    """义绝：目标展示一张手牌；黑色则其本回合非锁定技失效且不能使用/打出手牌，
    并对红桃【杀】伤害+1；红色则你获得此牌，然后可令其回复1点体力。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        return
    hand = list(w.cards_in(target, '手牌'))
    if not hand:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target, candidates=hand)
    if uid not in hand:
        raise RuleError('义绝 requires a revealed hand card')
    reveal = w._new('CARD_REVEAL', source=target, target=owner,
                    payload={'cards': [uid], 'visible_to': list(w.players)}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    if w.effective(uid, 'color', target) == 'black':
        w.add_modifier(property='nonlocked_skills_disabled', value=True, player=target,
                       expires='TURN_END', source_skill=sid)
        w.add_modifier(property='hand_card_use_prohibited', value=True, player=target,
                       expires='TURN_END', source_skill=sid)
        w.turn_marks[(target, sid, 'yijue')] = 1
        return
    w.move_cards([uid], Zone.HAND, owner, reason='skill_gain', actor=owner, source_skill=sid)
    answer = choose(w, ctx, sid, 'choose_mode', target=target,
                    options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 1:
        w.recover(target, 1, source=owner)
    elif mode != 2:
        raise RuleError('义绝 recover branch requires mode 1 or mode 2')


def paoxiao_mark(rt, w, ctx, sid, node):
    """咆哮：记录出牌阶段已使用【杀】，此后本阶段使用【杀】无距离限制。"""
    owner = ctx['owner']
    if w.phase_state.get('phase') != 'PLAY':
        return
    w.turn_marks[(owner, sid, 'used')] = 1


def liyong_arm(rt, w, ctx, sid, node):
    """厉勇：出牌阶段【杀】被【闪】抵消后，武装本阶段下一张【杀】。"""
    owner = ctx['owner']
    if w.phase_state.get('phase') != 'PLAY':
        return
    w.turn_marks[(owner, sid, 'armed')] = 1


def liyong_strike(rt, w, ctx, sid, node):
    """厉勇：被武装的【杀】目标非锁定技失效、不可响应且伤害+1。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if not w.turn_marks.get((owner, sid, 'armed')):
        return
    w.turn_marks[(owner, sid, 'armed')] = 0
    armed = w.turn_marks.setdefault((owner, sid, 'targets'), [])
    if not isinstance(armed, list):
        armed = []
        w.turn_marks[(owner, sid, 'targets')] = armed
    armed.append(target)
    event.payload['no_response'] = True
    w.add_modifier(property='nonlocked_skills_disabled', value=True, player=target,
                   expires='TURN_END', source_skill=sid)
    use_id = event.payload.get('use_id')
    use = next((e for e in w.events if e.event_id == use_id), None)
    if use is not None:
        use.payload['liegong_bonus'] = use.payload.get('liegong_bonus', 0) + 1


def liyong_penalty(rt, w, ctx, sid, node):
    """厉勇：被武装的【杀】造成伤害后目标未死亡，你失去1点体力。"""
    owner = ctx['owner']
    target = ctx['event'].target
    armed = w.turn_marks.get((owner, sid, 'targets'))
    if not isinstance(armed, list) or target not in armed:
        return
    if target not in w.players or not w.players[target].alive:
        return
    armed.remove(target)
    w.lose_hp(owner, 1, source=owner)


def jie_tieqi(rt, w, ctx, sid, node):
    """界铁骑：目标非锁定技失效；判定后其弃置同花色牌，否则不能使用【闪】。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if target not in w.players or not w.players[target].alive:
        return
    w.add_modifier(property='nonlocked_skills_disabled', value=True, player=target,
                   expires='TURN_END', source_skill=sid)
    result = w.judge(owner, purpose={'kind': 'tieqi', 'source_skill': sid})
    suit = result.get('suit') if isinstance(result, dict) else None
    if suit not in ('spade', 'heart', 'club', 'diamond'):
        return
    pool = [uid for uid in w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
            if w.effective(uid, 'suit', target) == suit]
    if not pool:
        event.payload['no_dodge'] = True
        return
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target, target=target,
                    options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 2:
        event.payload['no_dodge'] = True
        return
    if mode != 1:
        raise RuleError('界铁骑 requires mode 1 or mode 2')
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target, candidates=pool)
    if uid not in pool:
        raise RuleError('界铁骑 requires a same-suit card')
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard', actor=target,
                 source_skill=sid)


def jie_yiji(rt, w, ctx, sid, node):
    """界遗计：受到1点伤害后摸两张牌，然后可将至多两张手牌交给一至两名其他角色。"""
    owner = ctx['owner']
    w.draw(owner, 2, reason='yiji')
    hand = list(w.cards_in(owner, '手牌'))
    others = [p for p in w.seat_order if p != owner and w.players[p].alive]
    if not hand or not others:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=0, max=min(2, len(hand)))
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list):
        raise RuleError('界遗计 requires a (possibly empty) card selection')
    for uid in cards:
        if uid not in hand:
            raise RuleError('界遗计 requires own hand cards')
        pid = choose(w, ctx, sid, 'select_player', candidates=others)
        if pid not in others:
            raise RuleError('界遗计 requires another living recipient')
        w.move_cards([uid], Zone.HAND, pid, reason='skill_allocate', actor=owner,
                     source_skill=sid)


def zhaxiang_lose_hp(rt, w, ctx, sid, node):
    """诈降：失去1点体力后摸三张；若在出牌阶段，本回合红【杀】无距离、不可闪、可多用一张。"""
    owner = ctx['owner']
    w.draw(owner, 3, reason='zhaxiang')
    if w.phase_state.get('phase') != 'PLAY' or w.turn_state.get('actor') != owner:
        return
    w.turn_marks[(owner, sid, 'active')] = 1
    w.grant_rule_charge(owner, 'slash_limit_unlimited', 1)


EQUIPMENT_CATEGORIES = ('武器', '防具', '坐骑（-1）', '坐骑（+1）')


def liyu_gain(rt, w, ctx, sid, node):
    """利驭：获得伤害目标区域一张牌；非装备令其摸一张，装备则视为你对其指定角色用【决斗】。"""
    from .standard_runtime import SkillChoiceRequired
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if target not in w.players or not w.players[target].alive:
        return
    candidates = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
    if not candidates:
        return
    choices = w._skill_choices.get(owner + ':' + sid, [])
    if not choices:
        raise SkillChoiceRequired(owner, sid, event,
            {'type': 'select_cards', 'candidates': candidates, 'min': 1, 'max': 1,
             'skill_owner': owner, 'owner': target}, world=w)
    answer = choices.pop(0)
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or len(cards) != 1 or cards[0] not in candidates:
        raise RuleError('利驭 requires one card from the damaged player area')
    uid = cards[0]
    equipment = w.cards[uid].category in EQUIPMENT_CATEGORIES
    w.move_cards([uid], Zone.HAND, owner, reason='skill_gain', actor=owner, source_skill=sid)
    if not equipment:
        w.draw(target, 1, reason='liyu')
        return
    others = [p for p in w.seat_order if p not in (owner, target) and w.players[p].alive]
    if not others:
        return
    pick = choose(w, ctx, sid, 'select_player', choice_owner=target, candidates=others)
    if pick not in others:
        raise RuleError('利驭 requires the damaged player to name another living player')
    virtual = w.virtual_card('决斗', [])
    virtual.update(source_skill=sid, rank_verification='pending', category='锦囊牌')
    w.use_card(owner, virtual, [pick])


def jie_jieyin(rt, w, ctx, sid, node):
    """界结姻：弃一张手牌或把装备牌置入目标装备区；体力较高者摸一张，较低者回复1点。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    cards = ctx['args'].get('cards') or []
    if target not in w.players or not w.players[target].alive or len(cards) != 1:
        raise RuleError('界结姻 requires one card and a living target')
    uid = cards[0]
    if w.cards[uid].category in ('武器', '防具', '坐骑（-1）', '坐骑（+1）'):
        w.move_cards([uid], Zone.PROCESSING, None, reason='jieyin_place', actor=owner,
                     source_skill=sid)
        w.equip(target, uid)
    else:
        w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard', actor=owner,
                     source_skill=sid)
    mine = w.players[owner].hp
    theirs = w.players[target].hp
    for player, draws, recovers in ((owner, mine >= theirs, mine <= theirs),
                                    (target, theirs >= mine, theirs <= mine)):
        if draws:
            w.draw(player, 1, reason='jieyin')
        if recovers:
            w.recover(player, 1, source=owner)


def use_damage_bonus(rt, w, ctx, sid, node):
    """目标确认阶段给本次用牌叠加伤害（写入发起用牌事件的通用加伤通道）。"""
    use_id = ctx['event'].payload.get('use_id')
    use = next((e for e in w.events if e.event_id == use_id), None)
    if use is None:
        return
    use.payload['liegong_bonus'] = use.payload.get('liegong_bonus', 0) + node.get('value', 1)


def jie_lijian(rt, w, ctx, sid, node):
    """离间：弃一张牌后依次指定两名其他男性角色，后者视为对前者使用【决斗】。"""
    owner = ctx['owner']
    targets = ctx['args'].get('target')
    if not isinstance(targets, list) or len(targets) != 2:
        raise RuleError('离间 requires two ordered other male targets')
    first, second = targets
    if first not in w.players or second not in w.players:
        raise RuleError('离间 requires known targets')
    if not w.players[second].alive:
        raise RuleError('离间 requires the second target alive to use the duel')
    if not w.players[first].alive:
        return
    virtual = w.virtual_card('决斗', [])
    virtual.update(source_skill=sid, rank_verification='pending', category='锦囊牌')
    # 用牌者是“后者”，不是技能拥有者；授予一次 SKILL_REQUEST 用牌权限，
    # 其余合法性（目标、距离、响应）仍由共享内核照常校验。
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': second, 'skill_id': sid, 'name': '决斗',
                                      'authorized_stage': 'SKILL_REQUEST'}
    try:
        w.use_card(second, virtual, [first])
    finally:
        w._active_skill_use_permission = previous


def jie_qicai(rt, w, ctx, sid, node):
    """界奇才：你回合内使用的第一张锦囊牌不能被响应。"""
    owner = ctx['owner']
    if w.turn_state.get('actor') != owner:
        return
    key = (owner, sid, 'first_trick')
    if w.turn_marks.get(key):
        return
    w.turn_marks[key] = 1
    ctx['event'].payload['no_response'] = True


def guanxing(rt, w, ctx, sid, node):
    """观星：观看牌堆顶 5 张（存活不足4人时 3 张），任意顺序放回牌堆顶或牌堆底。"""
    owner = ctx['owner']
    alive = sum(1 for p in w.players.values() if p.alive)
    count = int(node.get('count') or (5 if alive >= 4 else 3))
    pile = w.zones[('DRAW_PILE', None, None)]
    cards = list(pile[:count])
    if not cards:
        return
    view = w._new('PRIVATE_VIEW', source=owner,
                  payload={'cards': list(cards), 'visible_to': [owner]}, skill=sid)
    w._stage(view, 'PRIVATE_VIEW')
    w._end(view)
    answer = choose(w, ctx, sid, 'guanxing_plan', cards=list(cards))
    if not isinstance(answer, dict):
        raise RuleError('观星 requires a top/bottom arrangement')
    top = list(answer.get('top') or [])
    bottom = list(answer.get('bottom') or [])
    if len(top) + len(bottom) != len(cards) or set(top + bottom) != set(cards):
        raise RuleError('观星 must partition exactly the viewed cards')
    pile[:] = top + [u for u in pile if u not in cards] + bottom
    w.turn_marks[(owner, sid, 'all_bottom')] = int(not top)
    ctx['event'].payload['guanxing_viewed'] = list(cards)


def qianxun_set_aside(rt, w, ctx, sid, node):
    """界谦逊：将任意张手牌扣置于武将牌上，此回合结束后收回。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand, min=0, max=len(hand))
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list):
        raise RuleError('界谦逊 requires a (possibly empty) card selection')
    if len(set(cards)) != len(cards) or not set(cards) <= set(hand):
        raise RuleError('界谦逊 requires own hand cards')
    if cards:
        w.move_cards(cards, Zone.SPECIAL_ZONE, owner, reason='qianxun_set_aside',
                     actor=owner, source_skill=sid)


def qianxun_return(rt, w, ctx, sid, node):
    """界谦逊：回合结束时收回扣置在武将牌上的牌。"""
    owner = ctx['owner']
    cards = w.cards_in_zones(owner, ['SPECIAL_ZONE'])
    if cards:
        w.move_cards(cards, Zone.HAND, owner, reason='qianxun_return',
                     actor=owner, source_skill=sid)


def lianying_distribute(rt, w, ctx, sid, node):
    """界连营：失去最后的手牌后，令至多X名角色各摸一张（X=此次失去的手牌数）。"""
    owner = ctx['owner']
    event = ctx['event']
    to = tuple(event.payload.get('to') or ())
    lost = sum(1 for uid, old in (event.payload.get('from') or {}).items()
               if old[0] == 'HAND' and old[1] == owner and to != tuple(old))
    if lost < 1:
        return
    candidates = [p for p in w.seat_order if w.players[p].alive]
    answer = choose(w, ctx, sid, 'lianying_targets', candidates=candidates,
                    maximum=min(lost, len(candidates)))
    targets = answer.get('targets') if isinstance(answer, dict) else None
    if not isinstance(targets, list) or len(set(targets)) != len(targets):
        raise RuleError('连营 requires a distinct target list')
    if not set(targets) <= set(candidates) or len(targets) > lost:
        raise RuleError('连营 targets must be living players, at most X')
    for pid in targets:
        w.draw(pid, 1, reason='lianying')


def choice_values(error, ref):
    r = error.request
    kind = r['type']
    if kind == 'guanxing_plan':
        return [{'top': list(p[:n]), 'bottom': list(p[n:])}
                for p in itertools.permutations(r['cards']) for n in range(len(p) + 1)]
    if kind == 'lianying_targets':
        return [{'targets': list(cs)} for n in range(r['maximum'] + 1)
                for cs in itertools.combinations(r['candidates'], n)]
    return None


def owner_max_hp(w, ctx, args):
    return w.players[ctx['owner']].max_hp


def jie_tianxiang(rt, w, ctx, sid, node):
    """界天香：弃置一张红桃手牌防止此伤害，另选一名其他角色并二选一。"""
    owner = ctx['owner']
    event = ctx['event']
    cards = list(ctx['args'].get('cards') or [])
    target = ctx['args'].get('target')
    if len(cards) != 1:
        raise RuleError('界天香 requires exactly one heart hand card')
    uid = cards[0]
    if w.locate(uid)[:2] != ('HAND', owner):
        raise RuleError('界天香 requires an own hand card')
    if w.effective(uid, 'suit', owner) != 'heart':
        raise RuleError('界天香 requires a heart card')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('界天香 requires another living character')
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode not in (1, 2):
        raise RuleError('界天香 requires option 1 or 2')
    event.cancelled = True
    event.payload['prevented_by'] = sid
    if mode == 1:
        w.move_cards([uid], Zone.DISCARD_PILE, reason='discard', actor=owner,
                     source_skill=sid)
        source = event.source
        if source in w.players and w.players[source].alive and source != target:
            w.damage(source, target, amount=1, skill=sid)
        if w.players[target].alive:
            lost = max(0, w.players[target].max_hp - w.players[target].hp)
            if lost:
                w.draw(target, min(5, lost), reason='tianxiang')
    else:
        w.lose_hp(target, 1)
        w.move_cards([uid], Zone.HAND, target, reason='skill_gain', actor=owner,
                     source_skill=sid)


def jie_hongyan(rt, w, ctx, sid, node):
    """界红颜：判定牌为红桃时，将判定结果改为自己指定的一种花色。"""
    event = ctx['event']
    suit = choose(w, ctx, sid, 'choose_suit',
                  options=['spade', 'heart', 'club', 'diamond'])
    if suit not in ('spade', 'heart', 'club', 'diamond'):
        raise RuleError('界红颜 requires a suit')
    result = dict(event.payload.get('result') or {})
    result['suit'] = suit
    result['color'] = 'red' if suit in ('heart', 'diamond') else 'black'
    event.payload['result'] = result
    final = event.payload.setdefault('final_attributes', {})
    final['suit'] = suit
    final['color'] = result['color']


def jie_ganglie(rt, w, ctx, sid, node):
    """界刚烈：受到伤害后判定，红色对其造成1点伤害，黑色弃置其一张牌。"""
    owner = ctx['owner']
    source = ctx['event'].source
    if source not in w.players or not w.players[source].alive:
        return
    result = w.judge(owner, purpose={'kind': 'ganglie', 'source_skill': sid})
    color = result.get('color') if isinstance(result, dict) else None
    if color == 'red':
        w.damage(owner, source, amount=1, skill=sid)
        return
    if color != 'black':
        return
    pool = w.cards_in_zones(source, ['HAND', 'EQUIPMENT', 'JUDGE'])
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('界刚烈 requires one card of the damage source')
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard', actor=owner,
                 source_skill=sid)


def qingjian_set_aside(rt, w, ctx, sid, node):
    """界清俭：将任意张手牌扣置于武将牌上，待下个回合结束时交出。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand, min=1, max=len(hand))
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or not cards:
        raise RuleError('界清俭 requires at least one own hand card')
    if len(set(cards)) != len(cards) or not set(cards) <= set(hand):
        raise RuleError('界清俭 requires own hand cards')
    w.move_cards(cards, Zone.SPECIAL_ZONE, owner, reason='qingjian_set_aside',
                 actor=owner, source_skill=sid)
    # 以首批扣置所在回合为基准，下个回合结束时统一交出。
    w.players[owner].character.skill_state.setdefault(sid, {}) \
        .setdefault('pending_turn', w.turn_state['number'])


def qingjian_give(rt, w, ctx, sid, node):
    """界清俭：下个回合结束时把扣置的牌交给其他角色；交出多于一张则摸一张。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    state.pop('pending_turn', None)
    cards = w.cards_in_zones(owner, ['SPECIAL_ZONE'])
    if not cards:
        return
    others = [p for p in w.seat_order if p != owner and w.players[p].alive]
    if not others:
        w.move_cards(cards, Zone.HAND, owner, reason='qingjian_return', actor=owner,
                     source_skill=sid)
        return
    given = 0
    for uid in cards:
        pid = choose(w, ctx, sid, 'select_player', candidates=others)
        if pid not in others:
            raise RuleError('界清俭 requires another living recipient')
        w.move_cards([uid], Zone.HAND, pid, reason='qingjian_give', actor=owner,
                     source_skill=sid)
        given += 1
    if given > 1:
        w.draw(owner, 1, reason='qingjian')


def gained_card_count(w, ctx, args):
    """本次移动事件中进入该角色区域的牌数。"""
    owner = args[0]
    event = ctx['event']
    to = tuple(event.payload.get('to') or ())
    if len(to) < 2 or to[1] != owner:
        return 0
    return sum(1 for uid, old in (event.payload.get('from') or {}).items()
               if tuple(old) != to)


def qingjian_due(w, ctx, args):
    """扣置发生在此前回合，且当前正处回合结束。"""
    state = w.players[ctx['owner']].character.skill_state.get(ctx['skill_id'], {})
    turn = state.get('pending_turn')
    return turn is not None and turn != w.turn_state['number']


def length(w, ctx, args):
    """通用计数：返回列表/元组/字典/字符串的元素数量。"""
    value = args[0]
    return len(value) if isinstance(value, (list, tuple, dict, str)) else 0


def rende_track(rt, w, ctx, sid, node):
    """界仁德：记录本阶段从本技能获得过牌的角色，供同阶段不可重复指定的限制使用。"""
    event = ctx['event']
    to = tuple(event.payload.get('to') or ())
    owner = ctx['owner']
    if len(to) < 2 or to[0] != 'HAND' or to[1] == owner:
        return
    w.usage_counter[(owner, sid, 'recipient', w.phase_state['number'], to[1])] = 1


def jie_luoyi(rt, w, ctx, sid, node):
    """界裸衣：亮出牌堆顶三张，获得其中的基本牌、武器牌和【决斗】，本轮杀/决斗伤害+1。"""
    owner = ctx['owner']
    pile = w.zones[('DRAW_PILE', None, None)]
    cards = list(pile[:int(node.get('count') or 3)])
    if not cards:
        return
    reveal = w._new('CARD_REVEAL', source=owner,
                    payload={'cards': list(cards), 'visible_to': list(w.players)}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    taken = []
    for uid in cards:
        view = w.card_view(uid, owner)
        if (view.get('category') == '基本牌' or view.get('category') == '武器'
                or view.get('name') == '决斗'):
            taken.append(uid)
    if taken:
        w.move_cards(taken, Zone.HAND, owner, reason='luoyi_gain', actor=owner, source_skill=sid)
    # 规则区分：亮出（置于桌面公开）后未获得的牌应置入弃牌堆，不能留在牌堆顶。
    rest = [uid for uid in cards if uid not in taken]
    if rest:
        w.move_cards(rest, Zone.DISCARD_PILE, reason='luoyi_rest',
                     actor=owner, source_skill=sid)
    ctx['event'].payload['phase_draw_replaced'] = True
    w.add_modifier(property='round_damage_bonus', value=1, player=owner,
                   expires='ROUND_END', source_skill=sid)


def round_damage_bonus(rt, w, ctx, sid, node):
    """伤害产生阶段：本轮加伤仍在生效且伤害牌名匹配时，本次伤害 +1。"""
    owner = ctx['owner']
    event = ctx['event']
    view = event.payload.get('card_view') or {}
    names = node.get('names') or ['杀', '火杀', '雷杀', '决斗']
    if view.get('name') not in names:
        return
    if any(m.property == 'round_damage_bonus' and m.player == owner and m.value
           and w.modifier_effective(m) for m in w.modifiers):
        event.payload['amount'] = event.payload.get('amount', 0) + 1


def jie_luoshen(rt, w, ctx, sid, node):
    """界洛神：判定后无论颜色都获得判定牌；黑色可重复，红色结束此流程。"""
    owner = ctx['owner']
    for _ in range(len(w.cards) + 1):
        result = w.judge(owner, retain=True, purpose={'kind': 'luoshen', 'source_skill': sid})
        if not isinstance(result, dict):
            return
        uid = result.get('card')
        if uid and w.locate(uid)[0] == 'PROCESSING':
            w.move_cards([uid], Zone.HAND, owner, reason='skill_gain', actor=owner,
                         source_skill=sid)
        if result.get('color') != 'black':
            return
        answer = choose(w, ctx, sid, 'continue_judgment', last_result=dict(result))
        if answer is not True:
            return
    raise UnsupportedRule('界洛神 repeats beyond the engine limit')


def jie_leiji(rt, w, ctx, sid, node):
    """界雷击：令一名其他角色判定，黑桃对其造成2点雷电伤害；梅花你回复1点并对其造成1点雷电伤害。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('界雷击 requires another living character')
    result = w.judge(target, purpose={'kind': 'leiji', 'source_skill': sid})
    suit = result.get('suit') if isinstance(result, dict) else None
    if suit == 'spade':
        w.damage(owner, target, amount=2, nature='THUNDER', skill=sid)
    elif suit == 'club':
        w.recover(owner, 1, source=owner)
        w.damage(owner, target, amount=1, nature='THUNDER', skill=sid)


def all_subcards_in_hand(w, ctx, args):
    """本次使用/打出的牌是否全部来自该角色的手牌区。"""
    cards, player = args[0], args[1]
    if not cards:
        return False
    return all(w.locate(uid)[:2] == ('HAND', player) for uid in cards)


def jijie(rt, w, ctx, sid, node):
    """机捷：观看牌堆底的一张牌，然后交给任意角色。"""
    owner = ctx['owner']
    pile = w.zones[('DRAW_PILE', None, None)]
    if not pile:
        return
    uid = pile[-1]
    view = w._new('CARD_REVEAL', source=owner,
                  payload={'cards': [uid], 'visible_to': [owner], 'private': True}, skill=sid)
    w._stage(view, 'CARD_REVEALED')
    w._end(view)
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    if not candidates:
        return
    recipient = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if recipient not in candidates:
        raise RuleError('机捷 requires a living recipient')
    w.move_cards([uid], Zone.HAND, recipient, reason='skill_give', actor=owner,
                 source_skill=sid)


def jiyuan_give(w, ctx, args):
    """急援：本次移动是否为自己交给其他角色牌。"""
    owner = ctx['owner']
    event = ctx['event']
    to = tuple(event.payload.get('to') or ())
    if len(to) < 2 or to[0] != 'HAND' or to[1] in (None, owner):
        return False
    if event.source != owner or not event.payload.get('cards'):
        return False
    return True


def jiyuan_recipient(w, ctx, args):
    """急援：本次移动的受赠角色。"""
    to = tuple(ctx['event'].payload.get('to') or ())
    return to[1] if len(to) > 1 else None


def pojun_set_aside(rt, w, ctx, sid, node):
    """破军：将目标至多X张牌扣置于其武将牌上（X为其体力值）。"""
    owner = ctx['owner']
    target = ctx['event'].target
    if target not in w.players or not w.players[target].alive:
        return
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    limit = min(w.players[target].hp, len(pool))
    if not pool or limit <= 0:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=pool, min=0, max=limit)
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or not set(cards) <= set(pool):
        raise RuleError('破军 requires cards from the slash target')
    if not cards:
        return
    targets = w.turn_marks.setdefault((owner, sid, 'pojun_targets'), [])
    if target not in targets:
        targets.append(target)
    w.move_cards(cards, Zone.SPECIAL_ZONE, target, reason='pojun_set_aside',
                 actor=owner, source_skill=sid)


def pojun_return(rt, w, ctx, sid, node):
    """破军：当前回合结束后，目标获得扣置于其武将牌上的牌。"""
    owner = ctx['owner']
    targets = w.turn_marks.pop((owner, sid, 'pojun_targets'), [])
    if not isinstance(targets, list):
        return
    for target in targets:
        if target not in w.players:
            continue
        cards = w.cards_in_zones(target, ['SPECIAL_ZONE'])
        if cards:
            w.move_cards(cards, Zone.HAND, target, reason='pojun_return',
                         actor=target, source_skill=sid)


def _enyuan_gain_counts(w, ctx):
    """恩怨：本次移动事件中，按来源统计进入该角色区域的牌数。"""
    owner = ctx['owner']
    event = ctx['event']
    to = tuple(event.payload.get('to') or ())
    if len(to) < 2 or to[1] != owner:
        return {}
    counts = {}
    for old in (event.payload.get('from') or {}).values():
        if tuple(old) == to or old[1] in (None, owner):
            continue
        counts[old[1]] = counts.get(old[1], 0) + 1
    return counts


def enyuan_gain_count(w, ctx, args):
    """恩怨：从同一名其他角色一次获得的最大牌数。"""
    counts = _enyuan_gain_counts(w, ctx)
    return max(counts.values()) if counts else 0


def enyuan_gain_draw(rt, w, ctx, sid, node):
    """恩怨：获得一名其他角色两张或更多的牌后，令其摸一张牌。"""
    for pid, count in _enyuan_gain_counts(w, ctx).items():
        if count >= 2 and pid in w.players and w.players[pid].alive:
            w.draw(pid, 1, reason='enyuan')


def enyuan_hurt(rt, w, ctx, sid, node):
    """恩怨：受到伤害后，伤害来源交给你一张手牌，或失去1点体力。"""
    owner = ctx['owner']
    source = ctx['event'].source
    if source not in w.players or source == owner or not w.players[source].alive:
        return
    hand = list(w.cards_in(source, '手牌'))
    options = [{'mode': 2}]
    if hand:
        options.insert(0, {'mode': 1})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=source, target=source,
                    options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else answer
    if mode == 1:
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=source,
                     target=source, candidates=hand)
        if uid not in hand:
            raise RuleError('恩怨 requires a hand card of the damage source')
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain', actor=source,
                     source_skill=sid)
    elif mode == 2:
        w.lose_hp(source, 1, source=owner)
    else:
        raise RuleError('恩怨 requires mode 1 or mode 2')


def xuanhuo_resolve(rt, w, ctx, sid, node):
    """眩惑：令一名其他角色摸两张牌，除非其对你选择的角色使用【杀】，否则你获得其两张牌。"""
    from .agent_api import target_sets, fork
    from .myth_forest_mechanisms import _use_permission
    owner = ctx['owner']
    others = [p for p in w.seat_order if p != owner and w.players[p].alive]
    if not others:
        return
    chosen = choose(w, ctx, sid, 'select_player', candidates=others)
    if chosen not in others:
        raise RuleError('眩惑 requires another living character')
    ctx['event'].payload['phase_draw_replaced'] = True
    w.draw(chosen, 2, reason='xuanhuo')
    victims = [p for p in w.seat_order
               if p != chosen and w.players[p].alive
               and w.distance(chosen, p) <= w.attack_range(chosen)]
    if not victims:
        return
    victim = choose(w, ctx, sid, 'xuanhuo_slash_target', candidates=victims)
    if victim not in victims:
        raise RuleError('眩惑 requires a slash target in range')
    options = [{'mode': 'refuse'}]
    for uid in w.cards_in(chosen, '手牌'):
        if w.effective(uid, 'name', chosen) not in ('杀', '火杀', '雷杀'):
            continue
        if [victim] not in target_sets(w, chosen, '杀', [uid]):
            continue
        probe = fork(w)
        probe._active_skill_use_permission = _use_permission(chosen, sid, uid)
        try:
            probe.use_card(chosen, uid, [victim])
        except RuleError:
            continue
        options.append({'mode': 'slash', 'card': uid, 'targets': [victim]})
    answer = choose(w, ctx, sid, 'xuanhuo_choice', choice_owner=chosen,
                    actor=chosen, options=options)
    if answer not in options:
        raise RuleError('眩惑 answer is not one of the enumerated options')
    if answer['mode'] == 'slash':
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = _use_permission(chosen, sid, answer['card'])
        try:
            w.use_card(chosen, answer['card'], list(answer['targets']))
        finally:
            w._active_skill_use_permission = previous
        return
    pool = w.cards_in_zones(chosen, ['HAND', 'EQUIPMENT'])
    take = min(2, len(pool))
    if not take:
        return
    picked = choose(w, ctx, sid, 'select_cards', candidates=pool, min=take, max=take)
    cards = picked.get('cards') if isinstance(picked, dict) else None
    if not isinstance(cards, list) or len(cards) != take or not set(cards) <= set(pool):
        raise RuleError('眩惑 requires exactly two cards of the chosen character')
    w.move_cards(cards, Zone.HAND, owner, reason='xuanhuo_gain', actor=owner,
                 source_skill=sid)


def fuhun_gain(rt, w, ctx, sid, node):
    """父魂：出牌阶段以此法使用的【杀】造成伤害后，本回合获得武圣与咆哮。"""
    owner = ctx['owner']
    template_id = w.players[owner].character.template_id
    skills = list(node.get('skills') or [])
    for skill_id in skills:
        if skill_id in w.players[owner].character.acquired_skills:
            continue
        w.acquire_skill(owner, w.template_for_skill(skill_id, template_id), skill_id)
    w.turn_marks[(owner, sid, 'granted')] = skills


def fuhun_expire(rt, w, ctx, sid, node):
    """父魂：本回合结束时失去由此获得的技能。"""
    owner = ctx['owner']
    if w.turn_state.get('actor') != owner:
        return
    character = w.players[owner].character
    for skill_id in w.turn_marks.pop((owner, sid, 'granted'), []) or []:
        if skill_id in character.acquired_skills:
            character.acquired_skills.remove(skill_id)
        w.standard_runtime.installed.pop((owner, skill_id), None)


def zishou(rt, w, ctx, sid, node):
    """自守：摸牌阶段多摸三张牌，本回合不能对体力值小于自己的角色使用【杀】。"""
    owner = ctx['owner']
    w.draw(owner, int(node.get('count') or 3), reason='zishou')
    w.turn_marks[(owner, sid, 'zishou')] = 1


def zongshi_prepare(rt, w, ctx, sid, node):
    """宗室：准备阶段手牌数不小于体力值时，本回合使用【杀】无次数和距离限制。"""
    owner = ctx['owner']
    enough = len(w.cards_in(owner, '手牌')) >= w.players[owner].hp
    w.turn_marks[(owner, sid, 'zongshi')] = 1 if enough else 0


def lower_hp_living(w, ctx, args):
    """体力值严格小于拥有者的其他存活角色。"""
    owner = ctx['owner']
    hp = w.players[owner].hp
    return [p for p in w.seat_order
            if p != owner and w.players[p].alive and w.players[p].hp < hp]


def _quan_state(w, owner):
    """钟会的“权”记录：物理上置于其武将牌上，逻辑上单独记账。"""
    return w.players[owner].character.skill_state.setdefault('quan', {'cards': []})


def _quan_cards(w, owner):
    zones = set(w.cards_in_zones(owner, ['SPECIAL_ZONE']))
    state = _quan_state(w, owner)
    state['cards'] = [u for u in state['cards'] if u in zones]
    return state['cards']


def quan_count(w, ctx, args):
    """“权”的数量。"""
    return len(_quan_cards(w, ctx['owner']))


def zenghui_jie(rt, w, ctx, sid, node):
    """谮毁（界）：指定能成为此牌目标的另一名角色，其选择获得一张牌后被替换
    为使用者，或令其也成为此牌的目标。"""
    owner = ctx['owner']
    event = ctx['event']
    use_id = (event.payload or {}).get('use_id')
    use_event = next((e for e in w.events if e.event_id == use_id), None)
    if use_event is None:
        return
    targets = use_event.payload.get('targets') or []
    if len(targets) != 1:
        return
    current = targets[0]
    card_view = dict(use_event.payload.get('card_view') or {})
    card_view['is_virtual'] = True
    candidates = [pid for pid in w.seat_order
                  if pid not in (owner, current) and w.players[pid].alive
                  and w.target_allowed(owner, pid, card_view)]
    if not candidates:
        return
    other = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if other not in candidates:
        raise RuleError('谮毁 requires an enumerated legal target')
    pool = w.cards_in_zones(other, ['HAND', 'EQUIPMENT'])
    options = [{'mode': 2}]
    if pool:
        options.insert(0, {'mode': 1})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=other,
                    target=other, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1 and pool:
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool,
                     target=other)
        if uid not in pool:
            raise RuleError('谮毁 requires one card of the chosen character')
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
        use_event.source = other
        pending = w.pending_uses.get(use_id)
        if pending is not None:
            pending['source'] = other
            pending['origin_source'] = owner
    elif mode == 2:
        target_list = use_event.payload.get('targets')
        if isinstance(target_list, list) and other not in target_list:
            target_list.append(other)
        pending = w.pending_uses.get(use_id)
        if pending is not None:
            remaining = pending.get('remaining_targets')
            if isinstance(remaining, list) and other not in remaining:
                remaining.append(other)
    else:
        raise RuleError('谮毁 requires mode 1 or mode 2')


def jiaojin_jie(rt, w, ctx, sid, node):
    """骄矜（界）：弃一张装备牌，防止此伤害并获得造成此伤害的牌。"""
    owner = ctx['owner']
    event = ctx['event']
    event.cancelled = True
    event.payload['final_amount'] = 0
    cards = list((event.payload or {}).get('subcards') or [])
    card = (event.payload or {}).get('card')
    uid = card or (cards[0] if cards else None)
    if uid:
        state = w.players[owner].character.skill_state.setdefault('jiaojin_jie', {})
        state['gain'] = uid


def jiaojin_jie_gain(rt, w, ctx, sid, node):
    """骄矜（界）：造成伤害的牌进入弃牌堆时获得之。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('jiaojin_jie') or {}
    uid = state.get('gain')
    if not uid:
        return
    payload = ctx['event'].payload or {}
    moved = list(payload.get('cards') or [])
    if uid not in moved:
        return
    state['gain'] = None
    if w.locate(uid)[0] == 'DISCARD_PILE':
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)


def dangxian(rt, w, ctx, sid, node):
    """当先：回合开始时从弃牌堆获得一张【杀】，并执行一个额外的出牌阶段。"""
    owner = ctx['owner']
    slash_pool = [uid for uid in w.zones[('DISCARD_PILE', None, None)]
                  if w.effective(uid, 'name', owner) in ('杀', '火杀', '雷杀')]
    if slash_pool:
        uid = w.rng.choice(sorted(slash_pool))
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    state = w.players[owner].character.skill_state.setdefault('dangxian', {})
    if state.get('turn') == w.turn_state['number']:
        return
    state['turn'] = w.turn_state['number']
    state['extra_play'] = True
    w.start_phase('PLAY')


def dangxian_reset(rt, w, ctx, sid, node):
    """当先：额外出牌阶段结束后恢复阶段顺序，让正常回合继续。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('dangxian') or {}
    if not state.get('extra_play'):
        return
    state['extra_play'] = False
    w._last_phase = -1


def fuli(rt, w, ctx, sid, node):
    """伏枥：濒死时将体力回复至存活其他角色数；若为全场唯一最高体力，
    本回合起无法使用/打出手牌（简化：持续到本轮结束）。"""
    owner = ctx['owner']
    others = sum(1 for pid in w.players
                 if pid != owner and w.players[pid].alive)
    player = w.players[owner]
    if player.hp < others:
        w.recover(owner, others - player.hp, source=owner)
    hps = [w.players[pid].hp for pid in w.players
           if pid != owner and w.players[pid].alive]
    if hps and w.players[owner].hp > max(hps):
        w.add_modifier(property='hand_card_use_prohibited', value=True,
                       player=owner, expires='ROUND_END', source_skill=sid)


def qiaoshuo_jie(rt, w, ctx, sid, node):
    """巧说（界）：与一名角色拼点；赢则本阶段下一张基本/锦囊可多/少选目标且
    无距离；没赢则结束此阶段且本回合锦囊牌不计入手牌数。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('巧说 requires another living character')
    own_hand = list(w.cards_in(owner, '手牌'))
    their_hand = list(w.cards_in(target, '手牌'))
    if not own_hand or not their_hand:
        return
    own = choose(w, ctx, sid, 'select_skill_card', candidates=own_hand,
                 target=owner)
    if own not in own_hand:
        raise RuleError('巧说 requires one own hand card')
    theirs = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                    candidates=their_hand, target=target)
    if theirs not in their_hand:
        raise RuleError('巧说 requires one hand card of the target')
    result = w.pindian(owner, target, own, theirs)
    state = w.players[owner].character.skill_state.setdefault('qiaoshuo', {})
    state['phase'] = w.phase_state['number']
    state['turn'] = w.turn_state['number']
    if result == 'WIN':
        state['lost'] = None
        w.add_modifier(property='slash_extra_target_count', operation='ADD',
                       value=1, player=owner, expires='PHASE_END',
                       source_skill=sid)
        w.add_modifier(property='slash_distance_unlimited', value=True,
                       player=owner, expires='PHASE_END', source_skill=sid)
        w.add_modifier(property='trick_distance_unlimited', value=True,
                       player=owner, expires='PHASE_END', source_skill=sid)
    else:
        state['lost'] = w.turn_state['number']
        w.skip_current_phase(owner, skill=sid)


def jianyong_exempt(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('qiaoshuo') or {}
    return state.get('lost') == w.turn_state['number']


def quanji(rt, w, ctx, sid, node):
    """权计：摸一张牌，然后将一张手牌置于武将牌上称为“权”。"""
    owner = ctx['owner']
    w.draw(owner, 1, reason='quanji')
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('权计 requires own hand card')
    w.move_cards([uid], Zone.SPECIAL_ZONE, owner, reason='quanji', actor=owner,
                 source_skill=sid)
    _quan_state(w, owner)['cards'].append(uid)


def zili(rt, w, ctx, sid, node):
    """自立：减1点体力上限，回复1点体力或摸两张牌，然后获得排异。"""
    owner = ctx['owner']
    player = w.players[owner]
    player.max_hp = max(0, player.max_hp - 1)
    if player.hp > player.max_hp:
        player.hp = player.max_hp
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        w.recover(owner, 1, source=owner)
    elif mode == 2:
        w.draw(owner, 2, reason='zili')
    else:
        raise RuleError('自立 requires mode 1 or mode 2')
    skill_id = node.get('skill')
    if skill_id:
        w.acquire_skill(owner, w.template_for_skill(skill_id, player.character.template_id), skill_id)


def paiyi(rt, w, ctx, sid, node):
    """排异：移去一张“权”，令一名角色摸两张牌；若其手牌多于你，你对其造成1点伤害。"""
    owner = ctx['owner']
    quan = list(_quan_cards(w, owner))
    if not quan:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=quan)
    if uid not in quan:
        raise RuleError('排异 requires one 权 on the character card')
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='paiyi_remove', actor=owner,
                 source_skill=sid)
    _quan_state(w, owner)['cards'].remove(uid)
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        return
    w.draw(target, 2, reason='paiyi')
    if len(w.cards_in(target, '手牌')) > len(w.cards_in(owner, '手牌')):
        w.damage(owner, target, 1, skill=sid)


def danshou_hit(rt, w, ctx, sid, node):
    """胆守：记录本回合成为该其他角色使用牌目标的次数。"""
    owner = ctx['owner']
    source = ctx['event'].source
    if source in (None, owner):
        return
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    hits = state.setdefault('hits', {})
    hits[source] = hits.get(source, 0) + 1


def danshou_reset(rt, w, ctx, sid, node):
    """胆守：新回合开始时清空计数。"""
    owner = ctx['owner']
    w.players[owner].character.skill_state.setdefault(sid, {})['hits'] = {}


def danshou_resolve(rt, w, ctx, sid, node):
    """胆守：其他角色结束阶段，未被其指定则摸一张；否则可弃置等量牌造成1点伤害。"""
    owner = ctx['owner']
    source = ctx['event'].source
    if source is None or source == owner or not w.players[source].alive:
        return
    if owner not in w.players or not w.players[owner].alive:
        return
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    hits = state.setdefault('hits', {}).get(source, 0)
    if hits == 0:
        w.draw(owner, 1, reason='danshou')
        return
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    if len(pool) < hits:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 0}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 1:
        return
    picked = choose(w, ctx, sid, 'select_cards', candidates=pool, min=hits, max=hits)
    cards = picked.get('cards') if isinstance(picked, dict) else None
    if not isinstance(cards, list) or len(cards) != hits or not set(cards) <= set(pool):
        raise RuleError('胆守 requires exactly x cards')
    w.move_cards(cards, Zone.DISCARD_PILE, None, reason='danshou_discard', actor=owner,
                 source_skill=sid)
    w.damage(owner, source, 1, skill=sid)


def juece_mark(rt, w, ctx, sid, node):
    """绝策：记录本回合失去过牌的其他角色。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['players'] = []
    to = tuple(event.payload.get('to') or ())
    for old in (event.payload.get('from') or {}).values():
        pid = old[1]
        if old[0] not in ('HAND', 'EQUIPMENT') or pid in (None, owner):
            continue
        if len(to) > 1 and to[1] == pid:
            continue
        if pid not in state['players']:
            state['players'].append(pid)


def juece_resolve(rt, w, ctx, sid, node):
    """绝策：结束阶段对本回合失去过牌的一名其他角色造成1点伤害。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('turn') != w.turn_state['number']:
        return
    candidates = [p for p in state.get('players', [])
                  if p in w.players and p != owner and w.players[p].alive]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('绝策 requires a character who lost cards this turn')
    w.damage(owner, target, 1, skill=sid)


def miejie(rt, w, ctx, sid, node):
    """灭计：展示一张黑色锦囊牌置于牌堆顶，令一名其他角色交锦囊牌或弃两张非锦囊牌。"""
    owner = ctx['owner']
    pool = [u for u in w.cards_in(owner, '手牌')
            if w.effective(u, 'color', owner) == 'black'
            and w.effective(u, 'category', owner) == '锦囊牌']
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('灭计 requires a black trick card in hand')
    reveal = w._new('CARD_REVEAL', source=owner,
                    payload={'cards': [uid], 'visible_to': list(w.players)}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    w.move_cards([uid], Zone.DRAW_PILE, None, top=True, reason='miejie_top',
                 actor=owner, source_skill=sid)
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        return
    hand = list(w.cards_in(target, '手牌'))
    tricks = [u for u in hand if w.effective(u, 'category', target) == '锦囊牌']
    others = [u for u in hand if w.effective(u, 'category', target) != '锦囊牌']
    discard = min(2, len(others))
    options = [{'mode': 2}] if discard else []
    if tricks:
        options.insert(0, {'mode': 1})
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target, target=target,
                    options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        gift = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                      target=target, candidates=tricks)
        if gift not in tricks:
            raise RuleError('灭计 requires one trick card of the target')
        w.move_cards([gift], Zone.HAND, owner, reason='skill_gain', actor=target,
                     source_skill=sid)
    elif mode == 2:
        picked = choose(w, ctx, sid, 'select_cards', choice_owner=target, target=target,
                        candidates=others, min=discard, max=discard)
        cards = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(cards, list) or len(cards) != discard or not set(cards) <= set(others):
            raise RuleError('灭计 requires discarding non-trick cards')
        w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard', actor=target,
                     source_skill=sid)


def fencheng(rt, w, ctx, sid, node):
    """焚城：其他角色依次选择弃置多于上家的牌，或受到2点火焰伤害。"""
    owner = ctx['owner']
    order = list(w.seat_order)
    start = order.index(owner)
    sequence = [order[(start + i) % len(order)] for i in range(1, len(order))]
    last = 0
    for pid in sequence:
        if not w.players[pid].alive:
            continue
        need = last + 1
        pool = w.cards_in_zones(pid, ['HAND', 'EQUIPMENT'])
        options = [{'mode': 'damage'}]
        if len(pool) >= need:
            options.insert(0, {'mode': 'discard', 'count': need})
        answer = choose(w, ctx, sid, 'choose_mode', choice_owner=pid, target=pid,
                        options=options)
        if isinstance(answer, dict) and answer.get('mode') == 'discard':
            picked = choose(w, ctx, sid, 'select_cards', choice_owner=pid, target=pid,
                            candidates=pool, min=need, max=need)
            cards = picked.get('cards') if isinstance(picked, dict) else None
            if not isinstance(cards, list) or len(cards) != need or not set(cards) <= set(pool):
                raise RuleError('焚城 requires discarding the required count')
            w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard', actor=pid,
                         source_skill=sid)
            last = need
        else:
            w.damage(owner, pid, 2, nature='FIRE', skill=sid)
            last = 0


def _max_over_living(w, getter):
    values = [getter(p) for p in w.seat_order if w.players[p].alive]
    return max(values) if values else 0


def max_hand_count(w, ctx, args):
    """全场存活角色手牌数的最大值。"""
    return _max_over_living(w, lambda p: len(w.cards_in(p, '手牌')))


def max_hp_all(w, ctx, args):
    """全场存活角色体力值的最大值。"""
    return _max_over_living(w, lambda p: w.players[p].hp)


def max_equipment_count(w, ctx, args):
    """全场存活角色装备区牌数的最大值。"""
    return _max_over_living(w, lambda p: len(w.cards_in(p, '装备区的牌')))


def _skip_state(w, owner):
    """奋励：本回合已跳过的阶段数。"""
    state = w.players[owner].character.skill_state.setdefault('skips', {})
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['count'] = 0
    return state


def fenli_skip(rt, w, ctx, sid, node):
    """奋励：跳过当前阶段并计入本回合跳过的阶段数。"""
    owner = ctx['owner']
    w.skip_current_phase(owner, skill=sid)
    _skip_state(w, owner)['count'] += 1


def pingkou_arm(rt, w, ctx, sid, node):
    """平寇：回合结束时登记待结算的伤害目标数（实际结算在下个回合开始时）。"""
    owner = ctx['owner']
    count = int(_skip_state(w, owner).get('count') or 0)
    if count <= 0:
        return
    w.players[owner].character.skill_state.setdefault('pingkou', {})['pending'] = count


def pingkou(rt, w, ctx, sid, node):
    """平寇：回合结束后对至多X名其他角色各造成1点伤害，然后随机获得一张装备牌。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault('pingkou', {})
    count = int(state.pop('pending', 0) or 0)
    if count <= 0 or not w.players[owner].alive:
        return
    candidates = [p for p in w.seat_order if p != owner and w.players[p].alive]
    picked = []
    while candidates and len(picked) < count:
        pool = [p for p in candidates if p not in picked]
        if not pool:
            break
        options = [{'target': p} for p in pool] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        if target not in pool:
            raise RuleError('平寇 requires an enumerated target')
        picked.append(target)
    for target in picked:
        w.damage(owner, target, 1, skill=sid)
    deck = [u for u in w.zones[('DRAW_PILE', None, None)]
            if w.effective(u, 'category', owner) == '装备牌']
    if not deck:
        return
    uid = w.rng.choice(sorted(deck))
    w.move_cards([uid], Zone.HAND, owner, reason='pingkou_gain', actor=owner,
                 source_skill=sid)


def qieting_mark(rt, w, ctx, sid, node):
    """窃听：记录本回合伤害过拥有者的来源。"""
    owner = ctx['owner']
    source = ctx['event'].source
    if source in (None, owner):
        return
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['sources'] = []
    if source not in state['sources']:
        state['sources'].append(source)


def qieting_resolve(rt, w, ctx, sid, node):
    """窃听：其他角色回合结束时三选一。"""
    owner = ctx['owner']
    other = ctx['event'].source
    if other in (None, owner) or not w.players[other].alive:
        return
    if owner not in w.players or not w.players[owner].alive:
        return
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('turn') == w.turn_state['number'] and other in state.get('sources', []):
        return
    hand = list(w.cards_in(other, '手牌'))
    equip = list(w.cards_in(other, '装备区的牌'))
    options = [{'mode': 3}]
    if hand:
        options.insert(0, {'mode': 1})
    if equip:
        options.insert(0, {'mode': 2})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        pool = list(hand)
        w.rng.shuffle(pool)
        viewed = pool[:2]
        reveal = w._new('CARD_REVEAL', source=other, target=owner,
                        payload={'cards': list(viewed), 'visible_to': [owner],
                                 'private': True}, skill=sid)
        w._stage(reveal, 'CARD_REVEALED')
        w._end(reveal)
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=list(viewed))
        if uid not in viewed:
            raise RuleError('窃听 requires one of the viewed cards')
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain', actor=owner,
                     source_skill=sid)
    elif mode == 2:
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=equip)
        if uid not in equip:
            raise RuleError('窃听 requires one equipment card of that character')
        w.move_cards([uid], Zone.EQUIPMENT, owner, reason='skill_gain', actor=owner,
                     source_skill=sid)
    elif mode == 3:
        w.draw(owner, 1, reason='qieting')
    else:
        raise RuleError('窃听 requires mode 1, 2 or 3')


def xianzhou(rt, w, ctx, sid, node):
    """献州：将装备区所有牌交给一名其他角色，其选择你回复X点体力或造成X点分配伤害。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('献州 requires another living character')
    equip = list(w.cards_in(owner, '装备区的牌'))
    count = len(equip)
    if equip:
        w.move_cards(equip, Zone.HAND, target, reason='xianzhou_give', actor=owner,
                     source_skill=sid)
    # 官方 10.19 调整：回复X点体力与分配伤害同时生效（不再二选一）
    if count > 0:
        w.recover(owner, count, source=owner)
    if count <= 0:
        return
    victims = [p for p in w.seat_order
               if p != target and w.players[p].alive
               and w.distance(target, p) <= w.attack_range(target)]
    picked = []
    while victims and len(picked) < count:
        pool = [p for p in victims if p not in picked]
        if not pool:
            break
        options = [{'target': p} for p in pool] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target, target=target,
                        options=options)
        pick = answer.get('target') if isinstance(answer, dict) else None
        if pick is None:
            break
        if pick not in pool:
            raise RuleError('献州 requires an enumerated target')
        picked.append(pick)
    for victim in picked:
        w.damage(target, victim, 1, skill=sid)


def jie_fangquan_skip(rt, w, ctx, sid, node):
    """界放权：跳过出牌阶段，本回合手牌上限等于体力上限。"""
    owner = ctx['owner']
    w.skip_current_phase(owner, skill=sid)
    w.add_modifier(property='hand_limit', operation='SET', value=w.players[owner].max_hp,
                   player=owner, expires='TURN_END', source_skill=sid)
    w.players[owner].character.skill_state.setdefault(sid, {})['armed'] = True


def jie_fangquan_grant(rt, w, ctx, sid, node):
    """放权：回合结束后弃置一张手牌，令一名其他角色获得一个额外的回合。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if not state.pop('armed', False):
        return
    hand = list(w.cards_in(owner, '手牌'))
    if hand:
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
        if uid not in hand:
            raise RuleError('放权 requires one own hand card')
        w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard', actor=owner,
                     source_skill=sid)
    candidates = [p for p in w.seat_order if p != owner and w.players[p].alive]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('放权 requires another living character')
    w.queue_extra_turn(target, source_skill=sid, after_turn=w.turn_state['number'])


def zhiji(rt, w, ctx, sid, node):
    """志继：觉醒——无手牌时回复1点体力或摸两张牌，减1点体力上限，获得观星。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('awakened') or w.cards_in(owner, '手牌'):
        return
    state['awakened'] = True
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        w.recover(owner, 1, source=owner)
    elif mode == 2:
        w.draw(owner, 2, reason='zhiji')
    else:
        raise RuleError('志继 requires mode 1 or mode 2')
    player = w.players[owner]
    player.max_hp = max(0, player.max_hp - 1)
    if player.hp > player.max_hp:
        player.hp = player.max_hp
    skill_id = node.get('skill')
    if skill_id:
        w.acquire_skill(owner, player.character.template_id, skill_id)


def taoxin(rt, w, ctx, sid, node):
    """挑衅：目标须对拥有者使用一张【杀】，否则拥有者弃置其一张牌。"""
    from .agent_api import target_sets, fork
    from .myth_forest_mechanisms import _use_permission
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('挑衅 requires another living character')
    options = [{'mode': 'refuse'}]
    for uid in w.cards_in(target, '手牌'):
        if w.effective(uid, 'name', target) not in ('杀', '火杀', '雷杀'):
            continue
        if [owner] not in target_sets(w, target, '杀', [uid]):
            continue
        probe = fork(w)
        probe._active_skill_use_permission = _use_permission(target, sid, uid)
        try:
            probe.use_card(target, uid, [owner])
        except RuleError:
            continue
        options.append({'mode': 'slash', 'card': uid, 'targets': [owner]})
    answer = choose(w, ctx, sid, 'taoxin_choice', choice_owner=target,
                    actor=target, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'slash':
        uid = answer.get('card')
        if uid not in w.cards_in(target, '手牌'):
            raise RuleError('挑衅 slash answer must be one of the target hand cards')
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = _use_permission(target, sid, uid)
        try:
            w.use_card(target, uid, [owner])
        finally:
            w._active_skill_use_permission = previous
        return
    if mode != 'refuse':
        raise RuleError('挑衅 requires refusing or using a slash')
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('挑衅 requires one card of the target')
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard', actor=owner,
                 source_skill=sid)


def jie_jiangchi(rt, w, ctx, sid, node):
    """界将驰：三选一——1 摸三张且本阶段不能用杀；2 摸一张，本阶段造成伤害后摸一张；
    3 本阶段杀无距离限制且可多使用一张。"""
    owner = ctx['owner']
    answer = choose(w, ctx, sid, 'jiangchi_mode',
                    options=[{'mode': 1}, {'mode': 2}, {'mode': 3}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in (1, 2, 3):
        raise RuleError('界将驰 requires mode 1, 2 or 3')
    w.turn_marks[(owner, sid, 'jiangchi')] = mode
    if mode == 1:
        w.draw(owner, 3, reason='jiangchi')
        w.add_modifier(property='card_name_prohibited',
                       value={'names': ['杀'], 'operations': ['USE', 'PLAY']},
                       player=owner, expires='PHASE_END', source_skill=sid)
    elif mode == 2:
        w.draw(owner, 1, reason='jiangchi')


def anxu_resolve(rt, w, ctx, sid, node):
    """界安恤：令目标获得另一名其他角色一张牌；非装备区则你摸一张，然后手牌较少者摸一张。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('界安恤 requires another living character')
    candidates = [p for p in w.seat_order
                  if p not in (owner, target) and w.players[p].alive
                  and w.cards_in_zones(p, ['HAND', 'EQUIPMENT'])]
    if not candidates:
        return
    source = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if source not in candidates:
        raise RuleError('界安恤 requires a card holder other than the recipient')
    pool = w.cards_in_zones(source, ['HAND', 'EQUIPMENT'])
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('界安恤 requires one card of the chosen character')
    origin = w.locate(uid)[0]
    w.move_cards([uid], Zone.HAND, target, reason='skill_gain', actor=owner, source_skill=sid)
    if origin != 'EQUIPMENT':
        w.draw(owner, 1, reason='anxu')
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 0}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 1:
        return
    counts = {p: len(w.cards_in(p, '手牌')) for p in (target, source) if w.players[p].alive}
    if not counts:
        return
    low = min(counts.values())
    tied = [p for p, c in counts.items() if c == low]
    pick = tied[0] if len(tied) == 1 else choose(w, ctx, sid, 'select_player', candidates=tied)
    if pick not in tied:
        raise RuleError('界安恤 requires one of the tied characters')
    w.draw(pick, 1, reason='anxu')


def zhuiyi(rt, w, ctx, sid, node):
    """界追忆：死亡时令一名其他角色（杀死你的角色除外）摸三张牌并回复1点体力。"""
    owner = ctx['owner']
    event = ctx['event']
    killer = event.payload.get('killer')
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target in (owner, killer):
        raise RuleError('界追忆 requires another living character other than the killer')
    w.draw(target, 3, reason='zhuiyi')
    w.recover(target, 1, source=owner)


def zhenlie(rt, w, ctx, sid, node):
    """界贞烈：成为其他角色使用【杀】或普通锦囊的目标后，失去1点体力令此牌无效，并弃其一张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    source = event.source
    w.lose_hp(owner, 1, source=source)
    event.payload['effect_nullified'] = True
    if source not in w.players or not w.players[source].alive:
        return
    pool = w.cards_in_zones(source, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('界贞烈 requires one card of the card user')
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard', actor=owner,
                 source_skill=sid)


def miji(rt, w, ctx, sid, node):
    """界秘计：结束阶段摸至多X张（X为已损失体力值），然后可将等量手牌交给其他角色。"""
    owner = ctx['owner']
    lost = w.players[owner].max_hp - w.players[owner].hp
    if lost <= 0:
        return
    answer = choose(w, ctx, sid, 'miji_count',
                    options=[{'count': n} for n in range(lost + 1)])
    count = answer.get('count') if isinstance(answer, dict) else None
    if not isinstance(count, int) or not 0 <= count <= lost:
        raise RuleError('界秘计 requires a draw count within lost HP')
    if count == 0:
        return
    w.draw(owner, count, reason='miji')
    others = [p for p in w.seat_order if p != owner and w.players[p].alive]
    if not others:
        return
    for _ in range(count):
        hand = list(w.cards_in(owner, '手牌'))
        if not hand:
            return
        picked = choose(w, ctx, sid, 'select_cards', candidates=hand, min=0, max=1)
        cards = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(cards, list) or not set(cards) <= set(hand):
            raise RuleError('界秘计 requires own hand cards')
        if not cards:
            return
        pid = choose(w, ctx, sid, 'select_player', candidates=others)
        if pid not in others:
            raise RuleError('界秘计 requires another living recipient')
        w.move_cards(cards, Zone.HAND, pid, reason='miji_give', actor=owner,
                     source_skill=sid)


def qianxi(rt, w, ctx, sid, node):
    """潜袭：摸一张牌并弃置一张牌，然后令距离为1的一名角色本回合不能使用或打出同色手牌。"""
    owner = ctx['owner']
    w.draw(owner, 1, reason='qianxi')
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('潜袭 requires own hand card')
    color = w.effective(uid, 'color', owner)
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard', actor=owner,
                 source_skill=sid)
    candidates = [p for p in w.seat_order
                  if p != owner and w.players[p].alive and w.distance(owner, p) == 1]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('潜袭 requires a character at distance 1')
    w.add_modifier(property='card_operation_prohibited',
                   value={'color': color, 'operations': ['USE', 'PLAY']},
                   player=target, expires='TURN_END', source_skill=sid)


def _tian(w, owner):
    return [uid for key, values in w.zones.items()
            if key[0] == 'SPECIAL_ZONE' and key[1] == owner and key[2] == 'tian'
            for uid in values]


def tian_count(w, ctx, args):
    owner = args[0]
    return len(_tian(w, owner))


def tian_distance(w, ctx, args):
    """田的数量作为距离减量（查询以 ADD 叠加，故取负值）。"""
    owner = args[0]
    return -len(_tian(w, owner))


def lost_own_zone_count(w, ctx, args):
    """当前移动事件中离开该角色手牌/装备区且未回到其自身区域的牌数。"""
    owner = args[0]
    event = ctx['event']
    to = event.payload.get('to') or [None, None]
    count = 0
    for uid, origin in (event.payload.get('from') or {}).items():
        if origin[0] not in ('HAND', 'EQUIPMENT') or origin[1] != owner:
            continue
        if to[0] in ('HAND', 'EQUIPMENT') and to[1] == owner:
            continue
        count += 1
    return count


def tuntian_judge(rt, w, ctx, sid, node):
    """屯田：回合外失去牌后判定，红桃获得判定牌，否则将判定牌置于武将牌上称为“田”。"""
    owner = ctx['owner']
    result = w.judge(owner, retain=True, purpose={'kind': 'tuntian', 'source_skill': sid})
    if not isinstance(result, dict):
        return
    uid = result.get('card')
    if not uid or w.locate(uid)[0] != 'PROCESSING':
        return
    if result.get('suit') == 'heart':
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain', actor=owner,
                     source_skill=sid)
        return
    w.move_cards([uid], Zone.SPECIAL_ZONE, owner, special='tian', reason='tuntian',
                 actor=owner, source_skill=sid)


HUASHEN_PACKAGES = ('标', '神话', '一将', '界限', '万象')


def _huashen_state(w, owner, sid):
    return w.players[owner].character.skill_state.setdefault(sid, {})


def huashen_pool(w, owner, sid):
    """化身范围：标准包、风林火山、一将成名、界限突破、万象森罗。

    只纳入已有可执行运行模型的武将；包含"左慈"的武将牌除外，避免再次
    获得化身/新生造成自引用。具体排除名单见不确定清单。
    """
    import json
    index = json.loads((w.model_root / '角色索引.json').read_text(encoding='utf8'))
    own = w.players[owner].character.template_id
    pool = []
    for row in index['characters']:
        tid = row['template_id']
        if tid == own or row.get('execution_status') != 'EXECUTABLE':
            continue
        if tid.split('/')[0] not in HUASHEN_PACKAGES or '左慈' in tid:
            continue
        pool.append(tid)
    return sorted(pool)


def huashen_draw(w, owner, sid, count):
    """从未持有的武将牌中随机补充指定数量的化身牌。"""
    state = _huashen_state(w, owner, sid)
    deck = state.setdefault('deck', [])
    available = [tid for tid in huashen_pool(w, owner, sid) if tid not in deck]
    drawn = []
    for _ in range(count):
        if not available:
            break
        tid = w.rng.choice(available)
        available.remove(tid)
        deck.append(tid)
        drawn.append(tid)
    return drawn


def _huashen_drop(w, owner, sid):
    """失去当前亮出化身牌授予的技能与视为性别。"""
    state = _huashen_state(w, owner, sid)
    character = w.players[owner].character
    granted = state.get('granted')
    if granted:
        if granted in character.acquired_skills:
            character.acquired_skills.remove(granted)
        w.standard_runtime.installed.pop((owner, granted), None)
    state['granted'] = None
    character.gender_override = None


def _huashen_acquire(rt, w, ctx, sid, template_id):
    """亮出的化身牌：取得其一个可执行技能，并按该武将牌改变视为性别。"""
    from .runtime_compiler import digest, load_character
    owner = ctx['owner']
    template = w.templates.get(template_id)
    if template is None:
        template = load_character(w.model_root, template_id, w.strict, w.authoring)
        w.templates[template_id] = template
        w.template_versions[template_id] = digest(template)
    options = [s['skill_id'] for s in template['skills']
               if s['status'] == 'EXECUTABLE' and not s.get('granted_only')]
    if not options:
        return None
    if len(options) == 1:
        skill_id = options[0]
    else:
        answer = choose(w, ctx, sid, 'choose_mode', options=list(options),
                        purpose='huashen_skill', template_id=template_id)
        if answer in options:
            skill_id = answer
        elif answer in (False, None):
            # 游戏开始时验证器没有决策策略，会以“放弃”回答；按最保守方式取首项。
            skill_id = options[0]
        else:
            raise RuleError('化身 must gain one skill of the revealed general card')
    w.acquire_skill(owner, template_id, skill_id)
    w.players[owner].character.gender_override = template['base_state'].get('gender')
    return skill_id


def _huashen_reveal(rt, w, ctx, sid, template_id=None):
    owner = ctx['owner']
    state = _huashen_state(w, owner, sid)
    hidden = [tid for tid in state.get('deck', []) if tid != state.get('revealed')]
    if template_id is None:
        if not hidden:
            return
        if len(hidden) == 1:
            template_id = hidden[0]
        else:
            answer = choose(w, ctx, sid, 'choose_mode', options=list(hidden),
                            purpose='huashen_reveal')
            if answer in hidden:
                template_id = answer
            elif answer in (False, None):
                template_id = hidden[0]
            else:
                raise RuleError('化身 must reveal one of the drawn general cards')
    _huashen_drop(w, owner, sid)
    state['revealed'] = template_id
    state['granted'] = _huashen_acquire(rt, w, ctx, sid, template_id)


def huashen_start(rt, w, ctx, sid, node):
    """化身：游戏开始时随机获得三张武将牌，亮出一张并获得其一个技能。"""
    owner = ctx['owner']
    state = _huashen_state(w, owner, sid)
    state.setdefault('deck', [])
    state['revealed'] = None
    huashen_draw(w, owner, sid, int(node.get('count') or 3))
    _huashen_reveal(rt, w, ctx, sid)


def huashen_turn(rt, w, ctx, sid, node):
    """回合开始或结束后：更换亮出的化身牌，或弃置至多两张未亮出的化身牌后补充等量。"""
    owner = ctx['owner']
    state = _huashen_state(w, owner, sid)
    hidden = [tid for tid in state.get('deck', []) if tid != state.get('revealed')]
    if not hidden:
        return
    options = [{'mode': 'SWITCH'}, {'mode': 'REPLACE', 'max': min(2, len(hidden))}]
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'SWITCH':
        target = choose(w, ctx, sid, 'choose_mode', options=list(hidden))
        if target not in hidden:
            raise RuleError('化身 must switch to one hidden general card')
        _huashen_reveal(rt, w, ctx, sid, target)
        return
    if mode == 'REPLACE':
        selected = choose(w, ctx, sid, 'select_huashen_cards',
                          candidates=list(hidden), min=1, max=min(2, len(hidden)))
        if not isinstance(selected, list) or not selected or not set(selected) <= set(hidden):
            raise RuleError('化身 must discard one or two hidden general cards')
        for tid in selected:
            if tid in state['deck']:
                state['deck'].remove(tid)
        huashen_draw(w, owner, sid, len(selected))
        return
    raise RuleError('化身 requires option 1 or option 2')


def xinsheng(rt, w, ctx, sid, node):
    """新生：受到1点伤害后，若拥有"化身"，获得一张新化身牌并摸一张牌。"""
    owner = ctx['owner']
    huashen_sid = node.get('huashen_skill')
    if not huashen_sid or not w.standard_runtime.enabled(w, owner, huashen_sid):
        return
    huashen_draw(w, owner, huashen_sid, 1)
    w.draw(owner, 1, reason='xinsheng')


def richer_hand_living(w, ctx, args):
    """手牌数不小于给定角色的其他存活角色。"""
    owner = args[0]
    mine = len(w.cards_in(owner, '手牌'))
    return [pid for pid in w.seat_order
            if pid != owner and w.players[pid].alive
            and len(w.cards_in(pid, '手牌')) >= mine]


def juxiang_gain(rt, w, ctx, sid, node):
    """巨象：其他角色使用的【南蛮入侵】结算结束后，你获得之。"""
    owner = ctx['owner']
    event = ctx['event']
    cards = [uid for uid in (event.payload.get('subcards') or [])
             if w.locate(uid)[0] == 'PROCESSING']
    if not cards:
        return
    w.move_cards(cards, Zone.HAND, owner, reason='skill_gain', actor=owner, source_skill=sid)


def lieren_contest(rt, w, ctx, sid, node):
    """烈刃：使用【杀】指定目标后拼点；赢则获得其一张牌，没赢则交换拼点的牌。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if target == owner or target not in w.players or not w.players[target].alive:
        raise RuleError('烈刃 requires another living target')
    pools = {owner: list(w.cards_in(owner, '手牌')),
             target: list(w.cards_in(target, '手牌'))}
    if not pools[owner] or not pools[target]:
        return
    committed = {}
    for participant in (owner, target):
        uid = choose(w, ctx, sid, 'contest_commit', choice_owner=participant,
                     candidates=pools[participant], participants=[owner, target])
        if uid not in pools[participant]:
            raise RuleError('烈刃 requires one hand card from each participant')
        committed[participant] = uid
    ranks = {p: w.effective(u, 'rank', p, 'pindian') for p, u in committed.items()}
    if not all(isinstance(v, int) and 1 <= v <= 13 for v in ranks.values()):
        raise RuleError('烈刃 material needs rank 1..13')
    pindian = w._new('PINDIAN', source=owner, payload={'subtype': 'LIEREN',
        'participants': [owner, target], 'cards': list(committed.values()),
        'submitted_cards': list(committed.values()), 'committed': committed,
        'ranks_by_player': ranks, 'simultaneous': True,
        'choices_visibility': 'PRIVATE_UNTIL_ALL_SUBMITTED'}, skill=sid)
    w._stage(pindian, 'PINDIAN_SELECTED')
    w.move_cards(list(committed.values()), 'PROCESSING', reason='pindian_submit',
                 actor=owner, source_skill=sid)
    w._stage(pindian, 'PINDIAN_REVEAL')
    w._stage(pindian, 'PINDIAN_MODIFY')
    won = ranks[owner] > ranks[target]
    pindian.payload.update(winner=owner if won else None,
                           result='WIN' if won else 'NOT_WIN')
    w._stage(pindian, 'PINDIAN_RESULT')
    if won:
        pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
        if pool:
            gained = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
            if gained not in pool:
                raise RuleError('烈刃 requires one card of the target')
            w.move_cards([gained], Zone.HAND, owner, reason='skill_gain', actor=owner,
                         source_skill=sid)
    else:
        for receiver, other in ((owner, target), (target, owner)):
            uid = committed[other]
            if w.locate(uid)[0] == 'PROCESSING':
                w.move_cards([uid], Zone.HAND, receiver, reason='pindian_swap',
                             actor=owner, source_skill=sid)
    rest = [u for u in committed.values() if w.locate(u)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='pindian_cleanup', actor=owner,
                     source_skill=sid)
    w._stage(pindian, 'PINDIAN_END')
    w._end(pindian)


def _round_number(w):
    return max((p.normal_turns for p in w.players.values()), default=0)


def kanpo_record(rt, w, ctx, sid, node):
    """看破：每轮开始时记录一个锦囊牌名（每种牌名限一次），本轮令该牌无效。"""
    owner = ctx['owner']
    number = ctx['event'].payload.get('round_number')
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('round') == number:
        return
    state['round'] = number
    state['name'] = None
    used = set(state.get('used_names') or [])
    names = sorted({w.effective(uid, 'name', None) for uid in w.cards
                    if w.effective(uid, 'category', None) == '锦囊牌'}
                   - used)
    if not names:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=names, purpose='kanpo_record')
    if answer in names:
        state['name'] = answer
        used.add(answer)
        state['used_names'] = sorted(used)
    elif answer in (False, None):
        return
    else:
        raise RuleError('看破 must record one trick card name')


def kanpo_new_round(w, ctx, args):
    """看破：当前回合开始是否进入新的一轮（每轮只记录一次）。"""
    owner = args[0]
    state = w.players[owner].character.skill_state.get(ctx['skill_id'], {})
    return ctx['event'].payload.get('round_number') != state.get('round')


def kanpo_nullify(rt, w, ctx, sid, node):
    """看破：本轮其他角色使用与记录牌名相同的牌时，令此牌无效，然后摸一张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid, {})
    name = (event.payload.get('card_view') or {}).get('name')
    if not state.get('name') or state.get('name') != name:
        return
    if state.get('round') != _round_number(w):
        return
    if event.source == owner:
        return
    event.payload['effect_nullified_card'] = True
    w.draw(owner, 1, reason='kanpo')


def prepare_conversion(rt, w, owner, sid, program, cards, name):
    """转化程序里的动态约束；返回 True 表示已处理该 kind。"""
    rule = program.get('dynamic_conversion') or {}
    if rule.get('kind') != 'UNUSED_SUIT_THIS_PHASE':
        return False
    suits = {w.effective(uid, 'suit', owner) for uid in cards}
    if len(suits) != 1 or None in suits:
        raise RuleError('以此法使用的两张牌需要同一种花色')
    suit = next(iter(suits))
    used = w.phase_state.setdefault('jie_used_suits', {}).setdefault(
        '%s@%s' % (sid, w.phase_state.get('number')), [])
    if suit in used:
        raise RuleError('本阶段已以此法使用过该花色')
    used.append(suit)
    return True


def mengjin(rt, w, ctx, sid, node):
    """猛进：使用【杀】指定目标后，弃置目标一张牌；装备牌令其不能使用【闪】，否则获得之。"""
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
        raise RuleError('猛进 must discard one card of the target')
    category = w.effective(uid, 'category', target)
    if category in ('武器', '防具', '坐骑（-1）', '坐骑（+1）', '宝物'):
        w.move_cards([uid], Zone.DISCARD_PILE, reason='discard', actor=owner, source_skill=sid)
        event.payload['no_dodge'] = True
        return
    w.move_cards([uid], Zone.HAND, owner, reason='skill_gain', actor=owner, source_skill=sid)


def jieming_jie(rt, w, ctx, sid, node):
    """节命：受到1点伤害后，令一名角色摸两张牌；若其手牌数小于体力上限，你摸一张牌。"""
    owner = ctx['owner']
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    answer = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if answer not in candidates:
        raise RuleError('节命 must choose a living character')
    w.draw(answer, 2, reason='jieming')
    if len(w.cards_in(answer, '手牌')) < w.players[answer].max_hp:
        w.draw(owner, 1, reason='jieming_bonus')


def luanji_response(rt, w, ctx, sid, node):
    """乱击：其他角色响应你使用的【万箭齐发】打出【闪】时，你与其各摸一张牌。"""
    event = ctx['event']
    owner = ctx['owner']
    if event.payload.get('name') != '闪':
        return
    responder = event.source
    if responder == owner or responder not in w.players:
        return
    parent = next((e for e in reversed(w.event_stack) if e.event_type == 'CARD_USE'), None)
    if parent is None or parent.source != owner or parent.payload.get('name') != '万箭齐发':
        return
    w.draw(owner, 1, reason='luanji')
    if w.players[responder].alive:
        w.draw(responder, 1, reason='luanji')


def _parent_use(w):
    return next((e for e in reversed(w.event_stack) if e.event_type == 'CARD_USE'), None)


def shuangxiong_collect(rt, w, ctx, sid, node):
    """双雄：记录以此法使用的【决斗】中其他角色打出的【杀】。"""
    event = ctx['event']
    owner = ctx['owner']
    if event.payload.get('name') != '杀' or event.source == owner:
        return
    parent = _parent_use(w)
    if parent is None or parent.payload.get('name') != '决斗':
        return
    if (parent.payload.get('card_view') or {}).get('source_skill') != sid:
        return
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    tracked = state.setdefault('duel_slashes', {}).setdefault(parent.event_id, [])
    tracked.extend(uid for uid in event.payload.get('subcards') or []
                   if uid not in tracked)


def shuangxiong_gain(rt, w, ctx, sid, node):
    """双雄：因以此法使用的【决斗】受到伤害后，获得该【决斗】中其他角色打出的【杀】。"""
    owner = ctx['owner']
    event = ctx['event']
    use_id = event.payload.get('card_use')
    if not use_id:
        return
    use = next((e for e in w.events if e.event_id == use_id), None)
    if use is None or use.payload.get('name') != '决斗':
        return
    if (use.payload.get('card_view') or {}).get('source_skill') != sid:
        return
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    cards = [uid for uid in state.get('duel_slashes', {}).get(use_id, [])
             if w.locate(uid)[0] == 'DISCARD_PILE']
    if cards:
        w.move_cards(cards, Zone.HAND, owner, reason='skill_gain', actor=owner,
                     source_skill=sid)
    state.get('duel_slashes', {}).pop(use_id, None)


def qimou(rt, w, ctx, sid, node):
    """奇谋：限定技，出牌阶段失去任意点体力，本回合距离-X且可以多使用X张【杀】。"""
    owner = ctx['owner']
    limit = w.players[owner].hp - 1
    if limit < 1:
        raise RuleError('奇谋 requires at least 2 hp')
    options = list(range(1, limit + 1))
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    if answer not in options:
        raise RuleError('奇谋 must choose how many hp to lose')
    w.lose_hp(owner, answer, source=owner)
    w.write_mark(owner, sid, 'qimou', answer)


def qimou_distance(w, ctx, args):
    owner = args[0]
    return -w.read_mark(owner, ctx['skill_id'], 'qimou')


EXPRESSIONS = { 'JIANYONG_EXEMPT': jianyong_exempt,'OWNER_MAX_HP': owner_max_hp, 'LEN': length,
               'GAINED_CARD_COUNT': gained_card_count, 'QINGJIAN_DUE': qingjian_due,
               'ALL_SUBCARDS_IN_HAND': all_subcards_in_hand,
               'JIYUAN_GIVE': jiyuan_give, 'JIYUAN_RECIPIENT': jiyuan_recipient,
               'ENYUAN_GAIN_COUNT': enyuan_gain_count,
               'QUAN_COUNT': quan_count,
               'LOWER_HP_LIVING': lower_hp_living,
               'MAX_HAND_COUNT': max_hand_count, 'MAX_HP_ALL': max_hp_all,
               'MAX_EQUIPMENT_COUNT': max_equipment_count,
               'TIAN_COUNT': tian_count, 'TIAN_DISTANCE': tian_distance,
               'LOST_OWN_ZONE_COUNT': lost_own_zone_count,
               'RICHER_HAND_LIVING': richer_hand_living,
               'KANPO_NEW_ROUND': kanpo_new_round,
               'QIMOU_DISTANCE': qimou_distance}
EFFECTS = {'DANGXIAN': dangxian, 'DANGXIAN_RESET': dangxian_reset,
           'FULI': fuli, 'QIAOSHUO_JIE': qiaoshuo_jie,
           'ZENGHUI_JIE': zenghui_jie, 'JIAOJIN_JIE': jiaojin_jie,
           'JIAOJIN_JIE_GAIN': jiaojin_jie_gain, 'TUXI_DRAW_REPLACE': tuxi_draw_replace, 'JIEYUE_RESOLVE': jieyue_resolve,
           'JIE_FANJIAN': fanjian_reveal_give, 'YIJUE_REVEAL': yijue_reveal,
           'LIYU_GAIN': liyu_gain, 'JIE_JIEYIN': jie_jieyin,
           'JIE_YIJI': jie_yiji, 'ZHAXIANG_LOSE_HP': zhaxiang_lose_hp,
           'PAOXIAO_MARK': paoxiao_mark, 'LIYONG_ARM': liyong_arm,
           'LIYONG_STRIKE': liyong_strike, 'LIYONG_PENALTY': liyong_penalty,
           'JIE_TIEQI': jie_tieqi, 'USE_DAMAGE_BONUS': use_damage_bonus,
           'JIE_LIJIAN': jie_lijian, 'JIE_QICAI': jie_qicai,
           'GUANXING': guanxing, 'QIANXUN_SET_ASIDE': qianxun_set_aside,
           'QIANXUN_RETURN': qianxun_return, 'LIANYING_DISTRIBUTE': lianying_distribute,
           'JIE_GANGLIE': jie_ganglie, 'QINGJIAN_SET_ASIDE': qingjian_set_aside,
           'QINGJIAN_GIVE': qingjian_give,
           'JIE_TIANXIANG': jie_tianxiang, 'JIE_HONGYAN': jie_hongyan,
           'RENDE_TRACK': rende_track, 'JIE_LUOYI': jie_luoyi,
           'ROUND_DAMAGE_BONUS': round_damage_bonus, 'JIE_LUOSHEN': jie_luoshen,
           'JIE_LEIJI': jie_leiji, 'JIJIE': jijie,
           'POJUN_SET_ASIDE': pojun_set_aside, 'POJUN_RETURN': pojun_return,
           'ENYUAN_GAIN_DRAW': enyuan_gain_draw, 'ENYUAN_HURT': enyuan_hurt,
           'XUANHUO_RESOLVE': xuanhuo_resolve,
           'FUHUN_GAIN': fuhun_gain, 'FUHUN_EXPIRE': fuhun_expire,
           'ZISHOU': zishou, 'ZONGSHI_PREPARE': zongshi_prepare,
           'JIE_JIANGCHI': jie_jiangchi, 'ANXU_RESOLVE': anxu_resolve,
           'ZHUIYI': zhuiyi, 'ZHENLIE': zhenlie, 'MIJI': miji,
           'QUANJI': quanji, 'ZILI': zili, 'PAIYI': paiyi, 'QIANXI': qianxi,
           'DANSHOU_HIT': danshou_hit, 'DANSHOU_RESET': danshou_reset,
           'DANSHOU_RESOLVE': danshou_resolve,
           'JUECE_MARK': juece_mark, 'JUECE_RESOLVE': juece_resolve,
           'MIEJIE': miejie, 'FENCHENG': fencheng,
           'FENLI_SKIP': fenli_skip, 'PINGKOU': pingkou,
           'PINGKOU_ARM': pingkou_arm,
           'QIETING_MARK': qieting_mark, 'QIETING_RESOLVE': qieting_resolve,
           'XIANZHOU': xianzhou,
           'JIE_FANGQUAN_SKIP': jie_fangquan_skip,
           'JIE_FANGQUAN_GRANT': jie_fangquan_grant,
           'ZHIJI': zhiji, 'TAOXIN': taoxin,
           'TUNTIAN_JUDGE': tuntian_judge,
           'HUASHEN_START': huashen_start, 'HUASHEN_TURN': huashen_turn,
           'XINSHENG': xinsheng, 'JUXIANG_GAIN': juxiang_gain,
           'LIEREN_CONTEST': lieren_contest,
           'KANPO_RECORD': kanpo_record, 'KANPO_NULLIFY': kanpo_nullify,
           'MENGJIN': mengjin, 'JIEMING_JIE': jieming_jie,
           'LUANJI_RESPONSE': luanji_response,
           'SHUANGXIONG_COLLECT': shuangxiong_collect,
           'SHUANGXIONG_GAIN': shuangxiong_gain, 'QIMOU': qimou}