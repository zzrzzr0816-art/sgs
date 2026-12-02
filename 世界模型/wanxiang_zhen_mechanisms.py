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
    usable = [name for name in names
              if name in BASIC_NAMES and name != '闪']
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
                          and w.distance(owner, pid) <= w.attack_range(owner)
                          and w.target_allowed(owner, pid, virtual)]
            if not candidates:
                return
            pick = choose(w, ctx, sid, 'select_player', candidates=candidates)
            if pick is not None:
                targets = [pick]
        else:
            targets = [owner]
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                          'name': name,
                                          'authorized_stage': 'PHASE_START_FINISH'}
        try:
            try:
                w.use_card(owner, virtual, targets)
            except RuleError:
                return
        finally:
            w._active_skill_use_permission = previous
    elif mode == 2:
        w.draw(owner, 1, reason='zhiyi')
    else:
        raise RuleError('执义 requires mode 1 or mode 2')


def xianfu_choose(rt, w, ctx, sid, node):
    """先辅：游戏开始时选择一名其他角色。"""
    owner = ctx['owner']
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('先辅 requires an enumerated character')
    state = w.players[owner].character.skill_state.setdefault('xianfu', {})
    state['bound'] = target


def xianfu_bound(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('xianfu') or {}
    return state.get('bound') == ctx['event'].target


def xianfu_damage(rt, w, ctx, sid, node):
    """先辅：辅佐角色受到伤害后，若其存活，你受到等量无来源伤害。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('xianfu') or {}
    bound = state.get('bound')
    if bound is None or not w.players[bound].alive:
        return
    if ctx['event'].target != bound:
        return
    x = int(ctx['event'].payload.get('final_amount')
            or ctx['event'].payload.get('amount') or 0)
    if x > 0 and w.players[owner].alive:
        w.damage(None, owner, x, skill=sid)


def xianfu_recover(rt, w, ctx, sid, node):
    """先辅：辅佐角色回复体力后，你回复等量体力。"""
    owner = ctx['owner']
    if not w.players[owner].alive:
        return
    state = w.players[owner].character.skill_state.get('xianfu') or {}
    bound = state.get('bound')
    if bound is None or ctx['event'].target != bound:
        return
    y = int(ctx['event'].payload.get('final_amount')
            or ctx['event'].payload.get('amount') or 0)
    if y > 0 and w.players[owner].alive:
        w.recover(owner, y, source=None)


def chouce(rt, w, ctx, sid, node):
    """筹策：受到伤害后判定；黑色弃一名角色区域内一张牌，红色令一名角色摸牌
    （先辅角色摸2，否则摸1）。"""
    owner = ctx['owner']
    result = w.judge(owner, purpose={'kind': 'skill', 'source_skill': sid})
    color = (result or {}).get('color')
    living = [pid for pid in w.seat_order if w.players[pid].alive]
    if not living:
        return
    if color == 'black':
        target = choose(w, ctx, sid, 'select_player',
                        candidates=[pid for pid in living
                                    if w.cards_in_zones(pid, ['HAND', 'EQUIPMENT', 'JUDGE'])])
        if target is None:
            return
        pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
        if not pool:
            return
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool,
                     target=target)
        if uid not in pool:
            raise RuleError('筹策 requires one card of the chosen character')
        w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard',
                     actor=owner, source_skill=sid)
    else:
        target = choose(w, ctx, sid, 'select_player', candidates=living)
        if target is None:
            return
        state = w.players[owner].character.skill_state.get('xianfu') or {}
        count = 2 if target == state.get('bound') else 1
        w.draw(target, count, reason='chouce')


def tianming(rt, w, ctx, sid, node):
    """天命：成为杀的目标后，可弃两张牌摸两张；体力唯一最大的其他角色也可以如此。"""
    owner = ctx['owner']
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    if len(pool) < 2:
        return
    picked = choose(w, ctx, sid, 'select_cards', candidates=pool, min=2, max=2)
    cards = picked.get('cards') if isinstance(picked, dict) else None
    if not isinstance(cards, list) or len(cards) != 2 or not set(cards) <= set(pool):
        raise RuleError('天命 requires discarding two cards')
    w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)
    w.draw(owner, 2, reason='tianming')
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    hps = {pid: w.players[pid].hp for pid in others}
    if not hps:
        return
    top = max(hps.values())
    if list(hps.values()).count(top) != 1:
        return
    lucky = next(pid for pid, hp in hps.items() if hp == top)
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=lucky,
                    target=lucky, options=[{'mode': 'do'}, {'mode': 'skip'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'do':
        return
    lucky_pool = w.cards_in_zones(lucky, ['HAND', 'EQUIPMENT'])
    if len(lucky_pool) < 2:
        return
    extra = choose(w, ctx, sid, 'select_cards', choice_owner=lucky,
                   target=lucky, candidates=lucky_pool, min=2, max=2)
    extra_cards = extra.get('cards') if isinstance(extra, dict) else None
    if not isinstance(extra_cards, list) or len(extra_cards) != 2             or not set(extra_cards) <= set(lucky_pool):
        raise RuleError('天命 requires the lucky character to discard two cards')
    w.move_cards(extra_cards, Zone.DISCARD_PILE, None, reason='discard',
                 actor=lucky, source_skill=sid)
    w.draw(lucky, 2, reason='tianming')


def mizhao(rt, w, ctx, sid, node):
    """密诏：将所有手牌交给一名其他角色，令其与你选择的另一名其他角色拼点；
    拼点赢的角色视为对没赢的角色使用一张【杀】。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('密诏 requires another living character')
    hand = list(w.cards_in(owner, '手牌'))
    if hand:
        w.move_cards(hand, Zone.HAND, target, reason='mizhao',
                     actor=owner, source_skill=sid)
    others = [pid for pid in w.seat_order
              if pid not in (owner, target) and w.players[pid].alive
              and w.cards_in(pid, '手牌')]
    if not others or not w.cards_in(target, '手牌'):
        return
    rival = choose(w, ctx, sid, 'select_player', candidates=others)
    if rival not in others:
        raise RuleError('密诏 requires an enumerated rival')
    target_card = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                         target=target, candidates=list(w.cards_in(target, '手牌')))
    if target_card not in w.cards_in(target, '手牌'):
        raise RuleError('密诏 requires one hand card of the recipient')
    rival_card = choose(w, ctx, sid, 'select_skill_card', choice_owner=rival,
                        target=rival, candidates=list(w.cards_in(rival, '手牌')))
    if rival_card not in w.cards_in(rival, '手牌'):
        raise RuleError('密诏 requires one hand card of the rival')
    status = w.pindian(target, rival, target_card, rival_card)
    if status == 'WIN':
        winner, loser = target, rival
    elif status == 'LOSE':
        winner, loser = rival, target
    else:
        return
    if not w.players[winner].alive or not w.players[loser].alive:
        return
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, category='基本牌',
                   rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': winner, 'skill_id': sid,
                                      'name': '杀', 'authorized_stage': 'SKILL_REQUEST',
                                      'declared_targets': [loser]}
    try:
        try:
            w.use_card(winner, virtual, [loser])
        except RuleError:
            return
    finally:
        w._active_skill_use_permission = previous


def xianshu(rt, w, ctx, sid, node):
    """下书：将所有手牌交给一名其他角色，然后其亮出任意数量手牌，
    你选择获得亮出的或未亮出的手牌。"""
    owner = ctx['owner']
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('下书 requires an enumerated character')
    hand = list(w.cards_in(owner, '手牌'))
    if hand:
        w.move_cards(hand, Zone.HAND, target, reason='xianshu',
                     actor=owner, source_skill=sid)
    target_hand = list(w.cards_in(target, '手牌'))
    if not target_hand:
        return
    picked = choose(w, ctx, sid, 'select_cards', choice_owner=target,
                    target=target, candidates=target_hand,
                    min=0, max=len(target_hand))
    revealed = picked.get('cards') if isinstance(picked, dict) else None
    if not isinstance(revealed, list) or any(uid not in target_hand
                                             for uid in revealed):
        raise RuleError('下书 requires a revealed subset of the target hand')
    if revealed:
        reveal = w._new('CARD_REVEAL', source=target,
                        payload={'cards': list(revealed),
                                 'visible_to': list(w.players),
                                 'hand_owner': target}, skill=sid)
        w._stage(reveal, 'CARD_REVEALED')
        w._end(reveal)
    options = [{'mode': 1}]
    unrevealed = [uid for uid in target_hand if uid not in revealed]
    if unrevealed:
        options.append({'mode': 2})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    gained = revealed if mode == 1 else unrevealed
    if gained:
        w.move_cards(gained, Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)


def kuanshi_start(rt, w, ctx, sid, node):
    """宽释：选择一名角色，直到你的下回合开始，其非本回合首次伤害被防止。"""
    owner = ctx['owner']
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('宽释 requires a living character')
    state = w.players[owner].character.skill_state.setdefault('kuanshi', {})
    state['ward'] = target
    state['count'] = 0


def kuanshi_ward(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('kuanshi') or {}
    if not state.get('ward'):
        return False
    return state.get('ward') == ctx['event'].target


def kuanshi_prevent(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault('kuanshi', {})
    ward = state.get('ward')
    if ward is None:
        return
    count = int(state.get('count') or 0)
    if count == 0:
        state['count'] = 1
        return
    ctx['event'].cancelled = True
    ctx['event'].payload['final_amount'] = 0


def kuanshi_tick(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('kuanshi')
    if not state:
        return
    actor = w.turn_state.get('actor')
    if actor == owner:
        state.pop('ward', None)
        state['count'] = 0
    elif actor == state.get('ward'):
        state['count'] = 0


HAND_NAMES = {'rock': '石头', 'scissors': '剪刀', 'paper': '布'}
BEATS = {'rock': 'scissors', 'scissors': 'paper', 'paper': 'rock'}


def shouye(rt, w, ctx, sid, node):
    """守邺：成为其他角色使用牌的唯一目标后，与其猜拳；若赢，此牌对你无效，
    且此牌进入弃牌堆时改为由你获得。"""
    owner = ctx['owner']
    event = ctx['event']
    source = getattr(event, 'source', None) or w.turn_state.get('actor')
    if source in (None, owner) or source not in w.players:
        return
    if not w.players[source].alive:
        return
    options = [{'hand': key} for key in HAND_NAMES]
    mine = choose(w, ctx, sid, 'choose_mode', options=options)
    theirs = choose(w, ctx, sid, 'choose_mode', choice_owner=source,
                    target=source, options=options)
    my_hand = mine.get('hand') if isinstance(mine, dict) else None
    their_hand = theirs.get('hand') if isinstance(theirs, dict) else None
    if my_hand not in HAND_NAMES or their_hand not in HAND_NAMES:
        raise RuleError('守邺 requires both players to choose a hand sign')
    if BEATS[my_hand] != their_hand:
        return
    event.payload['effect_nullified'] = True
    use_id = event.payload.get('use_id')
    use_event = next((e for e in w.events if e.event_id == use_id), None)
    cards = []
    if use_event is not None:
        cards = list((use_event.payload or {}).get('subcards') or [])
    state = w.players[owner].character.skill_state.setdefault('shouye', {})
    state['gain'] = cards[0] if cards else None


def shouye_gain(rt, w, ctx, sid, node):
    """守邺：被无效的牌进入弃牌堆时，改为由你获得。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('shouye') or {}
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


def liezhi(rt, w, ctx, sid, node):
    """烈直：准备阶段，可依次令至多两名其他角色各弃置区域内一张牌。"""
    owner = ctx['owner']
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    picked = []
    limit = min(2, len(others))
    while len(picked) < limit:
        pool = [pid for pid in others if pid not in picked
                and w.cards_in_zones(pid, ['HAND', 'EQUIPMENT', 'JUDGE'])]
        if not pool:
            break
        options = [{'target': pid} for pid in pool] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        if target not in pool:
            raise RuleError('烈直 requires an enumerated target')
        cards = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=cards,
                     target=target)
        if uid not in cards:
            raise RuleError('烈直 requires one card of the target')
        w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard',
                     actor=owner, source_skill=sid)
        picked.append(target)


BAOBIAN_GRANTS = {4: ['困奋'], 3: ['挑衅'], 2: ['挑衅', '咆哮'],
                  1: ['挑衅', '咆哮', '神速']}


def _skill_id_by_name(w, owner, name):
    template = w.templates.get(w.players[owner].character.template_id) or {}
    for skill in template.get('skills') or []:
        if skill.get('name') == name:
            return skill.get('skill_id')
    return None


def _revoke_skill(w, owner, skill_id):
    character = w.players[owner].character
    if skill_id in character.acquired_skills:
        character.acquired_skills.remove(skill_id)
    w.standard_runtime.installed.pop((owner, skill_id), None)


def baobian_sync(rt, w, ctx, sid, node):
    """豹变：按体力值同步拥有的子技能。"""
    owner = ctx['owner']
    hp = w.players[owner].hp
    desired = list(BAOBIAN_GRANTS.get(hp, []))
    state = w.players[owner].character.skill_state.setdefault('baobian', {})
    owned = list(state.get('owned') or [])
    for name in owned:
        if name in desired:
            continue
        skill_id = _skill_id_by_name(w, owner, name)
        if skill_id:
            _revoke_skill(w, owner, skill_id)
        owned.remove(name)
    for name in desired:
        if name in owned:
            continue
        skill_id = _skill_id_by_name(w, owner, name)
        if not skill_id:
            continue
        w.acquire_skill(owner, w.players[owner].character.template_id, skill_id)
        owned.append(name)
    state['owned'] = owned


def kunfen(rt, w, ctx, sid, node):
    """困奋：结束阶段，可以失去1点体力然后摸两张牌。"""
    owner = ctx['owner']
    w.lose_hp(owner, 1, source=owner)
    w.draw(owner, 2, reason='kunfen')


def tiaoxin(rt, w, ctx, sid, node):
    """挑衅：令一名其他角色对你使用一张【杀】，否则你弃置其一张牌。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('挑衅 requires another living character')
    slash_limit = w._numeric_rule('slash_limit', 1, target)
    slash_used = w.usage_counter.get(
        (target, 'slash', 'phase', w.phase_state['number']), 0)
    slash_quota_ok = slash_limit is None or slash_used < slash_limit
    reach_ok = (w.players[owner].alive
                and w.distance(target, owner) <= w.attack_range(target))
    slashes = []
    if slash_quota_ok and reach_ok:
        probe = w.virtual_card('杀', [])
        for uid in w.cards_in(target, '手牌'):
            if w.effective(uid, 'name', target) in ('杀', '火杀', '雷杀') \
                    and w.target_allowed(target, owner, probe):
                slashes.append(uid)
    options = [{'mode': 'skip'}]
    if slashes:
        options.insert(0, {'mode': 'slash'})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                    target=target, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'slash' and slashes:
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                     target=target, candidates=slashes)
        if uid not in slashes:
            raise RuleError('挑衅 requires one slash of the target')
        previous = getattr(w, '_active_skill_use_permission', None)
        w._active_skill_use_permission = {'owner': target, 'uid': uid,
                                          'skill_id': sid,
                                          'authorized_stage': 'SKILL_REQUEST'}
        try:
            w.use_card(target, uid, [owner])
        finally:
            w._active_skill_use_permission = previous
        return
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool,
                 target=target)
    if uid not in pool:
        raise RuleError('挑衅 requires one card of the target')
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)


def shensu_slash(rt, w, ctx, sid, node):
    """神速：视为使用一张无视距离和防具的【杀】。"""
    owner = ctx['owner']
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, category='基本牌',
                   rank_verification='pending', distance_unlimited=True,
                   color=None)
    candidates = [pid for pid in w.seat_order
                  if pid != owner and w.players[pid].alive]
    legal = [pid for pid in candidates if w.target_allowed(owner, pid, virtual)]
    if not legal:
        return
    pick = choose(w, ctx, sid, 'select_player', candidates=legal)
    if pick not in legal:
        raise RuleError('神速 requires a legal slash target')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'name': '杀',
                                      'authorized_stage': 'SKILL_REQUEST'}
    try:
        w.use_card(owner, virtual, [pick])
    finally:
        w._active_skill_use_permission = previous


def shensu_stage1(rt, w, ctx, sid, node):
    """神速选项1：跳过判定阶段和摸牌阶段，然后视为使用一张杀。"""
    owner = ctx['owner']
    w.skip_current_phase(owner, skill=sid)
    try:
        w.skip_phase(owner, 'DRAW', skill=sid)
    except Exception:
        pass
    shensu_slash(rt, w, ctx, sid, node)


def shensu_stage2(rt, w, ctx, sid, node):
    """神速选项2：跳过出牌阶段，然后视为使用一张杀。"""
    owner = ctx['owner']
    w.skip_current_phase(owner, skill=sid)
    shensu_slash(rt, w, ctx, sid, node)


EFFECTS = {'YINGJIAN': yingjian, 'SHIXIN_PREVENT': shixin_prevent,
           'TUSE': tuse, 'LIMU': limu, 'ZHIYI_TRACK': zhiyi_track,
           'ZHIYI_FINISH': zhiyi_finish, 'XIANFU_CHOOSE': xianfu_choose,
           'XIANFU_DAMAGE': xianfu_damage, 'XIANFU_RECOVER': xianfu_recover,
           'CHOUCE': chouce, 'TIANMING': tianming, 'MIZHAO': mizhao,
           'XIANSHU': xianshu, 'KUANSHI_START': kuanshi_start,
           'KUANSHI_PREVENT': kuanshi_prevent, 'KUANSHI_TICK': kuanshi_tick,
           'SHOUYE': shouye, 'SHOUYE_GAIN': shouye_gain,
           'LIEZHI': liezhi, 'BAOBIAN_SYNC': baobian_sync,
           'KUNFEN': kunfen, 'TIAOXIN': tiaoxin,
           'SHENSU_STAGE1': shensu_stage1,
           'SHENSU_STAGE2': shensu_stage2}
EXPRESSIONS = {'UNIQUE_MAX_HAND': unique_max_hand,
               'NO_BASIC_HAND': no_basic_hand,
               'LIMU_READY': limu_ready, 'ZHIYI_READY': zhiyi_ready,
               'XIANFU_BOUND': xianfu_bound,
               'KUANSHI_WARD': kuanshi_ward}
