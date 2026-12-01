"""Generic primitives for 限定/谋 program bodies.

Only parameterized execution primitives live here; no skill identity dispatch.
"""
from .core import RuleError
from .advanced_mechanisms import choose, resource_add

SLASH = ('杀', '火杀', '雷杀')


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _use_event(w, ctx):
    """当前构造牌事件对应的用牌事件（目标确认等子时机使用）。"""
    event = ctx.get('event')
    if event is None:
        return None
    use_id = event.payload.get('use_id')
    if not use_id:
        return None
    return next((item for item in w.events if item.event_id == use_id), None)


def has_skill(w, ctx, args):
    """Whether the owner currently has the exact reviewed skill installed."""
    if len(args) != 1:
        raise RuleError('HAS_SKILL needs one skill id')
    owner = ctx['owner']
    sid = args[0]
    return bool(w.standard_runtime.installed.get((owner, sid))
                and w.standard_runtime.enabled(w, owner, sid))


def legal_virtual_targets(w, owner, virtual):
    """Living opponents the declared virtual card can legally target now."""
    name = virtual['name']
    result = []
    for pid, player in w.players.items():
        if pid == owner or not player.alive:
            continue
        if not w.target_allowed(owner, pid, virtual):
            continue
        if name in SLASH and w.distance(owner, pid) > w.attack_range(owner):
            continue
        if name == '过河拆桥' and not w.cards_in_zones(pid, ['HAND', 'EQUIPMENT', 'JUDGE']):
            continue
        result.append(pid)
    return result


def consume_mark_optional_virtual(runtime, w, ctx, sid, effect):
    """Spend a public mark, draw, then optionally use a virtual card.

    The draw is independent from the optional target: declining the target must
    not refund or lose the already resolved part.
    """
    owner = ctx['owner']
    mark = effect['mark']
    cost = effect['cost']
    if w.players[owner].character.marks.get(mark, 0) < cost:
        return
    resource_add(w, owner, mark, -cost, sid)
    if effect.get('draw'):
        w.draw(owner, effect['draw'])
    virtual = w.virtual_card(effect['name'], [])
    virtual.update(source_skill=sid)
    candidates = legal_virtual_targets(w, owner, virtual)
    if not candidates:
        return
    answer = choose(w, ctx, sid, 'optional_skill_target', candidates=candidates,
                   public_context={'kind': 'optional_virtual_target',
                                   'name': effect['name'], 'targets': candidates})
    if answer is None:
        return
    if answer not in candidates:
        raise RuleError('Optional virtual target is not a legal candidate')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {
        'owner': owner, 'skill_id': sid, 'authorized_stage': 'SKILL_REQUEST',
        'ignore_limit': bool(effect.get('ignore_limit')),
        'ignore_distance': False, 'ignore_armor': False}
    try:
        w.use_card(owner, virtual, [answer])
    finally:
        w._active_skill_use_permission = previous


def choice_values(error, ref):
    kind = error.request['type']
    if kind != 'optional_skill_target':
        return None
    values = [None]
    values.extend(error.request['candidates'])
    return values


def yaowu(rt, w, ctx, sid, effect):
    """耀武：受到【杀】伤害后摸一张牌；红色【杀】则来源回复1点体力或摸一张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    w.draw(owner, 1, reason='yaowu')
    view = event.payload.get('card_view') or {}
    source = event.source
    if view.get('color') != 'red' or source not in w.players \
            or not w.players[source].alive:
        return
    options = [{'mode': 'recover'}, {'mode': 'draw'}]
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=source, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'recover':
        w.recover(source, 1, source=source)
    elif mode == 'draw':
        w.draw(source, 1, reason='yaowu')
    else:
        raise RuleError('耀武 requires recover or draw')


YANGWEI_MARK = '威'


def yangwei(rt, w, ctx, sid, effect):
    """扬威：摸两张牌并获得“威”标记，此技能失效到下个回合结束阶段。"""
    owner = ctx['owner']
    w.draw(owner, 2, reason='yangwei')
    resource_add(w, owner, YANGWEI_MARK, 1, sid)
    if sid not in w.players[owner].character.disabled_skills:
        w.players[owner].character.disabled_skills.append(sid)
    w.players[owner].character.skill_state[sid] = {
        'disabled_turn': w.turn_state['number']}


def yangwei_clear(rt, w, ctx, sid, effect):
    """扬威：阶段结束移除“威”标记。"""
    owner = ctx['owner']
    if w.players[owner].character.marks.get(YANGWEI_MARK, 0):
        w.players[owner].character.marks[YANGWEI_MARK] = 0


def yangwei_ready(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid) or {}
    return sid in w.players[owner].character.disabled_skills and \
        w.turn_state['number'] > state.get('disabled_turn', w.turn_state['number'])


def yangwei_restore(rt, w, ctx, sid, effect):
    """扬威：下个回合结束阶段恢复此技能。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if sid not in w.players[owner].character.disabled_skills:
        return
    if w.turn_state['number'] <= state.get('disabled_turn', w.turn_state['number']):
        return
    w.players[owner].character.disabled_skills.remove(sid)


def first_slash_duel_damage(w, event, owner):
    """本回合第一次由【杀】或【决斗】造成伤害。"""
    if event.event_type != 'DAMAGE' or event.source != owner:
        return False
    view = event.payload.get('card_view') or {}
    if view.get('name') not in ('杀', '火杀', '雷杀', '决斗'):
        return False
    for item in w.events:
        if item is event:
            break
        if item.event_type != 'DAMAGE' or item.cancelled or item.source != owner:
            continue
        other = item.payload.get('card_view') or {}
        if other.get('name') in ('杀', '火杀', '雷杀', '决斗'):
            return False
    return True


def release_skill(w, pid, sid):
    """收回通过技能临时获得的技能。"""
    data = w.standard_runtime.installed.pop((pid, sid), None)
    if not data:
        return
    if sid in w.players[pid].character.acquired_skills:
        w.players[pid].character.acquired_skills.remove(sid)
    for stage, handlers in list(w.triggers.handlers.items()):
        w.triggers.handlers[stage] = [
            item for item in handlers if not (item[1] == sid and item[3] == pid)]


def lvyu(rt, w, ctx, sid, effect):
    """利驭：获得目标区域至多伤害数张牌，然后其摸一张牌；
    若合计获得全部类别牌，其选择令你决斗或获得无双。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if target not in w.players or target == owner or not w.players[target].alive:
        return
    amount = event.payload.get('final_amount', 0)
    if amount <= 0:
        return
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
    gained = []
    if pool:
        answer = choose(w, ctx, sid, 'select_cards', candidates=pool,
                        min=0, max=min(amount, len(pool)))
        picked = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(picked, list) or len(set(picked)) != len(picked) \
                or not set(picked) <= set(pool) or len(picked) > amount:
            raise RuleError('利驭 requires up to damage-count cards from the target')
        if picked:
            w.move_cards(picked, 'HAND', owner, reason='lvyu',
                         actor=owner, source_skill=sid)
            gained = picked
    before = set(w.cards_in(target, '手牌'))
    w.draw(target, 1, reason='lvyu')
    drawn = [uid for uid in w.cards_in(target, '手牌') if uid not in before]
    categories = {w.effective(uid, 'category', person)
                  for uid, person in [(u, owner) for u in gained] +
                  [(u, target) for u in drawn]}
    categories.discard(None)
    if len(categories) < 3:
        return
    options = [{'mode': 'duel'}, {'mode': 'wushuang'}]
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'duel':
        others = [pid for pid in w.seat_order
                  if w.players[pid].alive and pid != target]
        if not others:
            return
        victim = choose(w, ctx, sid, 'select_player', choice_owner=target,
                        candidates=others)
        if victim not in others:
            raise RuleError('利驭 requires the target to name another character')
        virtual = w.virtual_card('决斗', [])
        virtual.update(source_skill=sid, category='锦囊牌', rank_verification='pending')
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                          'name': '决斗', 'authorized_stage': 'SKILL_REQUEST',
                                          'ignore_limit': True, 'ignore_distance': True}
        try:
            w.use_card(owner, virtual, [victim])
        finally:
            w._active_skill_use_permission = previous
    elif mode == 'wushuang':
        template = w.players[owner].character.template_id
        w.acquire_skill(target, template, 'limited.谋吕布.skill_1')
        w.players[target].character.skill_state.setdefault(sid, {})['wushuang_until'] = \
            w.turn_state['number'] + 1
    else:
        raise RuleError('利驭 requires duel or wushuang')


def lvyu_release(rt, w, ctx, sid, effect):
    """利驭：临时无双在目标下个回合结束后失效。"""
    owner = ctx['owner']
    target = ctx['event'].source
    if target != w.turn_state['actor'] or target not in w.players:
        return
    state = w.players[target].character.skill_state.get(sid) or {}
    until = state.get('wushuang_until')
    if until is None or w.turn_state['number'] < until:
        return
    state.pop('wushuang_until', None)
    release_skill(w, target, 'limited.谋吕布.skill_1')


def armor_of(w, owner):
    return w.players[owner].armor


def keji_available(w, owner, sid):
    phase = w.phase_state['number']
    used = lambda mode: w.usage_counter.get((owner, sid, 'phase', phase, mode), 0) >= 1
    return (bool(w.cards_in(owner, '手牌')) and not used(1)) or not used(2)


def keji(rt, w, ctx, sid, effect):
    """克己：弃一张手牌得1点护甲，或失去1点体力得2点护甲（各限一次）。"""
    owner = ctx['owner']
    phase = w.phase_state['number']
    used = lambda mode: w.usage_counter.get((owner, sid, 'phase', phase, mode), 0) >= 1
    options = []
    if w.cards_in(owner, '手牌') and not used(1):
        options.append({'mode': 1})
    if not used(2):
        options.append({'mode': 2})
    if not options:
        raise RuleError('克己 has no remaining branch this phase')
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in (1, 2) or used(mode):
        raise RuleError('克己 requires an available branch')
    key = (owner, sid, 'phase', phase, mode)
    w.usage_counter[key] = 1
    if mode == 1:
        hand = list(w.cards_in(owner, '手牌'))
        if not hand:
            raise RuleError('克己 branch 1 requires a hand card')
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
        if uid not in hand:
            raise RuleError('克己 must discard one hand card')
        w.move_cards([uid], 'DISCARD_PILE', reason='keji', actor=owner, source_skill=sid)
        w.players[owner].armor = min(5, w.players[owner].armor + 1)
    else:
        w.lose_hp(owner, 1, source=owner)
        w.players[owner].armor = min(5, w.players[owner].armor + 2)


def duojing(rt, w, ctx, sid, effect):
    """夺荆：失去1点护甲，此杀无视防具，获得目标一张手牌并本阶段额外出杀一次。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    use = next((x for x in w.events if x.event_id == event.payload.get('use_id')), None)
    if use is None or w.players[owner].armor < 1:
        raise RuleError('夺荆 requires at least one armor point')
    w.players[owner].armor -= 1
    use.payload.setdefault('card_view', {})['ignore_armor'] = True
    hand = list(w.cards_in(target, '手牌'))
    if hand:
        uid = choose(w, ctx, sid, 'select_skill_card', target=target, candidates=hand)
        if uid not in hand:
            raise RuleError('夺荆 must gain one target hand card')
        w.move_cards([uid], 'HAND', owner, reason='duojing', actor=owner, source_skill=sid)
    w.usage_counter[(owner, 'slash', 'phase', w.phase_state['number'])] = max(
        0, w.usage_counter.get((owner, 'slash', 'phase', w.phase_state['number']), 0) - 1)


def yingzi(rt, w, ctx, sid, effect):
    """英姿：摸牌阶段按满足项数额外摸牌、本回合手牌上限与“反间”次数增加。"""
    owner = ctx['owner']
    event = ctx['event']
    count = 0
    if len(w.cards_in(owner, '手牌')) >= 2:
        count += 1
    if w.players[owner].hp >= 2:
        count += 1
    if w.cards_in(owner, '装备区的牌'):
        count += 1
    if not count:
        return
    event.payload['count'] = event.payload.get('count', 0) + count
    w.players[owner].character.skill_state['#yingzi_bonus'] = {
        'turn': w.turn_state['number'], 'count': count}
    w.add_modifier(property='hand_limit', operation='ADD', value=count,
                   player=owner, expires='TURN_END', source_skill=sid)


def fanjian_available(w, owner, sid):
    bonus = w.players[owner].character.skill_state.get('#yingzi_bonus') or {}
    extra = bonus.get('count', 0) if bonus.get('turn') == w.turn_state['number'] else 0
    used = w.usage_counter.get((owner, sid, 'fanjian', w.phase_state['number']), 0)
    return used < 1 + extra


def fanjian(rt, w, ctx, sid, effect):
    """反间：摸一张牌，展示两张含此牌的手牌，令目标获得其中一张；
    若其获得的不是你本次摸的牌，其失去1点体力。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if not fanjian_available(w, owner, sid):
        raise RuleError('反间 usage exhausted')
    key = (owner, sid, 'fanjian', w.phase_state['number'])
    w.usage_counter[key] = w.usage_counter.get(key, 0) + 1
    before = set(w.cards_in(owner, '手牌'))
    w.draw(owner, 1, reason='fanjian')
    drawn = [uid for uid in w.cards_in(owner, '手牌') if uid not in before]
    hand = list(w.cards_in(owner, '手牌'))
    if len(hand) < 2 or not drawn:
        raise RuleError('反间 requires two hand cards including the drawn card')
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand, min=2, max=2)
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or len(cards) != 2 or not set(cards) <= set(hand) \
            or not (set(cards) & set(drawn)):
        raise RuleError('反间 requires two revealed cards including the drawn card')
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': list(cards), 'visible_to': [target],
                             'hand_owner': owner})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    picked = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                    target=owner, candidates=list(cards))
    if picked not in cards:
        raise RuleError('反间 requires the target to gain one revealed card')
    w.move_cards([picked], 'HAND', target, reason='fanjian',
                 actor=owner, source_skill=sid)
    if picked not in drawn and w.players[target].alive:
        w.lose_hp(target, 1, source=owner)


def ganglie(rt, w, ctx, sid, effect):
    """刚烈：选择任意名本局对你造成过伤害的角色，各造成2点伤害（每局每名限一次）。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict):
        state = {'used': []}
        w.players[owner].character.skill_state[sid] = state
    used = state.setdefault('used', [])
    sources = []
    for item in w.events:
        if item.event_type != 'DAMAGE' or item.cancelled:
            continue
        if item.target != owner or not item.source or item.source == owner:
            continue
        if item.source not in w.players or not w.players[item.source].alive:
            continue
        if item.source in used or item.source in sources:
            continue
        sources.append(item.source)
    if not sources:
        raise RuleError('刚烈 has no eligible character')
    chosen = []
    while True:
        remaining = [pid for pid in sources if pid not in chosen]
        if not remaining:
            break
        options = [{'target': pid} for pid in remaining] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        if target not in remaining:
            raise RuleError('刚烈 requires an enumerated character')
        chosen.append(target)
    if not chosen:
        raise RuleError('刚烈 requires at least one character')
    for target in chosen:
        used.append(target)
        w.damage(owner, target, 2, skill=sid)


def qingjian_ready(w, event, owner):
    dest = event.payload.get('to') or ()
    if dest[0] != 'DISCARD_PILE':
        return False
    if event.payload.get('reason') in ('use_cleanup', 'response_cleanup'):
        return False
    if not event.payload.get('cards'):
        return False
    cap = max(1, w.players[owner].hp - 1)
    return len(w.zones.get(('SPECIAL_ZONE', owner, None), [])) < cap


def qingjian_catch(rt, w, ctx, sid, effect):
    """清俭：非因使用进入弃牌堆的牌置于武将牌上（上限为体力值-1，至少1）。"""
    owner = ctx['owner']
    event = ctx['event']
    cap = max(1, w.players[owner].hp - 1)
    zone = w.zones.get(('SPECIAL_ZONE', owner, None), [])
    room = cap - len(zone)
    if room <= 0:
        return
    cards = [uid for uid in (event.payload.get('cards') or [])
             if w.locate(uid)[0] == 'DISCARD_PILE'][:room]
    if cards:
        w.move_cards(cards, 'SPECIAL_ZONE', owner, reason='qingjian',
                     actor=owner, source_skill=sid)


def qingjian_distribute(rt, w, ctx, sid, effect):
    """清俭：出牌阶段结束时将这些牌分配给任意角色。"""
    owner = ctx['owner']
    cards = list(w.zones.get(('SPECIAL_ZONE', owner, None), []))
    for uid in cards:
        if w.locate(uid)[0] != 'SPECIAL_ZONE':
            continue
        target = choose(w, ctx, sid, 'select_player',
                        candidates=[pid for pid in _living(w)])
        if target not in w.players:
            raise RuleError('清俭 requires a living recipient')
        w.move_cards([uid], 'HAND', target, reason='qingjian',
                     actor=owner, source_skill=sid)


def yanyu_end(rt, w, ctx, sid, effect):
    """燕语：出牌阶段结束时令一名其他角色摸三倍弃杀数张牌。"""
    owner = ctx['owner']
    count = w.usage_counter.get((owner, sid, 'yanyu', w.phase_state['number']), 0)
    if count <= 0:
        return
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('燕语 requires another living character')
    w.draw(target, count * 3, reason='yanyu')


def qiaoshi(rt, w, ctx, sid, effect):
    """樵拾：伤害来源可选择令拥有者回复等同伤害的体力，若如此做其摸两张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    source = event.source
    amount = event.payload.get('final_amount', 0)
    if amount <= 0 or source not in w.players or not w.players[source].alive:
        return
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=source,
                    options=[{'mode': 'yes'}, {'mode': 'no'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'yes':
        return
    w.recover(owner, amount, source=source)
    w.draw(source, 2, reason='qiaoshi')


SHENSU_PHASES = {1: ('JUDGE', 'DRAW'), 2: ('DRAW', 'PLAY'), 3: ('PLAY', 'DISCARD')}
SHENSU_KEY = '#shensu'


def _shensu_next(w, owner, sid):
    state = w.players[owner].character.skill_state.get(SHENSU_KEY) or {}
    queue = state.get('queue') or []
    if not queue:
        w.players[owner].character.skill_state.pop(SHENSU_KEY, None)
        return
    pick, target = queue.pop(0)
    state['queue'] = queue
    state['pending'] = True
    w.players[owner].character.skill_state[SHENSU_KEY] = state
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, rank_verification='pending')
    if pick == 2:
        virtual['no_response'] = True
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'name': '杀', 'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': True, 'ignore_distance': True}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


def shensu(rt, w, ctx, sid, effect):
    """神速：选择任意项跳过阶段并视为使用等量无距离限制的【杀】；
    跳过阶段重复则翻面；跳过出牌阶段对应的【杀】不可响应。"""
    owner = ctx['owner']
    picked = []
    while True:
        remaining = [pick for pick in (1, 2, 3) if pick not in picked]
        options = [{'pick': pick} for pick in remaining] + [{'pick': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        pick = answer.get('pick') if isinstance(answer, dict) else None
        if pick is None:
            break
        if pick not in remaining:
            raise RuleError('神速 requires an enumerated option')
        picked.append(pick)
    if not picked:
        raise RuleError('神速 requires at least one option')
    targets = []
    for _ in picked:
        others = [pid for pid in _living(w) if pid != owner]
        if not others:
            targets.append(None)
        elif len(others) == 1:
            targets.append(others[0])
        else:
            target = choose(w, ctx, sid, 'select_player', candidates=others)
            if target not in others:
                raise RuleError('神速 requires an enumerated target')
            targets.append(target)
    counts = {}
    for pick in picked:
        for phase in SHENSU_PHASES[pick]:
            counts[phase] = counts.get(phase, 0) + 1
    if any(value > 1 for value in counts.values()) and w.players[owner].face_up:
        w.turn_over(owner, skill=sid)
    for phase in counts:
        w.skip_phase(owner, phase, skill=sid)
    queue = [(pick, target) for pick, target in zip(picked, targets) if target]
    if not queue:
        return
    w.players[owner].character.skill_state[SHENSU_KEY] = {'queue': queue}
    _shensu_next(w, owner, sid)


def shensu_continue(rt, w, ctx, sid, effect):
    """神速：上一张【杀】结算结束后继续队列中的下一张。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(SHENSU_KEY) or {}
    if not state.get('pending'):
        return
    if (event.payload.get('card_view') or {}).get('source_skill') != sid:
        return
    state['pending'] = False
    w.players[owner].character.skill_state[SHENSU_KEY] = state
    _shensu_next(w, owner, sid)


def zhengzi(rt, w, ctx, sid, effect):
    """整辎：回合结束时回复1点体力并复原武将牌。"""
    owner = ctx['owner']
    if w.players[owner].alive and w.players[owner].hp > 0:
        w.recover(owner, 1, source=owner)
    if not w.players[owner].face_up:
        w.turn_over(owner, skill=sid)


JIANGYIN_TARGET = '#jieyin_target'
LIANGZHU_EXEMPT = '#liangzhu_exempt'


def liangzhu(rt, w, ctx, sid, effect):
    """良助：获得另一角色一张手牌（本回合不计入手牌上限），
    然后令本阶段结姻目标选择移动装备或摸两张牌。"""
    owner = ctx['owner']
    others = [pid for pid in _living(w) if pid != owner and w.cards_in(pid, '手牌')]
    if not others:
        raise RuleError('良助 requires another character with hand cards')
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('良助 requires an enumerated character')
    hand = list(w.cards_in(target, '手牌'))
    uid = choose(w, ctx, sid, 'select_skill_card', target=target, candidates=hand)
    if uid not in hand:
        raise RuleError('良助 must gain one target hand card')
    w.move_cards([uid], 'HAND', owner, reason='liangzhu', actor=owner, source_skill=sid)
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if not isinstance(state, dict):
        state = {}
        w.players[owner].character.skill_state[sid] = state
    state.setdefault('exempt', [])
    state['exempt'].append(uid)
    state['exempt_turn'] = w.turn_state['number']
    jieyin = w.players[owner].character.skill_state.get(JIANGYIN_TARGET) or {}
    jy = jieyin.get('target') if jieyin.get('turn') == w.turn_state['number'] else None
    if jy not in w.players or not w.players[jy].alive:
        return
    options = [{'mode': 'draw'}, {'mode': 'move'}]
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=jy, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'draw':
        w.draw(jy, 2, reason='liangzhu')
    elif mode == 'move':
        _move_equipment(w, ctx, sid, owner)
    else:
        raise RuleError('良助 requires move or draw')


def _move_equipment(w, ctx, sid, owner):
    pool = []
    for pid in _living(w):
        pool.extend(w.cards_in_zones(pid, ['EQUIPMENT']))
    if not pool:
        raise RuleError('良助 has no equipment to move')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('良助 must select an equipment card on the field')
    source = w.locate(uid)[1]
    if source in w.players:
        for slot, value in list(w.players[source].equipment_slots.items()):
            if value == uid:
                w.players[source].equipment_slots.pop(slot, None)
    w.move_cards([uid], 'PROCESSING', reason='liangzhu_move', actor=owner, source_skill=sid)
    w.equip(source if source in w.players else owner, uid)


def jieyin(rt, w, ctx, sid, effect):
    """结姻：出牌阶段开始时令一名男性角色选择交牌回复或令拥有者失去良助并遭顺手牵羊。"""
    owner = ctx['owner']
    males = [pid for pid in _living(w)
             if pid != owner and w.gender_of(pid) == 'male']
    if not males:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=males)
    if target not in males:
        raise RuleError('结姻 requires an enumerated male character')
    w.players[owner].character.skill_state[JIANGYIN_TARGET] = {
        'turn': w.turn_state['number'], 'target': target}
    cards = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    options = [{'mode': 2}]
    if cards:
        options.insert(0, {'mode': 1})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        n = min(2, len(cards))
        picked = choose(w, ctx, sid, 'select_cards', choice_owner=target,
                        target=target, candidates=cards, min=n, max=n)
        sel = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(sel, list) or len(sel) != n:
            raise RuleError('结姻 requires the target to give the required cards')
        w.move_cards(sel, 'HAND', owner, reason='jieyin',
                     actor=owner, source_skill=sid)
        if w.players[target].alive:
            w.recover(target, 1, source=owner)
    elif mode == 2:
        _jieyin_fail(w, owner, sid)
        virtual = w.virtual_card('顺手牵羊', [])
        virtual.update(source_skill=sid, category='锦囊牌', rank_verification='pending')
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                          'name': '顺手牵羊',
                                          'authorized_stage': 'SKILL_REQUEST',
                                          'ignore_limit': True, 'ignore_distance': True}
        try:
            w.use_card(owner, virtual, [target])
        finally:
            w._active_skill_use_permission = previous
    else:
        raise RuleError('结姻 requires branch 1 or 2')


def _jieyin_fail(w, owner, sid):
    """结姻失败：失去良助，回复1点体力并减1点体力上限，获得枭姬。"""
    liangzhu_sid = 'limited.谋孙尚香.skill_1'
    if liangzhu_sid not in w.players[owner].character.disabled_skills:
        w.players[owner].character.disabled_skills.append(liangzhu_sid)
    if sid not in w.players[owner].character.disabled_skills:
        w.players[owner].character.disabled_skills.append(sid)
    if w.players[owner].alive:
        w.recover(owner, 1, source=owner)
    w.change_max_hp(owner, -1)
    template = w.players[owner].character.template_id
    w.acquire_skill(owner, template, 'limited.谋孙尚香.skill_3')


def xiaoji(rt, w, ctx, sid, effect):
    """枭姬：失去装备区的牌后摸两张牌，然后可弃置场上的一张牌。"""
    owner = ctx['owner']
    w.draw(owner, 2, reason='xiaoji')
    pool = []
    for pid in _living(w):
        pool.extend(w.cards_in_zones(pid, ['HAND', 'EQUIPMENT', 'JUDGE']))
    if not pool:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'yes'}, {'mode': 'no'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'yes':
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('枭姬 must select a card on the field')
    w.move_cards([uid], 'DISCARD_PILE', reason='xiaoji', actor=owner, source_skill=sid)


def zhiheng(rt, w, ctx, sid, effect):
    """制衡：弃任意张牌摸等量；若弃置所有手牌，额外摸“业”数+1张。"""
    owner = ctx['owner']
    cards = ctx['args'].get('cards') or []
    discarded_hand = False
    for item in reversed(w.events):
        if item.event_type != 'CARD_MOVE' or item.cancelled:
            continue
        if item.payload.get('reason') != 'discard' or item.source != owner:
            continue
        for uid, src in (item.payload.get('from') or {}).items():
            if uid in cards and src[0] == 'HAND':
                discarded_hand = True
        break
    empty_hand = not w.cards_in(owner, '手牌')
    w.draw(owner, len(cards), reason='zhiheng')
    if discarded_hand and empty_hand:
        x = w.players[owner].character.marks.get('业', 0)
        w.draw(owner, x + 1, reason='zhiheng')


def tongye_guess(rt, w, ctx, sid, effect):
    """统业：结束阶段猜测装备牌数是否变化。"""
    owner = ctx['owner']
    count = sum(len(w.cards_in_zones(pid, ['EQUIPMENT'])) for pid in _living(w))
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'change'}, {'mode': 'same'}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in ('change', 'same'):
        raise RuleError('统业 requires change or same')
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    state.setdefault('pending', []).append({
        'turn': w.turn_state['number'], 'guess': mode == 'change', 'count': count})


def tongye_check(rt, w, ctx, sid, effect):
    """统业：下个准备阶段验证猜测，正确则获得“业”（至多2）。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid) or {}
    pending = state.get('pending') or []
    if not pending:
        return
    record = pending[0]
    if record['turn'] >= w.turn_state['number']:
        return
    pending.pop(0)
    state['pending'] = pending
    w.players[owner].character.skill_state[sid] = state
    count = sum(len(w.cards_in_zones(pid, ['EQUIPMENT'])) for pid in _living(w))
    if (count != record['count']) == record['guess']:
        marks = w.players[owner].character.marks
        if marks.get('业', 0) < 2:
            marks['业'] = marks.get('业', 0) + 1


NANMAN = '南蛮入侵'


def damage_dealt_this_turn(w, owner):
    total = 0
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START' and item.source == owner:
            start = index
    for item in w.events[start:]:
        if item.event_type == 'DAMAGE' and not item.cancelled and item.source == owner:
            total += item.payload.get('final_amount', 0)
    return total


def huoshou_source(rt, w, ctx, sid, effect):
    """祸首：其他角色使用【南蛮入侵】造成伤害时，拥有者成为伤害来源。"""
    event = ctx['event']
    if (event.payload.get('card_view') or {}).get('name') != NANMAN:
        return
    event.source = ctx['owner']


def huoshou_play(rt, w, ctx, sid, effect):
    """祸首：出牌阶段开始令一名角色本回合不能响应南蛮入侵，然后二选一。"""
    owner = ctx['owner']
    candidates = _living(w)
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('祸首 requires an enumerated character')
    options = []
    if any(w.effective(uid, 'name', owner) in ('杀', '闪')
           for uid in w.cards_in(owner, '手牌')):
        options.append({'mode': 'use'})
    if any(w.effective(uid, 'name', owner) == NANMAN
           for uid in w.zones[('DISCARD_PILE', None, None)]):
        options.append({'mode': 'gain'})
    if not options:
        return
    w.add_modifier(property='cannot_respond_names', value=[NANMAN],
                   player=target, expires='TURN_END', source_skill=sid)
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'use':
        cards = [uid for uid in w.cards_in(owner, '手牌')
                 if w.effective(uid, 'name', owner) in ('杀', '闪')]
        if not cards:
            raise RuleError('祸首 requires 杀 or 闪 in hand')
        virtual = w.virtual_card(NANMAN, cards)
        virtual.update(source_skill=sid, category='锦囊牌', rank_verification='pending')
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                          'name': NANMAN,
                                          'authorized_stage': 'SKILL_REQUEST',
                                          'ignore_limit': True}
        try:
            w.use_card(owner, virtual, [])
        finally:
            w._active_skill_use_permission = previous
    elif mode == 'gain':
        pool = [uid for uid in w.zones[('DISCARD_PILE', None, None)]
                if w.effective(uid, 'name', owner) == NANMAN]
        if not pool:
            raise RuleError('祸首 has no 南蛮入侵 in the discard pile')
        uid = w.rng.choice(pool)
        w.move_cards([uid], 'HAND', owner, reason='huoshou',
                     actor=owner, source_skill=sid)
    else:
        raise RuleError('祸首 requires use or gain')


def zaiqi(rt, w, ctx, sid, effect):
    """再起：弃牌阶段结束时令至多X名角色选择令你摸牌或弃红桃让你回复。"""
    owner = ctx['owner']
    x = min(3, damage_dealt_this_turn(w, owner))
    if x <= 0:
        return
    living = _living(w)
    chosen = []
    while len(chosen) < x:
        remaining = [pid for pid in living if pid not in chosen]
        if not remaining:
            break
        options = [{'target': pid} for pid in remaining] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        if target not in remaining:
            raise RuleError('再起 requires an enumerated character')
        chosen.append(target)
    for pid in chosen:
        hand = list(w.cards_in(pid, '手牌'))
        hearts = [uid for uid in hand if w.effective(uid, 'suit', pid) == 'heart']
        options = [{'mode': 1}]
        if hearts and w.players[owner].hp < w.players[owner].max_hp:
            options.append({'mode': 2})
        answer = choose(w, ctx, sid, 'choose_mode', choice_owner=pid, options=options)
        mode = answer.get('mode') if isinstance(answer, dict) else None
        if mode == 1:
            w.draw(owner, 1, reason='zaiqi')
        elif mode == 2:
            uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=pid,
                         target=pid, candidates=hearts)
            if uid not in hearts:
                raise RuleError('再起 requires discarding a heart card')
            w.move_cards([uid], 'DISCARD_PILE', reason='zaiqi',
                         actor=owner, source_skill=sid)
            w.recover(owner, 1, source=owner)


def tuxi_ready(w, event, owner, sid):
    if event.event_type != 'CARD_MOVE' or event.cancelled:
        return False
    dest = event.payload.get('to') or ()
    if not dest or dest[0] != 'HAND' or dest[1] != owner:
        return False
    if event.payload.get('reason') in ('tuxi', 'tuxi_gain'):
        return False
    if w.turn_state.get('actor') != owner:
        return False
    return bool(event.payload.get('cards'))


def tuxi(rt, w, ctx, sid, effect):
    """突袭：将本次获得的任意张牌置入弃牌堆，然后获得至多X名其他角色各一张手牌。"""
    owner = ctx['owner']
    event = ctx['event']
    gained = [uid for uid in (event.payload.get('cards') or [])
              if w.locate(uid)[0] == 'HAND' and w.locate(uid)[1] == owner]
    if not gained:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=gained,
                    min=0, max=len(gained))
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or not set(picked) <= set(gained):
        raise RuleError('突袭 requires a subset of the gained cards')
    if picked:
        w.move_cards(picked, 'DISCARD_PILE', reason='tuxi', actor=owner, source_skill=sid)
    x = len(picked)
    if x <= 0:
        return
    others = [pid for pid in _living(w) if pid != owner and w.cards_in(pid, '手牌')]
    chosen = []
    while len(chosen) < x:
        remaining = [pid for pid in others if pid not in chosen]
        if not remaining:
            break
        target = choose(w, ctx, sid, 'select_player', candidates=remaining)
        if target not in remaining:
            raise RuleError('突袭 requires an enumerated character')
        chosen.append(target)
    for pid in chosen:
        hand = list(w.cards_in(pid, '手牌'))
        if not hand:
            continue
        uid = choose(w, ctx, sid, 'select_skill_card', target=pid, candidates=hand)
        if uid not in hand:
            raise RuleError('突袭 must gain one hand card from the target')
        w.move_cards([uid], 'HAND', owner, reason='tuxi_gain',
                     actor=owner, source_skill=sid)


def dengfeng(rt, w, ctx, sid, effect):
    """登锋：准备阶段选择一名其他角色并选择一项；背水则失去1点体力后执行其余选项。"""
    owner = ctx['owner']
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        raise RuleError('登锋 has no other character')
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('登锋 requires an enumerated character')
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 1}, {'mode': 2}, {'mode': 3}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in (1, 2, 3):
        raise RuleError('登锋 requires branch 1, 2 or 3')
    if mode == 3:
        w.lose_hp(owner, 1, source=owner)
        _dengfeng_one(w, ctx, sid, owner, target, 1)
        _dengfeng_one(w, ctx, sid, owner, target, 2)
        return
    _dengfeng_one(w, ctx, sid, owner, target, mode)


def _dengfeng_one(w, ctx, sid, owner, target, mode):
    if mode == 1:
        pool = list(w.cards_in_zones(target, ['EQUIPMENT']))
        if not pool:
            return
        n = min(2, len(pool))
        answer = choose(w, ctx, sid, 'select_cards', candidates=pool, min=n, max=n)
        cards = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(cards, list) or len(cards) != n:
            raise RuleError('登锋 requires selecting up to two equipment cards')
        for uid in cards:
            if w.locate(uid)[0] != 'EQUIPMENT':
                continue
            for slot, value in list(w.players[target].equipment_slots.items()):
                if value == uid:
                    w.players[target].equipment_slots.pop(slot, None)
        w.move_cards(cards, 'HAND', target, reason='dengfeng',
                     actor=owner, source_skill=sid)
    else:
        pile = [uid for uid in w.zones[('DRAW_PILE', None, None)]
                if w.effective(uid, 'name', owner) in ('杀', '火杀', '雷杀')]
        if not pile:
            return
        uid = w.rng.choice(pile)
        w.move_cards([uid], 'HAND', owner, reason='dengfeng',
                     actor=owner, source_skill=sid)


def _slash_uses_this_turn(w, owner):
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START' and item.source == owner:
            start = index
    return [item for item in w.events[start:]
            if item.event_type == 'CARD_USE' and not item.cancelled
            and item.source == owner
            and (item.payload.get('card_view') or {}).get('name') in ('杀', '火杀', '雷杀')]


def paoxiao_target(rt, w, ctx, sid, effect):
    """咆哮：本回合已使用过【杀】时，令攻击范围内其他角色非锁定技失效。"""
    owner = ctx['owner']
    if len(_slash_uses_this_turn(w, owner)) < 2:
        return
    for pid in _living(w):
        if pid == owner:
            continue
        if w.distance(owner, pid) <= w.attack_range(owner):
            w.add_modifier(property='nonlocked_skills_disabled', value=True,
                           player=pid, expires='TURN_END', source_skill=sid)


def paoxiao_damage(rt, w, ctx, sid, effect):
    """咆哮：装备武器时使用的【杀】伤害+1。"""
    if w.players[ctx['owner']].equipment_slots.get('weapon'):
        ctx['event'].payload['amount'] = ctx['event'].payload.get('amount', 1) + 1


XIEJI_KEY = '#xieji'


def xieji_pick(rt, w, ctx, sid, effect):
    """协击：准备阶段选择一名其他角色。"""
    owner = ctx['owner']
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('协击 requires another living character')
    w.players[owner].character.skill_state[sid] = {'target': target}


def xieji_ready(w, owner, sid, event):
    state = w.players[owner].character.skill_state.get(sid) or {}
    return state.get('target') == event.source


def _xieji_next(w, owner, sid):
    state = w.players[owner].character.skill_state.get(XIEJI_KEY) or {}
    queue = state.get('queue') or []
    if not queue:
        w.players[owner].character.skill_state.pop(XIEJI_KEY, None)
        return
    target = queue.pop(0)
    state['queue'] = queue
    state['pending'] = True
    w.players[owner].character.skill_state[XIEJI_KEY] = state
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'name': '杀', 'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': True, 'ignore_distance': True}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


def xieji_targets(w):
    """本回合成为过【杀】目标的角色，按出现顺序去重。"""
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START':
            start = index
    seen = []
    for item in w.events[start:]:
        if item.event_type != 'CARD_USE' or item.cancelled:
            continue
        if (item.payload.get('card_view') or {}).get('name') not in ('杀', '火杀', '雷杀'):
            continue
        for tid in item.payload.get('targets') or []:
            if tid not in seen and tid in w.players and w.players[tid].alive:
                seen.append(tid)
    return seen


def xieji(rt, w, ctx, sid, effect):
    """协击：结束阶段视为对至多两名本回合成为杀目标的角色使用杀，然后摸X张。"""
    owner = ctx['owner']
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START':
            start = index
    seen = xieji_targets(w)
    chosen = []
    while len(chosen) < 2:
        remaining = [pid for pid in seen if pid not in chosen]
        if not remaining:
            break
        options = [{'target': pid} for pid in remaining] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        if target not in remaining:
            raise RuleError('协击 requires an enumerated character')
        chosen.append(target)
    damage = 0
    for item in w.events[start:]:
        if item.event_type != 'DAMAGE' or item.cancelled:
            continue
        if (item.payload.get('card_view') or {}).get('name') in ('杀', '火杀', '雷杀'):
            damage += item.payload.get('final_amount', 0)
    if chosen:
        w.players[owner].character.skill_state[XIEJI_KEY] = {
            'queue': list(chosen), 'pending': False, 'draw': min(3, damage)}
        _xieji_next(w, owner, sid)
    elif damage:
        w.draw(owner, min(3, damage), reason='xieji')


def xieji_continue(rt, w, ctx, sid, effect):
    """协击：上一张【杀】结算结束后继续队列。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(XIEJI_KEY) or {}
    if not state.get('pending'):
        return
    if (event.payload.get('card_view') or {}).get('source_skill') != sid:
        return
    state['pending'] = False
    w.players[owner].character.skill_state[XIEJI_KEY] = state
    if state.get('queue'):
        _xieji_next(w, owner, sid)
    else:
        draw = state.get('draw', 0)
        w.players[owner].character.skill_state.pop(XIEJI_KEY, None)
        if draw:
            w.draw(owner, draw, reason='xieji')


MOUYI_PLANS = ['围城断粮', '擂鼓进军']


def _mouyi(w, ctx, sid, owner, target, plans=None):
    order = list(plans or MOUYI_PLANS)
    target_pick = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                         options=[{'plan': plan} for plan in order])
    tplan = target_pick.get('plan') if isinstance(target_pick, dict) else None
    if tplan not in order:
        raise RuleError('谋弈 requires the target to pick a plan')
    own_pick = choose(w, ctx, sid, 'choose_mode',
                      options=[{'plan': plan} for plan in order])
    oplan = own_pick.get('plan') if isinstance(own_pick, dict) else None
    if oplan not in order:
        raise RuleError('谋弈 requires the owner to pick a plan')
    return oplan if oplan != tplan else None


def duanliang(rt, w, ctx, sid, effect):
    """断粮：与一名其他角色谋弈，围城断粮或擂鼓进军。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    plan = _mouyi(w, ctx, sid, owner, target)
    if plan is None:
        return
    if plan == '围城断粮':
        judges = [uid for uid in w.cards_in_zones(target, ['JUDGE'])
                  if w.effective(uid, 'name', owner) == '兵粮寸断']
        if judges:
            pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
            if not pool:
                return
            uid = choose(w, ctx, sid, 'select_skill_card', target=target, candidates=pool)
            if uid not in pool:
                raise RuleError('断粮 must gain one card of the target')
            w.move_cards([uid], 'HAND', owner, reason='duanliang',
                         actor=owner, source_skill=sid)
            return
        top = w.take_top_cards(1, reason='duanliang')
        if not top:
            return
        w.move_cards(top, 'HAND', owner, reason='duanliang',
                     actor=owner, source_skill=sid)
        virtual = w.virtual_card('兵粮寸断', list(top))
        virtual.update(source_skill=sid, category='锦囊牌', rank_verification='pending')
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                          'name': '兵粮寸断',
                                          'authorized_stage': 'SKILL_REQUEST',
                                          'ignore_limit': True, 'ignore_distance': True}
        try:
            w.use_card(owner, virtual, [target])
        finally:
            w._active_skill_use_permission = previous
    else:
        virtual = w.virtual_card('决斗', [])
        virtual.update(source_skill=sid, category='锦囊牌', rank_verification='pending')
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                          'name': '决斗',
                                          'authorized_stage': 'SKILL_REQUEST',
                                          'ignore_limit': True, 'ignore_distance': True}
        try:
            w.use_card(owner, virtual, [target])
        finally:
            w._active_skill_use_permission = previous


def shipo(rt, w, ctx, sid, effect):
    """势迫：令体力少于你的角色或所有判定区有兵粮寸断的其他角色
    选择交牌或受到1点伤害；获得的牌可交给一名其他角色。"""
    owner = ctx['owner']
    weak = [pid for pid in _living(w)
            if pid != owner and w.players[pid].hp < w.players[owner].hp]
    judged = [pid for pid in _living(w)
              if pid != owner
              and any(w.effective(uid, 'name', owner) == '兵粮寸断'
                      for uid in w.cards_in_zones(pid, ['JUDGE']))]
    options = []
    if weak:
        options.append({'mode': 'weak'})
    if judged:
        options.append({'mode': 'judged'})
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'weak':
        target = choose(w, ctx, sid, 'select_player', candidates=weak)
        if target not in weak:
            raise RuleError('势迫 requires the chosen character')
        targets = [target]
    elif mode == 'judged':
        targets = list(judged)
    else:
        raise RuleError('势迫 requires weak or judged branch')
    gained = []
    for pid in targets:
        if not w.players[pid].alive:
            continue
        hand = list(w.cards_in(pid, '手牌'))
        choices = [{'mode': 'damage'}]
        if hand:
            choices.insert(0, {'mode': 'give'})
        answer = choose(w, ctx, sid, 'choose_mode', choice_owner=pid, options=choices)
        pick = answer.get('mode') if isinstance(answer, dict) else None
        if pick == 'give':
            uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=pid,
                         target=pid, candidates=hand)
            if uid not in hand:
                raise RuleError('势迫 requires giving one hand card')
            w.move_cards([uid], 'HAND', owner, reason='shipo',
                         actor=owner, source_skill=sid)
            gained.append(uid)
        elif pick == 'damage':
            w.damage(owner, pid, 1, skill=sid)
        else:
            raise RuleError('势迫 requires give or damage')
    if not gained:
        return
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'yes'}, {'mode': 'no'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'yes':
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('势迫 requires another living character')
    pool = [uid for uid in gained if w.locate(uid)[0] == 'HAND']
    if not pool:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=pool,
                    min=0, max=len(pool))
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or not set(picked) <= set(pool):
        raise RuleError('势迫 requires a subset of the gained cards')
    if picked:
        w.move_cards(picked, 'HAND', target, reason='shipo',
                     actor=owner, source_skill=sid)


def damaged_players_this_turn(w):
    """本回合受到过伤害的角色（按出现顺序去重）。"""
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START':
            start = index
    seen = []
    for item in w.events[start:]:
        if item.event_type != 'DAMAGE' or item.cancelled:
            continue
        if item.payload.get('final_amount', 0) <= 0:
            continue
        if item.target in w.players and item.target not in seen:
            seen.append(item.target)
    return seen


def biyue(rt, w, ctx, sid, effect):
    """闭月（官方 11.16）：结束阶段，可以摸 X+1 张牌并令一名其他角色弃置 X 张牌
    （X 为本回合受到伤害的角色数，至少为 1 且至多为 4）。"""
    owner = ctx['owner']
    x = max(1, min(4, len(damaged_players_this_turn(w))))
    w.draw(owner, x + 1, reason='biyue')
    others = [p for p in w.seat_order
              if p != owner and w.players[p].alive]
    if not others:
        return
    options = [{'target': p} for p in others]
    answer = choose(w, ctx, sid, 'choose_mode', target=owner, options=options)
    pick = answer.get('target') if isinstance(answer, dict) else None
    if pick is None:
        return
    if pick not in others:
        raise RuleError('闭月 requires an enumerated target')
    pool = w.cards_in(pick, '手牌')
    want = min(x, len(pool))
    if want <= 0:
        return
    picked = choose(w, ctx, sid, 'select_cards', candidates=pool,
                    min=want, max=want, target=pick)
    cards = picked.get('cards') if isinstance(picked, dict) else None
    if not isinstance(cards, list) or len(cards) != want or not set(cards) <= set(pool):
        raise RuleError('闭月 requires discarding X cards from the chosen player')
    w.move_cards(cards, 'DISCARD_PILE', None, reason='discard', actor=owner,
                 source_skill=sid)


LIJIAN_KEY = '#lijian'


def _lijian_next(w, owner, sid):
    state = w.players[owner].character.skill_state.get(LIJIAN_KEY) or {}
    queue = state.get('queue') or []
    if not queue:
        w.players[owner].character.skill_state.pop(LIJIAN_KEY, None)
        return
    user, target = queue.pop(0)
    state['queue'] = queue
    state['pending'] = True
    w.players[owner].character.skill_state[LIJIAN_KEY] = state
    virtual = w.virtual_card('决斗', [])
    virtual.update(source_skill=sid, rank_verification='pending', category='锦囊牌')
    wushuang = state.get('wushuang')
    overrides = getattr(w, '_numeric_overrides', None)
    if overrides is None:
        overrides = w._numeric_overrides = {}
    if wushuang is not None:
        for participant in (user, target):
            overrides[(participant, 'duel_response_count')] = 2
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': user, 'skill_id': sid, 'name': '决斗',
                                      'authorized_stage': 'SKILL_REQUEST'}
    try:
        w.use_card(user, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


def lijian(rt, w, ctx, sid, effect):
    """离间：选至少两名其他角色，弃置X张牌，然后依次对逆时针最近座次
    的另一名离间目标视为使用【决斗】。"""
    owner = ctx['owner']
    targets = ctx['args'].get('target')
    if not isinstance(targets, list) or len(targets) < 2:
        raise RuleError('离间 requires at least two other targets')
    if any(t not in w.players or not w.players[t].alive or t == owner
           for t in targets):
        raise RuleError('离间 requires living other targets')
    # 官方 11.16：不再弃置X张牌；可令其中一名男性角色于结算中视为拥有【无双】
    wushuang = None
    allow = bool(effect.get('allow_wushuang')) if isinstance(effect, dict) else False
    males = [t for t in targets if getattr(w.players[t], 'gender', None) == 'male']
    if allow and males:
        options = [{'target': p} for p in males] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', target=owner, options=options)
        pick = answer.get('target') if isinstance(answer, dict) else None
        if pick is not None:
            if pick not in males:
                raise RuleError('离间 requires an enumerated male target')
            wushuang = pick
    order = sorted(targets, key=lambda p: w.seat_order.index(p))
    queue = [(order[i], order[(i + 1) % len(order)]) for i in range(len(order))]
    w.players[owner].character.skill_state[LIJIAN_KEY] = {
        'queue': queue, 'pending': False, 'wushuang': wushuang}
    _lijian_next(w, owner, sid)


def lijian_continue(rt, w, ctx, sid, effect):
    """离间：上一张【决斗】结算结束后继续队列。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(LIJIAN_KEY) or {}
    if not state.get('pending'):
        return
    if (event.payload.get('card_view') or {}).get('source_skill') != sid:
        return
    state['pending'] = False
    w.players[owner].character.skill_state[LIJIAN_KEY] = state
    overrides = getattr(w, '_numeric_overrides', None)
    if overrides:
        for participant in list(overrides):
            if participant and participant[1] == 'duel_response_count':
                overrides.pop(participant, None)
    if state.get('queue'):
        _lijian_next(w, owner, sid)
    else:
        w.players[owner].character.skill_state.pop(LIJIAN_KEY, None)


def xianzhen(rt, w, ctx, sid, effect):
    """陷阵：选择一名其他角色，本阶段对其使用牌无距离限制。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('陷阵 requires a living other target')
    w.players[owner].character.skill_state[sid] = {
        'target': target, 'phase': w.phase_state['number']}


def xianzhen_against(w, owner, sid):
    """陷阵：本阶段无距离限制的目标列表（处于同一出牌阶段才有效）。"""
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('phase') != w.phase_state['number']:
        return []
    target = state.get('target')
    if target and target in w.players and w.players[target].alive:
        return [target]
    return []


def tieqi(rt, w, ctx, sid, effect):
    """铁骑：杀指定目标后令其非锁定技失效、不能使用闪，并进行谋弈。"""
    owner = ctx['owner']
    target = ctx['event'].target
    if not target or target not in w.players or not w.players[target].alive \
            or target == owner:
        return
    w.add_modifier(property='nonlocked_skills_disabled', value=True,
                   player=target, expires='TURN_END', source_skill=sid)
    ctx['event'].payload['no_dodge'] = True
    plan = _mouyi(w, ctx, sid, owner, target, ['直取敌营', '扰阵疲敌'])
    if plan == '直取敌营':
        pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
        if not pool:
            return
        uid = choose(w, ctx, sid, 'select_skill_card', target=target,
                     candidates=pool)
        if uid not in pool:
            raise RuleError('铁骑 must gain one card of the target')
        w.move_cards([uid], 'HAND', owner, reason='tieqi',
                     actor=owner, source_skill=sid)
    elif plan == '扰阵疲敌':
        w.draw(owner, 2, reason='tieqi')


def xianzhen_contest(rt, w, ctx, sid, effect):
    """陷阵（杀）：与目标拼点；赢则造成1点伤害、此杀无视防具且不计次数，
    其拼点牌为唯一手牌时此杀伤害+1；拼点牌中的【杀】由你获得。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if not target or target == owner or target not in w.players:
        return
    use = next((e for e in w.events
                if e.event_id == event.payload.get('use_id')), None)
    if use is None or (use.payload.get('targets') or []) != [target]:
        return
    own = list(w.cards_in(owner, '手牌'))
    theirs = list(w.cards_in(target, '手牌'))
    if not own or not theirs:
        return
    ocard = choose(w, ctx, sid, 'contest_commit', candidates=own,
                   participants=[owner, target])
    if ocard not in own:
        raise RuleError('陷阵 requires the owner hand card')
    only_hand = len(theirs) == 1
    tcard = choose(w, ctx, sid, 'contest_commit', choice_owner=target,
                   candidates=theirs, participants=[owner, target])
    if tcard not in theirs:
        raise RuleError('陷阵 requires the target hand card')
    orank = w.effective(ocard, 'rank', owner, 'pindian')
    trank = w.effective(tcard, 'rank', target, 'pindian')
    if trank is None:
        raise RuleError('陷阵 pindian cards require ranks')
    if w.effective(tcard, 'name', target) == '酒' \
            and has_skill(w, {'owner': owner}, ['limited.gaoshun.jinjiu']):
        trank = 1
    pindian = w._new('PINDIAN', source=owner, skill=sid, payload={
        'subtype': 'XIANZHEN', 'participants': [owner, target],
        'cards': [ocard, tcard], 'submitted_cards': [ocard, tcard],
        'committed': {owner: ocard, target: tcard},
        'ranks_by_player': {owner: orank, target: trank},
        'simultaneous': True, 'choices_visibility': 'PRIVATE_UNTIL_ALL_SUBMITTED'})
    w._stage(pindian, 'PINDIAN_SELECTED')
    moving = [u for u in (ocard, tcard) if w.locate(u)[0] != 'PROCESSING']
    if moving:
        w.move_cards(moving, 'PROCESSING', reason='pindian_submit',
                     actor=owner, source_skill=sid)
    w._stage(pindian, 'PINDIAN_REVEAL')
    w._stage(pindian, 'PINDIAN_MODIFY')
    won = orank > trank
    pindian.payload.update(winner=owner if won else None,
                           result='WIN' if won else 'NOT_WIN')
    w._stage(pindian, 'PINDIAN_RESULT')
    slashes = [u for u in (ocard, tcard)
               if w.locate(u)[0] == 'PROCESSING'
               and w.effective(u, 'name', owner) in SLASH]
    if slashes:
        w.move_cards(slashes, 'HAND', owner, reason='xianzhen',
                     actor=owner, source_skill=sid)
    rest = [u for u in (ocard, tcard) if w.locate(u)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='pindian_cleanup',
                     actor=owner, source_skill=sid)
    w._stage(pindian, 'PINDIAN_END')
    w._end(pindian)
    if not won:
        return
    w.damage(owner, target, 1, skill=sid)
    view = use.payload.setdefault('card_view', {})
    view['ignore_armor'] = True
    rule = use.payload.get('usage_rule')
    if isinstance(rule, dict):
        rule['count_increment'] = 0
    if only_hand:
        use.payload['liegong_bonus'] = use.payload.get('liegong_bonus', 0) + 1


def jinjiu_damage(rt, w, ctx, sid, effect):
    """禁酒：受到【酒】【杀】造成的伤害时，此伤害调整为1。"""
    event = ctx['event']
    if event.target != ctx['owner']:
        return
    view = event.payload.get('card_view') or {}
    if view.get('name') not in ('酒',) + SLASH:
        return
    if event.payload.get('amount', 1) > 1:
        event.payload['amount'] = 1


def _round_number(w):
    from .active_mechanisms import round_info
    return round_info(w)[0]


def used_name_this_turn(w, owner, name):
    """本回合该角色是否使用过指定牌名。"""
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START':
            start = index
    return any(item.event_type == 'CARD_USE' and not item.cancelled
               and item.source == owner
               and (item.payload.get('card_view') or {}).get('name') == name
               for item in w.events[start:])


def mou_pindian(w, ctx, sid, owner, target, subtype, owner_cards=None,
                target_cards=None, target_rank_override=None,
                keep_slash_for_owner=False):
    """共享拼点：双方各提交一张手牌，点数大者获胜；返回结果或 None。"""
    own = list(owner_cards if owner_cards is not None
               else w.cards_in(owner, '手牌'))
    theirs = list(target_cards if target_cards is not None
                  else w.cards_in(target, '手牌'))
    if not own or not theirs:
        return None
    ocard = choose(w, ctx, sid, 'contest_commit', candidates=own,
                   participants=[owner, target])
    if ocard not in own:
        raise RuleError('拼点 requires the owner hand card')
    only_hand = len(theirs) == 1
    tcard = choose(w, ctx, sid, 'contest_commit', choice_owner=target,
                   candidates=theirs, participants=[owner, target])
    if tcard not in theirs:
        raise RuleError('拼点 requires the target hand card')
    orank = w.effective(ocard, 'rank', owner, 'pindian')
    trank = w.effective(tcard, 'rank', target, 'pindian')
    if target_rank_override is not None:
        trank = target_rank_override(tcard, trank)
    if orank is None or trank is None:
        raise RuleError('拼点需要有效点数')
    pindian = w._new('PINDIAN', source=owner, skill=sid, payload={
        'subtype': subtype, 'participants': [owner, target],
        'cards': [ocard, tcard], 'submitted_cards': [ocard, tcard],
        'committed': {owner: ocard, target: tcard},
        'ranks_by_player': {owner: orank, target: trank},
        'simultaneous': True, 'choices_visibility': 'PRIVATE_UNTIL_ALL_SUBMITTED'})
    w._stage(pindian, 'PINDIAN_SELECTED')
    moving = [u for u in (ocard, tcard) if w.locate(u)[0] != 'PROCESSING']
    if moving:
        w.move_cards(moving, 'PROCESSING', reason='pindian_submit',
                     actor=owner, source_skill=sid)
    w._stage(pindian, 'PINDIAN_REVEAL')
    w._stage(pindian, 'PINDIAN_MODIFY')
    won = orank > trank
    pindian.payload.update(winner=owner if won else None,
                           result='WIN' if won else 'NOT_WIN')
    w._stage(pindian, 'PINDIAN_RESULT')
    if keep_slash_for_owner:
        slashes = [u for u in (ocard, tcard)
                   if w.locate(u)[0] == 'PROCESSING'
                   and w.effective(u, 'name', owner) in SLASH]
        if slashes:
            w.move_cards(slashes, 'HAND', owner, reason='pindian_gain',
                         actor=owner, source_skill=sid)
    rest = [u for u in (ocard, tcard) if w.locate(u)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='pindian_cleanup',
                     actor=owner, source_skill=sid)
    w._stage(pindian, 'PINDIAN_END')
    w._end(pindian)
    return {'won': won, 'owner_card': ocard, 'target_card': tcard,
            'only_hand': only_hand}


def lieyin(rt, w, ctx, sid, effect):
    """烈刃：使用杀指定唯一目标后摸一张牌并与其拼点；赢则杀结算后
    可对另一名其他角色造成1点伤害。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    use = _use_event(w, ctx)
    if use is None or (use.payload.get('targets') or []) != [target]:
        return
    if target == owner or target not in w.players:
        return
    w.draw(owner, 1, reason='lieyin')
    result = mou_pindian(w, ctx, sid, owner, target, 'LIEYIN')
    if not result or not result['won']:
        return
    w.players[owner].character.skill_state[sid] = {
        'use_id': use.event_id, 'target': target}


def lieyin_damage(rt, w, ctx, sid, effect):
    """烈刃：拼点赢得的杀结算结束后，可对另一名其他角色造成1点伤害。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if not state or state.get('use_id') != event.event_id:
        return
    w.players[owner].character.skill_state.pop(sid, None)
    others = [p for p in _living(w)
              if p not in (owner, state.get('target'))]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('烈刃 requires another living character')
    w.damage(owner, target, 1, skill=sid)


def juxiang_gain(rt, w, ctx, sid, effect):
    """巨象：其他角色使用的【南蛮入侵】结算结束后，你获得之。"""
    owner = ctx['owner']
    event = ctx['event']
    if event.source == owner:
        return
    cards = [u for u in ((event.card,) if event.card else
                        tuple(event.payload.get('subcards') or []))
             if u in w.cards and w.locate(u)[0] != 'OUT_OF_GAME'
             and w.effective(u, 'name', owner) == '南蛮入侵']
    if cards:
        w.move_cards(cards, 'HAND', owner, reason='juxiang',
                     actor=owner, source_skill=sid)


def juxiang_give(rt, w, ctx, sid, effect):
    """巨象：结束阶段若本回合未使用过【南蛮入侵】，从牌堆或弃牌堆
    取一张【南蛮入侵】交给一名角色。"""
    owner = ctx['owner']
    if used_name_this_turn(w, owner, '南蛮入侵'):
        return
    card = next((u for u in (w.zones[('DRAW_PILE', None, None)]
                             + w.zones[('DISCARD_PILE', None, None)])
                 if w.effective(u, 'name', owner) == '南蛮入侵'), None)
    if card is None:
        return
    living = _living(w)
    if not living:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=living)
    if target not in living:
        raise RuleError('巨象 requires a living character')
    w.move_cards([card], 'HAND', target, reason='juxiang',
                 actor=owner, source_skill=sid)


TRICK_NAMES = ['无中生有', '决斗', '过河拆桥', '顺手牵羊', '南蛮入侵', '万箭齐发']
VOLLEY_NAMES = ('南蛮入侵', '万箭齐发', '桃园结义', '五谷丰登')


def virtual_use(w, ctx, sid, owner, name, category='锦囊牌'):
    """按牌名生成声明式虚拟牌并完成一次合法使用（无距离限制）。"""
    virtual = w.virtual_card(name, [])
    virtual.update(source_skill=sid, category=category,
                   rank_verification='pending')
    if name in VOLLEY_NAMES:
        targets = []
    elif name == '无中生有':
        targets = [owner]
    else:
        candidates = [p for p in _living(w) if p != owner]
        if name == '过河拆桥':
            candidates = [p for p in candidates
                          if w.cards_in_zones(p, ['HAND', 'EQUIPMENT', 'JUDGE'])]
        elif name in ('顺手牵羊', '兵粮寸断'):
            candidates = [p for p in candidates
                          if w.cards_in_zones(p, ['HAND', 'EQUIPMENT', 'JUDGE'])
                          and w.distance(owner, p) <= 1]
        elif name == '乐不思蜀':
            candidates = [p for p in candidates
                          if not any(w.effective(u, 'name', owner) == '乐不思蜀'
                                     for u in w.cards_in_zones(p, ['JUDGE']))]
        if not candidates:
            return False
        target = choose(w, ctx, sid, 'select_player', candidates=candidates)
        if target not in candidates:
            raise RuleError('虚拟牌目标不在合法候选中')
        targets = [target]
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {
        'owner': owner, 'skill_id': sid, 'name': name,
        'authorized_stage': 'SKILL_REQUEST',
        'ignore_limit': True, 'ignore_distance': True}
    try:
        w.use_card(owner, virtual, targets)
    finally:
        w._active_skill_use_permission = previous
    return True


def tiandu(rt, w, ctx, sid, effect):
    """天妒：转换技。阳：弃两张牌并视为使用一张普通锦囊牌；
    阴：判定后获得判定牌，若花色与本局弃置过的花色相同则受到1点无来源伤害。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    current = state.get('next', 'yang')
    state['next'] = 'yin' if current == 'yang' else 'yang'
    if current == 'yang':
        pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
        if len(pool) < 2:
            return
        answer = choose(w, ctx, sid, 'select_cards', candidates=pool,
                        min=2, max=2)
        picked = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(picked, list) or len(picked) != 2 \
                or not set(picked) <= set(pool):
            raise RuleError('天妒 requires discarding two cards')
        suits = state.setdefault('suits', [])
        for uid in picked:
            suit = w.effective(uid, 'suit', owner)
            if suit and suit not in suits:
                suits.append(suit)
        w.move_cards(picked, 'DISCARD_PILE', None, reason='discard',
                     actor=owner, source_skill=sid)
        answer = choose(w, ctx, sid, 'choose_mode',
                        options=[{'name': name} for name in TRICK_NAMES])
        name = answer.get('name') if isinstance(answer, dict) else None
        if name not in TRICK_NAMES:
            raise RuleError('天妒 requires a declared ordinary trick')
        virtual_use(w, ctx, sid, owner, name)
        return
    result = w.judge(owner, retain=True,
                     purpose={'kind': 'tiandu', 'source_skill': sid})
    card = result.get('card')
    if card and w.locate(card)[0] == 'PROCESSING':
        w.move_cards([card], 'HAND', owner, reason='tiandu',
                     actor=owner, source_skill=sid)
    if result.get('suit') in (state.get('suits') or []):
        w.damage(None, owner, 1, skill=sid)


def yiji(rt, w, ctx, sid, effect):
    """遗计：受到伤害后摸两张牌，可将至多两张手牌交给其他角色。"""
    owner = ctx['owner']
    w.draw(owner, 2, reason='yiji')
    hand = list(w.cards_in(owner, '手牌'))
    others = [p for p in _living(w) if p != owner]
    if not hand or not others:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'give'}, {'mode': 'keep'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'give':
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('遗计 requires another living character')
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=0, max=min(2, len(hand)))
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or not set(picked) <= set(hand):
        raise RuleError('遗计 requires a subset of hand cards')
    if picked:
        w.move_cards(picked, 'HAND', target, reason='yiji',
                     actor=owner, source_skill=sid)


def yiji_dying(rt, w, ctx, sid, effect):
    """遗计：每轮首次进入濒死时摸一张牌，可将此牌交给一名其他角色。"""
    owner = ctx['owner']
    alive = _living(w)
    others = [p for p in alive if p != owner]
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    state['dying_round'] = _round_number(w)
    w.draw(owner, 1, reason='yiji_dying')
    hand = list(w.cards_in(owner, '手牌'))
    if not hand or not others:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'give'}, {'mode': 'keep'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'give':
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('遗计 requires another living character')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand,
                 target=owner)
    if uid not in hand:
        raise RuleError('遗计 requires one hand card')
    w.move_cards([uid], 'HAND', target, reason='yiji_dying',
                 actor=owner, source_skill=sid)


def jizhi_trick(rt, w, ctx, sid, effect):
    """集智：使用锦囊牌时摸一张牌，本回合这些牌不计入手牌上限。"""
    owner = ctx['owner']
    before = set(w.cards_in(owner, '手牌'))
    w.draw(owner, 1, reason='jizhi')
    gained = [u for u in w.cards_in(owner, '手牌') if u not in before]
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['cards'] = []
    state['cards'] = list(state.get('cards') or []) + gained


def jizhi_exempt(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('turn') != w.turn_state['number']:
        return []
    return [u for u in (state.get('cards') or [])
            if w.locate(u)[0] == 'HAND']


def qicai_equip(rt, w, ctx, sid, effect):
    """奇才：将手牌或弃牌堆中的一张装备牌置入一名角色的装备区，
    然后其获得三枚“奇”标记。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        raise RuleError('奇才 requires a living target')
    hand = [u for u in w.cards_in(owner, '手牌')
            if w.effective(u, 'category', owner) in ('武器', '防具')
            or w.effective(u, 'category', owner).startswith('坐骑')]
    pile = [u for u in w.zones[('DISCARD_PILE', None, None)]
            if w.effective(u, 'category', owner) in ('武器', '防具')
            or w.effective(u, 'category', owner).startswith('坐骑')]
    candidates = hand + pile
    if not candidates:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=candidates,
                 target=target)
    if uid not in candidates:
        raise RuleError('奇才 requires an equipment card')
    if uid in pile or target != owner:
        # 弃牌堆的牌，或目标不是自己时，先置入目标手牌再装备。
        w.move_cards([uid], 'HAND', target, reason='qicai',
                     actor=owner, source_skill=sid)
    w.equip(target, uid)
    resource_add(w, target, '奇', 3, sid)


def qicai_catch(rt, w, ctx, sid, effect):
    """奇才：有“奇”标记的角色获得普通锦囊牌时交给你，标记减一。"""
    owner = ctx['owner']
    event = ctx['event']
    giver = event.target
    if not giver or giver == owner or giver not in w.players:
        return
    if w.players[giver].character.marks.get('奇', 0) <= 0:
        return
    destination = event.payload.get('to') or ()
    if not destination or destination[0] != 'HAND':
        return
    cards = [u for u in (event.payload.get('cards') or [])
             if u in w.cards and w.locate(u)[0] == 'HAND'
             and w.effective(u, 'category', giver) == '锦囊牌'
             and w.effective(u, 'name', giver) not in (
                 '乐不思蜀', '兵粮寸断', '闪电')]
    if not cards:
        return
    uid = cards[0]
    w.move_cards([uid], 'HAND', owner, reason='qicai',
                 actor=owner, source_skill=sid)
    resource_add(w, giver, '奇', -1, sid)


def kurou(rt, w, ctx, sid, effect):
    """苦肉：交给其他角色一张牌，然后失去1点体力（桃/酒则2点），
    每失去1点体力获得2点护甲。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    hand = list(w.cards_in(owner, '手牌'))
    if target not in w.players or not w.players[target].alive \
            or target == owner or not hand:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand,
                 target=owner)
    if uid not in hand:
        raise RuleError('苦肉 requires one hand card')
    name = w.effective(uid, 'name', owner)
    w.move_cards([uid], 'HAND', target, reason='kurou',
                 actor=owner, source_skill=sid)
    w.lose_hp(owner, 2 if name in ('桃', '酒') else 1, source=owner)


def kurou_armor(rt, w, ctx, sid, effect):
    """苦肉：每失去1点体力后获得2点护甲。"""
    event = ctx['event']
    if event.target != ctx['owner']:
        return
    amount = event.payload.get('amount', 0)
    if amount > 0:
        w.players[ctx['owner']].armor += amount * 2


def zhaxiang_count(w, owner, sid):
    """诈降：X为已损失体力值（仅在自己的回合内有效）。"""
    if w.turn_state.get('actor') != owner:
        return 0
    player = w.players[owner]
    return max(0, player.max_hp - player.hp)


def zhaxiang_draw(rt, w, ctx, sid, effect):
    """诈降：摸牌阶段多摸X张牌。"""
    owner = ctx['owner']
    extra = zhaxiang_count(w, owner, sid)
    if extra:
        ctx['event'].payload['count'] = ctx['event'].payload.get('count', 0) + extra


def gongqi_discard(rt, w, ctx, sid, effect):
    """弓骑：摸一张牌，然后可以弃置一张牌；若如此做，记录其颜色。"""
    owner = ctx['owner']
    w.draw(owner, 1, reason='gongqi')
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'discard'}, {'mode': 'skip'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'discard':
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool, target=owner)
    if uid not in pool:
        raise RuleError('弓骑 requires one card')
    color = w.effective(uid, 'color', owner)
    w.move_cards([uid], 'DISCARD_PILE', None, reason='discard',
                 actor=owner, source_skill=sid)
    w.players[owner].character.skill_state[sid] = {
        'color': color, 'phase': w.phase_state['number']}


def gongqi_active(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid) or {}
    return state.get('phase') == w.phase_state['number'] and bool(state.get('color'))


def jiefan(rt, w, ctx, sid, effect):
    """解烦：指定一名角色并选择一项；背水则此技能失效直至你造成伤害，
    并依次执行其余选项。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        raise RuleError('解烦 requires a living target')
    attackers = [p for p in _living(w)
                 if p != target and w.distance(p, target) <= w.attack_range(p)]
    discardable = any(w.cards_in_zones(p, ['HAND', 'EQUIPMENT'])
                      for p in attackers)
    options = []
    if discardable:
        options.append({'mode': 'discard'})
    if attackers:
        options.append({'mode': 'draw'})
    options.append({'mode': 'beishui'})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in ('discard', 'draw', 'beishui'):
        raise RuleError('解烦 requires a declared option')
    if mode == 'beishui':
        if sid not in w.players[owner].character.disabled_skills:
            w.players[owner].character.disabled_skills.append(sid)
        for step in ('discard', 'draw'):
            if step == 'discard' and discardable:
                _jiefan_discard(w, ctx, sid, owner, attackers)
            elif step == 'draw' and attackers:
                w.draw(target, len(attackers), reason='jiefan')
        return
    if mode == 'discard':
        _jiefan_discard(w, ctx, sid, owner, attackers)
    else:
        w.draw(target, len(attackers), reason='jiefan')


def _jiefan_discard(w, ctx, sid, owner, attackers):
    for pid in attackers:
        pool = w.cards_in_zones(pid, ['HAND', 'EQUIPMENT'])
        if not pool:
            continue
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool,
                     target=pid)
        if uid not in pool:
            raise RuleError('解烦 requires one card per attacker')
        w.move_cards([uid], 'DISCARD_PILE', None, reason='discard',
                     actor=owner, source_skill=sid)


def jiefan_restore(rt, w, ctx, sid, effect):
    """解烦（背水）：造成伤害后恢复此技能。"""
    owner = ctx['owner']
    if ctx['event'].source != owner:
        return
    if sid in w.players[owner].character.disabled_skills:
        w.players[owner].character.disabled_skills.remove(sid)


DAMAGE_CARD_NAMES = ['杀', '火杀', '雷杀', '决斗', '南蛮入侵', '万箭齐发']
LUOSHEN_KEY = '#luoshen'


def _virtual_targets(w, owner, name):
    """按牌名返回合法目标；None 表示不需要逐一选择目标（群体锦囊）。"""
    if name in VOLLEY_NAMES:
        return None
    if name == '无中生有':
        return [owner]
    candidates = [p for p in _living(w) if p != owner]
    if name == '过河拆桥':
        return [p for p in candidates
                if w.cards_in_zones(p, ['HAND', 'EQUIPMENT', 'JUDGE'])]
    if name in ('顺手牵羊', '兵粮寸断'):
        return [p for p in candidates
                if w.cards_in_zones(p, ['HAND', 'EQUIPMENT', 'JUDGE'])
                and w.distance(owner, p) <= 1]
    if name == '乐不思蜀':
        return [p for p in candidates
                if not any(w.effective(u, 'name', owner) == '乐不思蜀'
                           for u in w.cards_in_zones(p, ['JUDGE']))]
    return candidates


def _red_usable(w, owner, uid):
    if not w.card_operation_allowed(owner, w.card_view(uid, owner), 'USE', uid=uid):
        return False
    name = w.effective(uid, 'name', owner)
    if name in SLASH:
        return any(p != owner and w.players[p].alive
                   and w.slash_reach_ok(owner, p) for p in w.players)
    if name == '桃':
        return w.players[owner].hp < w.players[owner].max_hp
    if name == '酒':
        return w.usage_counter.get(
            (owner, 'wine', 'turn', w.turn_state['number']), 0) < 1
    if name in TRICK_NAMES:
        candidates = _virtual_targets(w, owner, name)
        return candidates is None or bool(candidates)
    return False


def _use_red_card(w, ctx, sid, owner, uid):
    name = w.effective(uid, 'name', owner)
    if name in SLASH:
        candidates = [p for p in _living(w)
                      if p != owner and w.slash_reach_ok(owner, p)]
        if not candidates:
            return False
        target = choose(w, ctx, sid, 'select_player', candidates=candidates)
        if target not in candidates:
            raise RuleError('洛神 requires a legal slash target')
        targets = [target]
    elif name in ('桃', '酒'):
        targets = [owner]
    else:
        candidates = _virtual_targets(w, owner, name)
        if candidates is None:
            targets = []
        elif candidates == [owner]:
            targets = [owner]
        else:
            if not candidates:
                return False
            target = choose(w, ctx, sid, 'select_player', candidates=candidates)
            if target not in candidates:
                raise RuleError('洛神 requires a legal card target')
            targets = [target]
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {
        'owner': owner, 'skill_id': sid, 'uid': uid, 'name': name,
        'authorized_stage': 'SKILL_REQUEST', 'ignore_limit': True,
        'ignore_distance': True, 'allowed_material_zones': ['HAND']}
    try:
        w.use_card(owner, uid, targets)
    finally:
        w._active_skill_use_permission = previous
    return True


def luoshen(rt, w, ctx, sid, effect):
    """洛神：自一名角色开始X名其他角色各展示一张手牌；获得黑色，
    可使用其中一张红色，然后弃置剩余展示牌。"""
    owner = ctx['owner']
    others = [p for p in _living(w) if p != owner]
    if not others:
        return
    start = choose(w, ctx, sid, 'select_player', candidates=others)
    if start not in others:
        raise RuleError('洛神 requires a starting character')
    count = (len(_living(w)) + 1) // 2
    order = w.seat_order
    index = order.index(start)
    picked = []
    for step in range(len(order)):
        pid = order[(index + step) % len(order)]
        if pid == owner or not w.players[pid].alive:
            continue
        if len(picked) >= count:
            break
        picked.append(pid)
    revealed = []
    for pid in picked:
        hand = list(w.cards_in(pid, '手牌'))
        if not hand:
            continue
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=pid,
                     target=pid, candidates=hand)
        if uid not in hand:
            raise RuleError('洛神 reveal must belong to the hand owner')
        revealed.append(uid)
    if not revealed:
        return
    reveal = w._new('CARD_REVEAL', source=owner,
                    payload={'cards': list(revealed),
                             'visible_to': list(w.players)}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    black = [u for u in revealed if w.effective(u, 'color', owner) == 'black']
    red = [u for u in revealed if w.effective(u, 'color', owner) == 'red']
    if black:
        w.move_cards(black, 'HAND', owner, reason='luoshen',
                     actor=owner, source_skill=sid)
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['exempt'] = []
    state['exempt'] = list(state.get('exempt') or []) + black
    if not red:
        return
    w.move_cards(red, 'HAND', owner, reason='luoshen',
                 actor=owner, source_skill=sid)
    usable = [u for u in red if _red_usable(w, owner, u)]
    if usable:
        answer = choose(w, ctx, sid, 'choose_mode',
                        options=[{'mode': 'use'}, {'mode': 'skip'}])
        if (answer.get('mode') if isinstance(answer, dict) else None) == 'use':
            uid = choose(w, ctx, sid, 'select_skill_card',
                         candidates=usable, target=owner)
            if uid not in usable:
                raise RuleError('洛神 requires a usable red card')
            state['pending_red'] = [u for u in red if u != uid]
            if _use_red_card(w, ctx, sid, owner, uid):
                return
    w.move_cards(red, 'DISCARD_PILE', None, reason='discard',
                 actor=owner, source_skill=sid)


def luoshen_continue(rt, w, ctx, sid, effect):
    """洛神：使用的红色牌结算结束后弃置剩余展示牌。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid) or {}
    pending = state.get('pending_red')
    if not pending:
        return
    state.pop('pending_red', None)
    cards = [u for u in pending if w.locate(u)[0] == 'HAND']
    if cards:
        w.move_cards(cards, 'DISCARD_PILE', None, reason='discard',
                     actor=owner, source_skill=sid)


def luoshen_exempt(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('turn') != w.turn_state['number']:
        return []
    return [u for u in (state.get('exempt') or [])
            if w.locate(u)[0] == 'HAND']


def qingguo_block(rt, w, ctx, sid, effect):
    """倾国：令本回合攻击范围内包含你的角色不能使用本回合获得的非伤害牌。"""
    owner = ctx['owner']
    source = ctx['event'].source
    if not source or source == owner or source not in w.players:
        return
    w.add_modifier(property='gained_this_turn_use_prohibited',
                   value={'except_names': list(DAMAGE_CARD_NAMES)},
                   player=source, expires='TURN_END', source_skill=sid)


def qingguo_lift(rt, w, ctx, sid, effect):
    """倾国：其使用伤害牌指定你为目标后，解除限制。"""
    owner = ctx['owner']
    event = ctx['event']
    if event.target != owner:
        return
    w.remove_modifier('gained_this_turn_use_prohibited',
                      player=event.source, source_skill=sid)


def longdan_draw(rt, w, ctx, sid, effect):
    """龙胆：以此法转化使用/打出后摸一张牌（一级还需本回合未造成伤害）。"""
    owner = ctx['owner']
    view = ctx['event'].payload.get('card_view') or {}
    if view.get('source_skill') != sid:
        return
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('awakened') or damage_dealt_this_turn(w, owner) == 0:
        w.draw(owner, 1, reason='longdan')


def awaken_longdan(rt, w, ctx, sid, effect):
    """积著：将龙胆由一级升为二级。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault(
        'limited.zhaoyun.longdan', {})
    state['awakened'] = True


def liegong_record(rt, w, ctx, sid, effect):
    """烈弓：记录使用/打出/成为目标牌的花色。"""
    owner = ctx['owner']
    view = ctx['event'].payload.get('card_view') or {}
    suit = view.get('suit')
    if not suit:
        return
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    suits = state.setdefault('suits', [])
    if suit not in suits:
        suits.append(suit)


def liegong_suits(w, owner, sid):
    return list((w.players[owner].character.skill_state.get(sid) or {}).get('suits') or [])


def liegong_reveal(rt, w, ctx, sid, effect):
    """烈弓：展示牌堆顶X张（X=记录花色数-1），同花色每张令此杀伤害+1，
    且目标不能用记录花色的牌响应；此杀结算结束后清除记录。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if target == owner or target not in w.players:
        return
    use = _use_event(w, ctx)
    if use is None or (use.payload.get('targets') or []) != [target]:
        return
    suits = liegong_suits(w, owner, sid)
    amount = len(suits) - 1
    if amount <= 0:
        return
    revealed = w.take_top_cards(amount)
    if not revealed:
        return
    reveal = w._new('CARD_REVEAL', source=owner,
                    payload={'cards': list(revealed),
                             'visible_to': list(w.players)}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    bonus = sum(1 for uid in revealed
                if w.effective(uid, 'suit', owner) in suits)
    if bonus:
        use.payload['liegong_bonus'] = use.payload.get('liegong_bonus', 0) + bonus
        use.payload['response_suit_ban'] = {'target': target,
                                            'suits': list(suits)}
    w.move_cards(list(revealed), 'DISCARD_PILE', None, reason='liegong',
                 actor=owner, source_skill=sid)
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    state['clear_use'] = use.event_id


def liegong_clear(rt, w, ctx, sid, effect):
    """烈弓：展示结算的杀结束后清除记录的花色。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if not state or state.get('clear_use') != event.event_id:
        return
    state.pop('clear_use', None)
    state['suits'] = []


def liegong_active(rt, w, ctx, sid, effect):
    """烈弓：将记录花色的所有手牌当作一张无次数限制的杀使用。"""
    owner = ctx['owner']
    suits = liegong_suits(w, owner, sid)
    if not suits:
        return
    cards = [u for u in w.cards_in(owner, '手牌')
             if w.effective(u, 'suit', owner) in suits]
    if not cards:
        return
    candidates = [p for p in _living(w)
                  if p != owner and w.slash_reach_ok(owner, p)]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('烈弓 requires a legal slash target')
    virtual = w.virtual_card('杀', list(cards))
    virtual.update(source_skill=sid, category='基本牌',
                   rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {
        'owner': owner, 'skill_id': sid, 'name': '杀',
        'authorized_stage': 'SKILL_REQUEST', 'ignore_limit': True,
        'allowed_material_zones': ['HAND']}
    try:
        use_id = w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    state['active_use'] = use_id


def liegong_active_draw(rt, w, ctx, sid, effect):
    """烈弓：使用记录花色的杀后摸等同于其造成伤害值的牌（至多4）。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if not state or state.get('active_use') != event.event_id:
        return
    state.pop('active_use', None)
    start = next((index for index, item in enumerate(w.events)
                  if item.event_id == event.event_id), 0)
    total = 0
    for item in w.events[start:]:
        if item.event_type == 'DAMAGE' and item.source == owner:
            total += item.payload.get('final_amount', 0)
    total = min(4, total)
    if total > 0:
        w.draw(owner, total, reason='liegong')


def huoji_convert(rt, w, ctx, sid, effect):
    """火计：你造成的非属性伤害改为火焰伤害。"""
    owner = ctx['owner']
    event = ctx['event']
    if event.source != owner:
        return
    if event.payload.get('nature') in ('FIRE', 'THUNDER'):
        return
    event.payload['nature'] = 'FIRE'


def huoji_damage(rt, w, ctx, sid, effect):
    """火计：出牌阶段限一次，对一名其他角色造成1点伤害。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('火计 requires a living other target')
    w.damage(owner, target, 1, skill=sid)


def huoji_fire_total(w, owner):
    return sum(item.payload.get('final_amount', 0)
               for item in w.events
               if item.event_type == 'DAMAGE' and item.source == owner
               and item.target != owner
               and item.payload.get('nature') == 'FIRE')


def huoji_success_ready(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('mission'):
        return False
    return huoji_fire_total(w, owner) >= len(w.initial_templates)


def huoji_success(rt, w, ctx, sid, effect):
    """火计使命成功：失去火计与看破，获得观星与空城。"""
    owner = ctx['owner']
    template = w.templates[w.players[owner].character.template_id]
    by_name = {skill['name']: skill['skill_id'] for skill in template['skills']}
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('mission'):
        return
    state['mission'] = 'success'
    disabled = w.players[owner].character.disabled_skills
    for name in ('火计', '看破'):
        skill_id = by_name.get(name)
        if skill_id and skill_id not in disabled:
            disabled.append(skill_id)
    for name in ('观星', '空城'):
        skill_id = by_name.get(name)
        if skill_id:
            w.acquire_skill(owner, w.players[owner].character.template_id, skill_id)


def huoji_fail(rt, w, ctx, sid, effect):
    """火计使命失败：进入濒死时失去火计与看破。"""
    owner = ctx['owner']
    template = w.templates[w.players[owner].character.template_id]
    by_name = {skill['name']: skill['skill_id'] for skill in template['skills']}
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('mission'):
        return
    state['mission'] = 'fail'
    disabled = w.players[owner].character.disabled_skills
    for name in ('火计', '看破'):
        skill_id = by_name.get(name)
        if skill_id and skill_id not in disabled:
            disabled.append(skill_id)


def _kanpo_state(w, owner, sid):
    return w.players[owner].character.skill_state.setdefault(sid, {})


def kanpo_round_ready(w, owner, sid):
    state = _kanpo_state(w, owner, sid)
    return state.get('round') != _round_number(w)


def kanpo_record(rt, w, ctx, sid, effect):
    """看破：每轮开始记录至多两个牌名（不可与上次相同，每局最多四个）。"""
    owner = ctx['owner']
    state = _kanpo_state(w, owner, sid)
    state['round'] = _round_number(w)
    state['names'] = []
    last = list(state.get('last') or [])
    total = list(state.get('total') or [])
    if len(total) >= 4:
        return
    pool = sorted({card.printed_name for card in w.cards.values()}
                  - set(last) - set(total))
    picks = []
    for _ in range(2):
        if len(total) + len(picks) >= 4:
            break
        options = [{'name': name} for name in pool if name not in picks]
        options.append({'name': None})
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        name = answer.get('name') if isinstance(answer, dict) else None
        if name is None:
            break
        if name not in pool or name in picks:
            raise RuleError('看破 requires an unrecorded card name')
        picks.append(name)
    state['names'] = picks
    state['last'] = picks
    for name in picks:
        if name not in total:
            total.append(name)
    state['total'] = total


def kanpo_has_name(w, owner, sid, name):
    return name in (_kanpo_state(w, owner, sid).get('names') or [])


def kanpo_negate(rt, w, ctx, sid, effect):
    """看破：移除一个记录牌名，令此牌无效并摸两张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    name = (event.payload.get('card_view') or {}).get('name')
    state = _kanpo_state(w, owner, sid)
    names = state.get('names') or []
    if name not in names:
        return
    names.remove(name)
    state['names'] = names
    event.cancelled = True
    w.draw(owner, 2, reason='kanpo')


def guanxing_count(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid) or {}
    return max(1, 7 + int(state.get('adjust') or 0))


def guanxing2(rt, w, ctx, sid, effect):
    """观星：观看牌堆顶X张，使用其中一张或任意顺序放回顶/底。"""
    owner = ctx['owner']
    count = guanxing_count(w, owner, sid)
    pile = w.zones[('DRAW_PILE', None, None)]
    cards = list(pile[:count])
    if not cards:
        return
    view = w._new('PRIVATE_VIEW', source=owner,
                  payload={'cards': list(cards), 'visible_to': [owner]},
                  skill=sid)
    w._stage(view, 'PRIVATE_VIEW')
    w._end(view)
    usable = [u for u in cards if _card_usable(w, owner, u)]
    options = [{'mode': 'arrange'}]
    if usable:
        options.append({'mode': 'use'})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'use':
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=usable,
                     target=owner)
        if uid not in usable:
            raise RuleError('观星 requires a usable viewed card')
        w.move_cards([uid], 'HAND', owner, reason='guanxing',
                     actor=owner, source_skill=sid)
        _use_owned_card(w, ctx, sid, owner, uid)
        return
    if mode != 'arrange':
        raise RuleError('观星 requires a declared option')
    top, bottom = [], []
    for uid in cards:
        answer = choose(w, ctx, sid, 'choose_mode',
                        options=[{'place': 'top'}, {'place': 'bottom'}])
        place = answer.get('place') if isinstance(answer, dict) else None
        if place not in ('top', 'bottom'):
            raise RuleError('观星 requires a top/bottom placement')
        (top if place == 'top' else bottom).append(uid)
    pile[:] = top + [u for u in pile if u not in cards] + bottom


def kongcheng(rt, w, ctx, sid, effect):
    """空城：受到伤害时判定；点数不大于观星数则观星-1且伤害-1，否则伤害+1。"""
    owner = ctx['owner']
    event = ctx['event']
    if event.target != owner:
        return
    template = w.templates[w.players[owner].character.template_id]
    by_name = {skill['name']: skill['skill_id'] for skill in template['skills']}
    guanxing_sid = by_name.get('观星')
    count = guanxing_count(w, owner, guanxing_sid) if guanxing_sid else 7
    result = w.judge(owner, retain=True,
                     purpose={'kind': 'kongcheng', 'source_skill': sid})
    rank = result.get('rank')
    if rank is None:
        rank = w.effective(result.get('card'), 'rank', owner) or 0
    amount = event.payload.get('amount', 1)
    if rank <= count:
        if guanxing_sid:
            state = w.players[owner].character.skill_state.setdefault(
                guanxing_sid, {})
            state['adjust'] = int(state.get('adjust') or 0) - 1
        event.payload['amount'] = max(0, amount - 1)
    else:
        event.payload['amount'] = amount + 1


def _card_usable(w, owner, uid):
    """当前是否可主动使用该牌（用于观星/洛神等技能内的使用选项）。"""
    if not w.card_operation_allowed(owner, w.card_view(uid, owner), 'USE', uid=uid):
        return False
    name = w.effective(uid, 'name', owner)
    category = w.effective(uid, 'category', owner)
    if category in ('武器', '防具') or str(category).startswith('坐骑'):
        return True
    if name in SLASH:
        return any(p != owner and w.players[p].alive
                   and w.slash_reach_ok(owner, p) for p in w.players)
    if name == '桃':
        return w.players[owner].hp < w.players[owner].max_hp
    if name == '酒':
        return w.usage_counter.get(
            (owner, 'wine', 'turn', w.turn_state['number']), 0) < 1
    if name in TRICK_NAMES:
        candidates = _virtual_targets(w, owner, name)
        return candidates is None or bool(candidates)
    return False


def _use_owned_card(w, ctx, sid, owner, uid):
    """技能授权：以 SKILL_REQUEST 权限使用一张已在手中的牌。"""
    name = w.effective(uid, 'name', owner)
    category = w.effective(uid, 'category', owner)
    if category in ('武器', '防具') or str(category).startswith('坐骑'):
        targets = []
    elif name in SLASH:
        candidates = [p for p in _living(w)
                      if p != owner and w.slash_reach_ok(owner, p)]
        if not candidates:
            return False
        target = choose(w, ctx, sid, 'select_player', candidates=candidates)
        if target not in candidates:
            raise RuleError('技能用牌目标不合法')
        targets = [target]
    elif name in ('桃', '酒'):
        targets = [owner]
    else:
        candidates = _virtual_targets(w, owner, name)
        if candidates is None:
            targets = []
        elif candidates == [owner]:
            targets = [owner]
        else:
            if not candidates:
                return False
            target = choose(w, ctx, sid, 'select_player', candidates=candidates)
            if target not in candidates:
                raise RuleError('技能用牌目标不合法')
            targets = [target]
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {
        'owner': owner, 'skill_id': sid, 'uid': uid, 'name': name,
        'authorized_stage': 'SKILL_REQUEST', 'ignore_limit': True,
        'ignore_distance': True, 'allowed_material_zones': ['HAND']}
    try:
        w.use_card(owner, uid, targets)
    finally:
        w._active_skill_use_permission = previous
    return True


EFFECTS = {
    'CONSUME_MARK_OPTIONAL_VIRTUAL': consume_mark_optional_virtual,
    'YAOWU': yaowu,
    'YANGWEI': yangwei, 'YANGWEI_CLEAR': yangwei_clear,
    'YANGWEI_RESTORE': yangwei_restore,
    'LVYU': lvyu, 'LVYU_RELEASE': lvyu_release,
    'KEJI': keji, 'DUOJING': duojing,
    'YINGZI': yingzi, 'FANJIAN': fanjian,
    'GANGLIE': ganglie,
    'QINGJIAN_CATCH': qingjian_catch, 'QINGJIAN_DISTRIBUTE': qingjian_distribute,
    'YANYU_END': yanyu_end, 'QIAOSHI': qiaoshi, 'SHENSU': shensu,
    'SHENSU_CONTINUE': shensu_continue,
    'ZHENGZI': zhengzi,
    'LIANGZHU': liangzhu, 'JIEYIN': jieyin, 'XIAOJI': xiaoji,
    'ZHIHENG': zhiheng, 'TONGYE_GUESS': tongye_guess, 'TONGYE_CHECK': tongye_check,
    'HUOSHOU_SOURCE': huoshou_source, 'HUOSHOU_PLAY': huoshou_play, 'ZAIQI': zaiqi,
    'TUXI': tuxi, 'DENGFENG': dengfeng,
    'PAOXIAO_TARGET': paoxiao_target, 'PAOXIAO_DAMAGE': paoxiao_damage,
    'XIEJI_PICK': xieji_pick, 'XIEJI': xieji, 'XIEJI_CONTINUE': xieji_continue,
    'DUANLIANG': duanliang, 'SHIPO': shipo,
    'BIYUE': biyue, 'LIJIAN': lijian, 'LIJIAN_CONTINUE': lijian_continue,
    'XIANZHEN': xianzhen, 'XIANZHEN_CONTEST': xianzhen_contest, 'TIERQI': tieqi,
    'JINJIU_DAMAGE': jinjiu_damage,
    'LIEYIN': lieyin, 'LIEYIN_DAMAGE': lieyin_damage,
    'JUXIANG_GAIN': juxiang_gain, 'JUXIANG_GIVE': juxiang_give,
    'TIANDU': tiandu, 'YIJI': yiji, 'YIJI_DYING': yiji_dying,
    'JIZHI_TRICK': jizhi_trick, 'QICAI_EQUIP': qicai_equip,
    'QICAI_CATCH': qicai_catch,
    'KUROU': kurou, 'KUROU_ARMOR': kurou_armor,
    'ZHAXIANG_DRAW': zhaxiang_draw,
    'GONGQI_DISCARD': gongqi_discard,
    'JIEFAN': jiefan, 'JIEFAN_RESTORE': jiefan_restore,
    'LUOSHEN': luoshen, 'LUOSHEN_CONTINUE': luoshen_continue,
    'QINGGUO_BLOCK': qingguo_block, 'QINGGUO_LIFT': qingguo_lift,
    'LONGDAN_DRAW': longdan_draw, 'AWAKEN_LONGDAN': awaken_longdan,
    'LIEGONG_RECORD': liegong_record, 'LIEGONG_REVEAL': liegong_reveal,
    'LIEGONG_CLEAR': liegong_clear, 'LIEGONG_ACTIVE': liegong_active,
    'LIEGONG_ACTIVE_DRAW': liegong_active_draw,
    'HUOJI_CONVERT': huoji_convert, 'HUOJI_DAMAGE': huoji_damage,
    'HUOJI_SUCCESS': huoji_success, 'HUOJI_FAIL': huoji_fail,
    'KANPO_RECORD': kanpo_record, 'KANPO_NEGATE': kanpo_negate,
    'GUANXING2': guanxing2, 'KONGCHENG': kongcheng,
}

EXPRESSIONS = {
    'HAS_SKILL': has_skill,
    'ARMOR': lambda w, ctx, args: armor_of(w, args[0]),
    'FIRST_SLASH_DUEL_DAMAGE': lambda w, ctx, args: first_slash_duel_damage(
        w, ctx['event'], args[0]),
    'YANGWEI_ACTIVE': lambda w, ctx, args: w.players[args[0]].character.marks.get(
        YANGWEI_MARK, 0) > 0,
    'YANGWEI_RESTORE_READY': lambda w, ctx, args: yangwei_ready(
        w, args[0], 'limited.huaxiong.yangwei'),
    'LVYU_RELEASE_TARGET': lambda w, ctx, args: (
        ctx['event'].source in w.players
        and (w.players[ctx['event'].source].character.skill_state.get(args[0]) or {}).get(
            'wushuang_until') is not None),
    'KEJI_TAO_BAN': lambda w, ctx, args: {
        'names': ['桃'], 'except_dying': True, 'owner_only': True},
    'KEJI_AVAILABLE': lambda w, ctx, args: keji_available(w, args[0], args[1]),
    'FANJIAN_AVAILABLE': lambda w, ctx, args: fanjian_available(w, args[0], args[1]),
    'GANGLIE_AVAILABLE': lambda w, ctx, args: any(
        item.event_type == 'DAMAGE' and not item.cancelled and item.target == args[0]
        and item.source and item.source != args[0] and item.source in w.players
        and w.players[item.source].alive
        and item.source not in ((w.players[args[0]].character.skill_state.get(args[1]) or {}).get('used') or [])
        for item in w.events),
    'QINGJIAN_READY': lambda w, ctx, args: qingjian_ready(w, ctx['event'], args[0]),
    'YANYU_COUNT': lambda w, ctx, args: w.usage_counter.get(
        (args[0], args[1], 'yanyu', w.phase_state['number']), 0),
    'LIANGZHU_EXEMPT_CARDS': lambda w, ctx, args: (
        (w.players[args[0]].character.skill_state.get(args[1]) or {}).get('exempt', [])
        if (w.players[args[0]].character.skill_state.get(args[1]) or {}).get(
            'exempt_turn') == w.turn_state['number'] else []),
    'TURN_DAMAGE_DEALT_TOTAL': lambda w, ctx, args: damage_dealt_this_turn(w, args[0]),
    'TUXI_READY': lambda w, ctx, args: tuxi_ready(w, ctx['event'], args[0], args[1]),
    'XIEJI_READY': lambda w, ctx, args: xieji_ready(w, args[0], args[1], ctx['event']),
    'XIEJI_HAS_TARGETS': lambda w, ctx, args: bool(xieji_targets(w)),
    'MOUYI_PLANS': lambda w, ctx, args: list(MOUYI_PLANS),
    'XIANZHEN_AGAINST': lambda w, ctx, args: xianzhen_against(
        w, args[0], args[1]),
    'MOU_SINGLE_TARGET': lambda w, ctx, args: (
        len((_use_event(w, ctx).payload.get('targets') or [])
            if _use_event(w, ctx) else []) == 1),
    'JINJIU_TURN_BAN': lambda w, ctx, args: {
        'names': ['酒'], 'other_players_only': True, 'owner_turn_only': True},
    'JINJIU_SELF_BAN': lambda w, ctx, args: {'names': ['酒']},
    'NOT_USED_NAME_THIS_TURN': lambda w, ctx, args: not used_name_this_turn(
        w, args[0], args[1]),
    'JUXIANG_CARD_AVAILABLE': lambda w, ctx, args: any(
        w.effective(u, 'name', args[0]) == '南蛮入侵'
        for u in (w.zones[('DRAW_PILE', None, None)]
                  + w.zones[('DISCARD_PILE', None, None)])),
    'YIJI_DYING_READY': lambda w, ctx, args: (
        (w.players[args[0]].character.skill_state.get(args[1]) or {}).get(
            'dying_round') != _round_number(w)),
    'KUROU_READY': lambda w, ctx, args: bool(w.cards_in(args[0], '手牌'))
        and any(p != args[0] and w.players[p].alive for p in w.players),
    'GONGQI_ACTIVE': lambda w, ctx, args: gongqi_active(w, args[0], args[1]),
    'GONGQI_COLOR': lambda w, ctx, args: (
        (w.players[args[0]].character.skill_state.get(args[1]) or {}).get('color')
        if gongqi_active(w, args[0], args[1]) else None),
    'ZHAXIANG_COUNT': lambda w, ctx, args: zhaxiang_count(w, args[0], args[1]),
    'JIZHI_EXEMPT': lambda w, ctx, args: jizhi_exempt(w, args[0], args[1]),
    'ALWAYS': lambda w, ctx, args: True,
    'LUOSHEN_EXEMPT': lambda w, ctx, args: luoshen_exempt(
        w, args[0], args[1]),
    'LONGDAN_AWAKENED': lambda w, ctx, args: bool(
        (w.players[args[0]].character.skill_state.get(args[1]) or {}).get(
            'awakened')),
    'LONGDAN_OUTPUTS': lambda w, ctx, args: [
        name for name in ('杀', '闪', '桃', '酒')
        if name not in ((w.players[args[0]].character.skill_state.get(
            args[1]) or {}).get('used') or [])],
    'ANY_DYING_THIS_MATCH': lambda w, ctx, args: any(
        item.event_type == 'DYING_ENTER' and not item.cancelled
        for item in w.events),
    'LIEGONG_REVEAL_READY': lambda w, ctx, args: len(
        liegong_suits(w, args[0], args[1])) >= 2,
    'LIEGONG_ACTIVE_READY': lambda w, ctx, args: (
        bool(liegong_suits(w, args[0], args[1]))
        and any(w.effective(u, 'suit', args[0])
                in liegong_suits(w, args[0], args[1])
                for u in w.cards_in(args[0], '手牌'))
        and any(p != args[0] and w.players[p].alive
                and w.slash_reach_ok(args[0], p) for p in w.players)),
    'KANPO_ROUND_READY': lambda w, ctx, args: kanpo_round_ready(
        w, args[0], args[1]),
    'KANPO_HAS_NAME': lambda w, ctx, args: kanpo_has_name(
        w, args[0], args[1], args[2]),
    'HUOJI_SUCCESS_READY': lambda w, ctx, args: huoji_success_ready(
        w, args[0], args[1]),
}
