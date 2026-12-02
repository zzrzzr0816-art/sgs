"""极/志系列武将机制（独立模块，按系列归属维护）。"""
from .core import RuleError, Zone
from .advanced_mechanisms import choose

NORMAL_TRICKS = ['过河拆桥', '顺手牵羊', '决斗', '无中生有', '南蛮入侵',
                 '万箭齐发', '桃园结义', '五谷丰登', '借刀杀人', '火攻',
                 '铁索连环', '无懈可击']
TARGETED_TRICKS = {'过河拆桥', '顺手牵羊', '决斗', '借刀杀人', '火攻',
                   '铁索连环'}
SINGLE_TARGET_TRICKS = {'过河拆桥', '顺手牵羊', '决斗', '借刀杀人', '火攻'}


def _weimo_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('weimo', {'cards': []})


def _weimo_cards(w, owner):
    state = _weimo_state(w, owner)
    zones = set(w.cards_in_zones(owner, ['SPECIAL_ZONE']))
    state['cards'] = [uid for uid in state.get('cards', []) if uid in zones]
    return state['cards']


def weimo_arm(rt, w, ctx, sid, node):
    """帷谟：游戏开始时登记待初始化（首回合开始时执行）。"""
    owner = ctx['owner']
    state = _weimo_state(w, owner)
    state['armed'] = True


def weimo_init(rt, w, ctx, sid, node):
    """帷谟：游戏开始时摸游戏人数张牌（至多3），并将等量手牌置于武将牌上。"""
    owner = ctx['owner']
    state = _weimo_state(w, owner)
    if not state.get('armed'):
        return
    state['armed'] = False
    count = min(3, len(w.players))
    w.draw(owner, count, reason='weimo')
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=count, max=count)
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or len(cards) != count             or not set(cards) <= set(hand):
        raise RuleError('帷谟 requires placing cards equal to the drawn count')
    w.move_cards(cards, Zone.SPECIAL_ZONE, owner, reason='weimo',
                 actor=owner, source_skill=sid)
    state = _weimo_state(w, owner)
    state['cards'] = list(cards)
    state['turn_draws'] = 0
    state['round_draws'] = 0
    state['turn'] = w.turn_state['number']
    state['round'] = w.turn_state.get('round_number')
    state['prev_hand'] = len(w.cards_in(owner, '手牌'))
    state['prev_weimo'] = len(cards)


def weimo_watch(rt, w, ctx, sid, node):
    """帷谟：帷谟牌与手牌数量变化后若相等，摸一张（限次）或获得一张帷谟牌。"""
    owner = ctx['owner']
    state = _weimo_state(w, owner)
    if state.get('busy'):
        return
    hand = len(w.cards_in(owner, '手牌'))
    weimo = len(_weimo_cards(w, owner))
    prev_hand = state.get('prev_hand')
    prev_weimo = state.get('prev_weimo')
    if prev_hand == hand and prev_weimo == weimo:
        return
    state['prev_hand'] = hand
    state['prev_weimo'] = weimo
    if hand != weimo or hand == 0 and weimo == 0:
        return
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['turn_draws'] = 0
    if state.get('round') != w.turn_state.get('round_number'):
        state['round'] = w.turn_state.get('round_number')
        state['round_draws'] = 0
    state['busy'] = True
    try:
        if int(state.get('turn_draws') or 0) < 2 and int(state.get('round_draws') or 0) < 4:
            w.draw(owner, 1, reason='weimo')
            state['turn_draws'] = int(state.get('turn_draws') or 0) + 1
            state['round_draws'] = int(state.get('round_draws') or 0) + 1
        if w.turn_state.get('actor') == owner:
            cards = _weimo_cards(w, owner)
            if cards:
                from .standard_runtime import SkillChoiceRequired
                try:
                    answer = choose(w, ctx, sid, 'choose_mode',
                                    options=[{'mode': 'gain'}, {'mode': 'skip'}])
                except SkillChoiceRequired:
                    answer = {'mode': 'skip'}
                if (answer.get('mode') if isinstance(answer, dict) else None) == 'gain':
                    uid = choose(w, ctx, sid, 'select_skill_card',
                                 candidates=cards, target=owner)
                    if uid in cards:
                        w.move_cards([uid], Zone.HAND, owner, reason='weimo_gain',
                                     actor=owner, source_skill=sid)
                        state['cards'].remove(uid)
    finally:
        state['busy'] = False
        state['prev_hand'] = len(w.cards_in(owner, '手牌'))
        state['prev_weimo'] = len(_weimo_cards(w, owner))


def lance(rt, w, ctx, sid, node):
    """览策：将至多两张牌置为帷谟，然后可视为使用一张普通锦囊牌。"""
    owner = ctx['owner']
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=pool,
                    min=0, max=min(2, len(pool)))
    cards = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(cards, list) or not set(cards) <= set(pool):
        raise RuleError('览策 requires a subset of own cards')
    if cards:
        w.move_cards(cards, Zone.SPECIAL_ZONE, owner, reason='lance',
                     actor=owner, source_skill=sid)
        _weimo_state(w, owner)['cards'].extend(cards)
    def borrowed_sword_feasible():
        # 借刀杀人需要“有武器的其他角色 + 其攻击范围内的受害者”。
        for holder in w.seat_order:
            if holder == owner or not w.players[holder].alive:
                continue
            if not w.weapon_name(holder):
                continue
            for victim in w.seat_order:
                if victim in (owner, holder) or not w.players[victim].alive:
                    continue
                if w.distance(holder, victim) <= w.attack_range(holder):
                    return True
        return False

    usable_names = list(NORMAL_TRICKS)
    if '借刀杀人' in usable_names and not borrowed_sword_feasible():
        usable_names.remove('借刀杀人')
    if not usable_names:
        return
    choice = choose(w, ctx, sid, 'choose_mode',
                    options=[{'name': n} for n in usable_names])
    name = choice.get('name') if isinstance(choice, dict) else None
    if name not in usable_names:
        raise RuleError('览策 requires a currently usable trick name')
    if name in SINGLE_TARGET_TRICKS:
        max_targets = 1
    else:
        max_targets = max(1, len(cards))
    targets = []
    if name in TARGETED_TRICKS:
        candidates = [pid for pid in w.seat_order
                      if pid != owner and w.players[pid].alive]
        virtual = w.virtual_card(name, [])
        candidates = [pid for pid in candidates
                      if w.target_allowed(owner, pid, virtual)]
        while len(targets) < max_targets and candidates:
            pool = [pid for pid in candidates if pid not in targets]
            if not pool:
                break
            options = [{'target': pid} for pid in pool] + [{'target': None}]
            picked = choose(w, ctx, sid, 'choose_mode', options=options)
            target = picked.get('target') if isinstance(picked, dict) else None
            if target is None:
                break
            targets.append(target)
    virtual = w.virtual_card(name, [])
    virtual.update(source_skill=sid, category='锦囊牌',
                   rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'name': name,
                                      'authorized_stage': 'SKILL_REQUEST'}
    try:
        try:
            w.use_card(owner, virtual, targets)
        except RuleError:
            return
    finally:
        w._active_skill_use_permission = previous


def _zhangchunhua_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('zhangchunhua', {})


def juejue_watch(rt, w, ctx, sid, node):
    """绝决：记录本回合是否曾失去所有手牌。"""
    owner = ctx['owner']
    event = ctx['event']
    payload = event.payload or {}
    origin = payload.get('from') or {}
    touched = any(len(info) > 1 and info[1] == owner
                  for info in origin.values()
                  if isinstance(info, (list, tuple)))
    if not touched:
        return
    if w.cards_in(owner, '手牌'):
        return
    state = _zhangchunhua_state(w, owner)
    state['emptied_turn'] = w.turn_state['number']


def juejue_resolve(rt, w, ctx, sid, node):
    """绝决：任意角色回合结束时，若你本回合失去过所有手牌，令一名角色失去1点体力。"""
    owner = ctx['owner']
    if not w.players[owner].alive:
        return
    state = _zhangchunhua_state(w, owner)
    if state.get('emptied_turn') != w.turn_state['number']:
        return
    state['emptied_turn'] = None
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('绝决 requires a living character')
    w.lose_hp(target, 1, source=owner)


def qingshi_ready(w, ctx, args):
    owner = ctx['owner']
    event = ctx['event']
    use_id = (event.payload or {}).get('use_id')
    use_event = next((e for e in w.events if e.event_id == use_id), None)
    if use_event is None:
        return False
    targets = use_event.payload.get('targets') or []
    if len(targets) != 1:
        return False
    source = use_event.source
    target = targets[0]
    if source == owner and target != owner:
        return True
    if target == owner and source != owner:
        return True
    return False


def qingshi(rt, w, ctx, sid, node):
    """情逝：弃置你与其各X张牌（不足全弃）；若此牌造成伤害，你摸X张。"""
    owner = ctx['owner']
    event = ctx['event']
    use_id = (event.payload or {}).get('use_id')
    use_event = next((e for e in w.events if e.event_id == use_id), None)
    if use_event is None:
        return
    targets = use_event.payload.get('targets') or []
    if len(targets) != 1:
        return
    other = targets[0] if use_event.source == owner else use_event.source
    if other == owner or other not in w.players:
        return
    x = max(1, w.players[owner].max_hp - w.players[owner].hp)
    for pid in (owner, other):
        pool = w.cards_in_zones(pid, ['HAND', 'EQUIPMENT'])
        count = min(x, len(pool))
        if count <= 0:
            continue
        answer = choose(w, ctx, sid, 'select_cards', choice_owner=pid,
                        target=pid, candidates=pool, min=count, max=count)
        cards = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(cards, list) or len(cards) != count                 or not set(cards) <= set(pool):
            raise RuleError('情逝 requires discarding the allotted cards')
        w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                     actor=owner, source_skill=sid)
    state = _zhangchunhua_state(w, owner)
    state['pending_use'] = use_id
    state['pending_x'] = x


def qingshi_draw(rt, w, ctx, sid, node):
    """情逝：该牌造成伤害后，你摸X张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    state = _zhangchunhua_state(w, owner)
    use_id = state.get('pending_use')
    if not use_id:
        return
    if (event.payload or {}).get('card_use') != use_id:
        return
    x = int(state.get('pending_x') or 0)
    state['pending_use'] = None
    state['pending_x'] = 0
    if x > 0 and w.players[owner].alive:
        w.draw(owner, x, reason='qingshi')


def qingjue(rt, w, ctx, sid, node):
    """清绝：濒死时回复体力至1点，并跳过下个摸牌阶段。"""
    owner = ctx['owner']
    player = w.players[owner]
    if player.hp < 1:
        w.recover(owner, 1 - player.hp, source=owner)
    state = _zhangchunhua_state(w, owner)
    state['skip_draw'] = True


def qingjue_skip(rt, w, ctx, sid, node):
    """清绝：跳过下个摸牌阶段。"""
    owner = ctx['owner']
    state = _zhangchunhua_state(w, owner)
    if not state.get('skip_draw'):
        return
    state['skip_draw'] = False
    w.skip_current_phase(owner, skill=sid)


def _xinxianying_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('xinxianying', {})


def yanzheng(rt, w, ctx, sid, node):
    """言正：摸牌阶段改为与一名其他角色各摸三张；此后你或其下次造成伤害后，
    你弃置伤害来源区域内一张牌（直到你的下回合开始）。"""
    owner = ctx['owner']
    event = ctx['event']
    event.payload['count'] = 0
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('言正 requires another living character')
    w.draw(owner, 3, reason='yanzheng')
    w.draw(target, 3, reason='yanzheng')
    state = _xinxianying_state(w, owner)
    state['ward'] = target
    state['pending'] = True


def yanzheng_damage(rt, w, ctx, sid, node):
    """言正：你或助战角色造成伤害后，弃置伤害来源区域一张牌。"""
    owner = ctx['owner']
    state = _xinxianying_state(w, owner)
    if not state.get('pending'):
        return
    ward = state.get('ward')
    event = ctx['event']
    source = getattr(event, 'source', None)
    if source not in (owner, ward):
        return
    state['pending'] = False
    if source is None or source not in w.players:
        return
    pool = w.cards_in_zones(source, ['HAND', 'EQUIPMENT', 'JUDGE'])
    if not pool:
        return
    uid = w.rng.choice(sorted(pool))
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)


def yanzheng_reset(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = _xinxianying_state(w, owner)
    state.pop('ward', None)
    state['pending'] = False


def gaojie(rt, w, ctx, sid, node):
    """高节：重铸区域内点数最大与最小的各一张牌；可令一名角色摸两张或回复1点；
    本回合不能对体力值小于你的角色使用这两点点数区间内的牌。"""
    owner = ctx['owner']
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT', 'JUDGE'])
    if not pool:
        return
    def _rank(uid):
        return int(w.effective(uid, 'rank', owner) or 0)
    max_card = max(pool, key=_rank)
    min_card = min(pool, key=_rank)
    chosen = []
    for uid in (max_card, min_card):
        if uid not in chosen:
            chosen.append(uid)
    low_rank = min(_rank(uid) for uid in chosen)
    high_rank = max(_rank(uid) for uid in chosen)
    for uid in chosen:
        w.move_cards([uid], Zone.DISCARD_PILE, None, reason='reforge',
                     actor=owner, source_skill=sid)
        w.draw(owner, 1, reason='gaojie')
    options = [{'mode': 'draw'}, {'mode': 'heal'}]
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('高节 requires a living character')
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'draw':
        w.draw(target, 2, reason='gaojie')
    elif mode == 'heal':
        w.recover(target, 1, source=owner)
    else:
        raise RuleError('高节 requires draw or heal')
    state = _xinxianying_state(w, owner)
    state['restrict_turn'] = w.turn_state['number']
    state['low_rank'] = low_rank
    state['high_rank'] = high_rank


def gaojie_prohibited(w, ctx, args):
    owner = ctx['owner']
    state = _xinxianying_state(w, owner)
    if state.get('restrict_turn') != w.turn_state['number']:
        return []
    return [pid for pid in w.players
            if pid != owner and w.players[pid].alive
            and w.players[pid].hp < w.players[owner].hp]


def _huangyueying_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('huangyueying', {})


def huixin_sync(rt, w, ctx, sid, node):
    """慧心：回合开始时按装备区牌数奇偶获得【集智】或【祭风】。"""
    owner = ctx['owner']
    equip = len(w.cards_in(owner, '装备区的牌'))
    state = _huangyueying_state(w, owner)
    wanted = '集智' if equip % 2 == 0 else '祭风'
    other = '祭风' if wanted == '集智' else '集智'
    template = w.templates[w.players[owner].character.template_id]
    ids = {sk.get('name'): sk.get('skill_id') for sk in template.get('skills') or []}
    want_id = ids.get(wanted)
    other_id = ids.get(other)
    if other_id:
        character = w.players[owner].character
        if other_id in character.acquired_skills:
            character.acquired_skills.remove(other_id)
        w.standard_runtime.installed.pop((owner, other_id), None)
    if want_id and want_id not in w.players[owner].character.acquired_skills:
        w.acquire_skill(owner, w.players[owner].character.template_id, want_id)
    state['skill'] = wanted


def jifeng(rt, w, ctx, sid, node):
    """祭风：出牌阶段限一次，弃一张手牌，随机获得牌堆一张锦囊牌。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if len(cards) != 1:
        raise RuleError('祭风 requires exactly one hand card')
    w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)
    deck = list(w.zones[('DRAW_PILE', None, None)])
    pool = [uid for uid in deck
            if w.effective(uid, 'category', owner) == '锦囊牌']
    if pool:
        uid = w.rng.choice(sorted(pool))
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)


def miaobi_prepare(w, ctx, args):
    owner = ctx['owner']
    state = _huangyueying_state(w, owner)
    actor = w.turn_state.get('actor')
    cards = (state.get('by_target') or {}).get(actor) or []
    zones = set(w.cards_in_zones(actor, ['SPECIAL_ZONE']))
    return any(uid in zones for uid in cards)


def miaobi_place(rt, w, ctx, sid, node):
    """妙笔：出牌阶段锦囊牌结算结束后，将此牌置于一个目标的武将牌上。"""
    owner = ctx['owner']
    event = ctx['event']
    view = (event.payload or {}).get('card_view') or {}
    if view.get('category') != '锦囊牌':
        return
    if w.phase_state.get('phase') != 'PLAY':
        return
    uid = event.card
    if not uid:
        return
    targets = list((event.payload or {}).get('targets') or [])
    if not targets:
        return
    state = _huangyueying_state(w, owner)
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['names'] = []
    name = view.get('name')
    if name in (state.get('names') or []):
        return
    options = []
    for pid in targets:
        if pid in w.players and w.players[pid].alive:
            options.append({'target': pid})
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    target = answer.get('target') if isinstance(answer, dict) else None
    if target not in targets:
        raise RuleError('妙笔 requires one of the targets')
    w.move_cards([uid], Zone.SPECIAL_ZONE, target, reason='miaobi',
                 actor=owner, source_skill=sid)
    state.setdefault('by_target', {}).setdefault(target, []).append(uid)
    state.setdefault('names', []).append(name)


def miaobi_resolve(rt, w, ctx, sid, node):
    """妙笔：拥有妙笔牌的角色的准备阶段，其选择交给你一张锦囊牌并移去，
    或由你对其依次使用妙笔牌。"""
    owner = ctx['owner']
    state = _huangyueying_state(w, owner)
    actor = w.turn_state.get('actor')
    if actor is None or actor not in w.players:
        return
    cards = [uid for uid in (state.get('by_target') or {}).get(actor, [])
             if uid in set(w.cards_in_zones(actor, ['SPECIAL_ZONE']))]
    if not cards:
        return
    options = [{'mode': 2}]
    tricks = [uid for uid in w.cards_in(actor, '手牌')
              if w.effective(uid, 'category', actor) == '锦囊牌']
    if tricks:
        options.insert(0, {'mode': 1})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=actor,
                    target=actor, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1 and tricks:
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=actor,
                     candidates=tricks, target=actor)
        if uid not in tricks:
            raise RuleError('妙笔 requires one trick card')
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
        for cid in cards:
            w.move_cards([cid], Zone.DISCARD_PILE, None, reason='discard',
                         actor=owner, source_skill=sid)
        state['by_target'][actor] = []
        return
    # 模式2：由你对其使用妙笔牌（当前实现按单张顺序结算，可重复触发处理剩余）
    first = cards[0]
    w.move_cards([first], Zone.HAND, owner, reason='miaobi_take',
                 actor=owner, source_skill=sid)
    state['by_target'][actor] = [uid for uid in cards if uid != first]
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'uid': first,
                                      'skill_id': sid,
                                      'authorized_stage': 'SKILL_REQUEST'}
    depth = len(w.event_stack)
    try:
        w.use_card(owner, first, [actor])
    except RuleError:
        # 该时机下用牌被拒绝/结算无法完成：回滚未关闭的事件栈，牌留在手里。
        while len(w.event_stack) > depth:
            w.event_stack.pop()
        if w.locate(first)[:2] != ('HAND', owner):
            w.move_cards([first], Zone.HAND, owner, reason='miaobi_keep',
                         actor=owner, source_skill=sid)
    finally:
        w._active_skill_use_permission = previous


def _simayi_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('simayi', {})


def yinren(rt, w, ctx, sid, node):
    """隐忍：回合开始时，跳过出牌和弃牌阶段，依次获得奸雄/行殇/明鉴的效果。"""
    owner = ctx['owner']
    state = _simayi_state(w, owner)
    try:
        w.skip_phase(owner, 'PLAY', skill=sid)
        w.skip_phase(owner, 'DISCARD', skill=sid)
    except Exception:
        pass
    state['level'] = min(3, int(state.get('level') or 0) + 1)


def yinren_level(w, ctx, args):
    owner = ctx['owner']
    state = _simayi_state(w, owner)
    return int(state.get('level') or 0)


def yinren_jianxiong(rt, w, ctx, sid, node):
    """隐忍·奸雄：受到伤害后获得造成伤害的牌。"""
    owner = ctx['owner']
    event = ctx['event']
    cards = list((event.payload or {}).get('subcards') or [])
    card = (event.payload or {}).get('card')
    uids = cards or ([card] if card else [])
    for uid in uids:
        if w.locate(uid)[0] in ('PROCESSING', 'DISCARD_PILE'):
            w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                         actor=owner, source_skill=sid)


def yinren_xingshang(rt, w, ctx, sid, node):
    """隐忍·行殇：其他角色死亡后，获得其所有牌。"""
    owner = ctx['owner']
    event = ctx['event']
    dead = getattr(event, 'target', None)
    if dead in (None, owner) or not w.players[owner].alive:
        return
    pool = w.cards_in_zones(dead, ['HAND', 'EQUIPMENT', 'JUDGE'])
    if pool:
        w.move_cards(pool, Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)


def yinren_mingjian(rt, w, ctx, sid, node):
    """隐忍·明鉴：出牌阶段开始时，可将所有手牌交给一名其他角色并令其下回合
    手牌上限与出杀次数上限+1。"""
    owner = ctx['owner']
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('明鉴 requires another living character')
    hand = list(w.cards_in(owner, '手牌'))
    if hand:
        w.move_cards(hand, Zone.HAND, target, reason='mingjian',
                     actor=owner, source_skill=sid)
    w.add_modifier(property='hand_limit', operation='ADD', value=1,
                   player=target, expires='TARGET_NEXT_TURN_START',
                   source_skill=sid)
    w.add_modifier(property='slash_limit', operation='ADD', value=1,
                   player=target, expires='TARGET_NEXT_TURN_START',
                   source_skill=sid)


def duoquan(rt, w, ctx, sid, node):
    """夺权：结束阶段观看一名角色手牌并指定一种牌的类型。"""
    owner = ctx['owner']
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('夺权 requires another living character')
    hand = list(w.cards_in(target, '手牌'))
    if hand:
        view = w._new('PRIVATE_VIEW', source=owner,
                      payload={'cards': list(hand), 'visible_to': [owner]},
                      skill=sid)
        w._stage(view, 'PRIVATE_VIEW')
        w._end(view)
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'category': c} for c in
                             ('基本牌', '锦囊牌', '装备牌')])
    category = answer.get('category') if isinstance(answer, dict) else None
    if category not in ('基本牌', '锦囊牌', '装备牌'):
        raise RuleError('夺权 requires a card type')
    state = _simayi_state(w, owner)
    state['duoquan'] = {'target': target, 'category': category}
    state['duoquan_gain'] = None


def duoquan_match(w, ctx, args):
    owner = ctx['owner']
    state = _simayi_state(w, owner)
    info = state.get('duoquan') or {}
    if not info:
        return False
    event = ctx['event']
    source = getattr(event, 'source', None)
    view = (event.payload or {}).get('card_view') or {}
    return source == info.get('target') and view.get('category') == info.get('category')


def duoquan_nullify(rt, w, ctx, sid, node):
    """夺权：令目标使用的下一张同类型牌无效并记录，待其进入弃牌堆时获得之。"""
    owner = ctx['owner']
    event = ctx['event']
    event.payload['effect_nullified'] = True
    state = _simayi_state(w, owner)
    info = state.get('duoquan') or {}
    use_id = (event.payload or {}).get('use_id')
    use_event = next((e for e in w.events if e.event_id == use_id), None)
    uid = use_event.card if use_event is not None else None
    if not uid:
        subs = list((use_event.payload or {}).get('subcards') or []) if use_event else []
        uid = subs[0] if subs else None
    info['used'] = True
    state['duoquan'] = info
    state['duoquan_gain'] = uid


def duoquan_gain(rt, w, ctx, sid, node):
    """夺权：被无效的牌进入弃牌堆后获得之。"""
    owner = ctx['owner']
    state = _simayi_state(w, owner)
    uid = state.get('duoquan_gain')
    if not uid:
        return
    payload = ctx['event'].payload or {}
    moved = list(payload.get('cards') or [])
    if uid not in moved:
        return
    state['duoquan_gain'] = None
    state['duoquan'] = None
    if w.locate(uid)[0] == 'DISCARD_PILE':
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)


def _jiangwei_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('jiangwei', {})


def gujin_mark_target(rt, w, ctx, sid, node):
    """鼓进：记录本回合是否成为过其他角色使用牌的目标。"""
    owner = ctx['owner']
    event = ctx['event']
    source = getattr(event, 'source', None)
    if source in (None, owner):
        return
    state = _jiangwei_state(w, owner)
    state['targeted_turn'] = w.turn_state['number']


def gujin_turn_end(rt, w, ctx, sid, node):
    """鼓进：回合结束时若本回合未被他人指定为目标，获得2点谋略值。"""
    owner = ctx['owner']
    state = _jiangwei_state(w, owner)
    if state.get('targeted_turn') == w.turn_state['number']:
        return
    state['mou'] = int(state.get('mou') or 0) + 2


def gujin_dodge(rt, w, ctx, sid, node):
    """鼓进：抵消其他角色对你使用的【杀】后，获得2点谋略值。"""
    owner = ctx['owner']
    state = _jiangwei_state(w, owner)
    state['mou'] = int(state.get('mou') or 0) + 2


def qumou(rt, w, ctx, sid, node):
    """屈谋：本回合前三张基本牌/普通锦囊无距离/次数限制且可多选择一个目标。"""
    owner = ctx['owner']
    state = _jiangwei_state(w, owner)
    state['lock_turn'] = w.turn_state['number']
    state['remaining'] = 3


def qumou_active(w, ctx, args):
    owner = ctx['owner']
    state = _jiangwei_state(w, owner)
    return (state.get('lock_turn') == w.turn_state['number']
            and int(state.get('remaining') or 0) > 0)


def qumou_locked(w, ctx, args):
    owner = ctx['owner']
    state = _jiangwei_state(w, owner)
    if state.get('lock_turn') != w.turn_state['number']:
        return False
    if int(state.get('remaining') or 0) > 0:
        return False
    event = ctx['event']
    view = (event.payload or {}).get('card_view') or {}
    return view.get('category') in ('基本牌', '锦囊牌')


def qumou_apply(rt, w, ctx, sid, node):
    """屈谋：为下一张受惠牌附加无距离与额外出杀目标。"""
    owner = ctx['owner']
    state = _jiangwei_state(w, owner)
    if state.get('lock_turn') != w.turn_state['number']:
        return
    remaining = int(state.get('remaining') or 0)
    if remaining <= 0:
        return
    event = ctx['event']
    view = (event.payload or {}).get('card_view') or {}
    if view.get('category') not in ('基本牌', '锦囊牌'):
        return
    state['remaining'] = remaining - 1
    w.add_modifier(property='slash_extra_target_count', operation='ADD',
                   value=1, player=owner, expires='PHASE_END',
                   source_skill=sid)
    w.add_modifier(property='slash_distance_unlimited', value=True,
                   player=owner, expires='PHASE_END', source_skill=sid)
    w.add_modifier(property='trick_distance_unlimited', value=True,
                   player=owner, expires='PHASE_END', source_skill=sid)
    w.add_modifier(property='slash_limit', value=None, player=owner,
                   expires='PHASE_END', source_skill=sid)


def qumou_prohibit(rt, w, ctx, sid, node):
    """屈谋：三张用完后本回合不能再使用基本牌/普通锦囊。"""
    ctx['event'].cancelled = True


def _kongrong_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('kongrong', {})


def jijian_mark(rt, w, ctx, sid, node):
    """讥谏：出牌阶段结束时秘密标记一张基本牌或锦囊牌。"""
    owner = ctx['owner']
    pool = [uid for uid in w.cards_in(owner, '手牌')
            if w.effective(uid, 'category', owner) in ('基本牌', '锦囊牌')]
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool,
                 target=owner)
    if uid not in pool:
        raise RuleError('讥谏 requires one basic/trick hand card')
    state = _kongrong_state(w, owner)
    state['mark'] = uid


def jijian_ready(w, ctx, args):
    owner = ctx['owner']
    state = _kongrong_state(w, owner)
    uid = state.get('mark')
    if not uid:
        return False
    if w.turn_state.get('actor') == owner:
        return False
    moved = list((ctx['event'].payload or {}).get('cards') or [])
    return uid in moved and w.locate(uid)[0] == 'DISCARD_PILE'


def jijian_hit(rt, w, ctx, sid, node):
    """讥谏：标记牌于回合外进入弃牌堆时，对一名其他角色造成1点伤害。"""
    owner = ctx['owner']
    state = _kongrong_state(w, owner)
    state['mark'] = None
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('讥谏 requires an enumerated target')
    w.damage(owner, target, 1, skill=sid)


def zhengren_mark_damage(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = _kongrong_state(w, owner)
    state['damaged_turn'] = w.turn_state['number']


def zhengren_ready(w, ctx, args):
    owner = ctx['owner']
    state = _kongrong_state(w, owner)
    return state.get('damaged_turn') == w.turn_state['number']


def _zhengren_options(w, owner, actor):
    used = _kongrong_state(w, owner).get('used_round') or {}
    used_this = used.get(w.turn_state.get('round_number')) or []
    options = []
    if len(w.cards_in(actor, '手牌')) >= 2 and 1 not in used_this:
        options.append({'mode': 1})
    if len(w.cards_in_zones(actor, ['HAND', 'EQUIPMENT'])) >= 2 and 2 not in used_this:
        options.append({'mode': 2})
    if 3 not in used_this and w.cards_in(actor, '手牌') and \
            any(w.players[pid].alive and w.cards_in(pid, '手牌')
                for pid in w.players if pid != owner):
        options.append({'mode': 3})
    return options


def zhengren(rt, w, ctx, sid, node):
    """诤仁：有角色受到过伤害的回合结束时，令当前回合角色执行一项本轮未执行过的选项。"""
    owner = ctx['owner']
    event = ctx['event']
    actor = event.source or w.turn_state.get('actor')
    state = _kongrong_state(w, owner)
    state['damaged_turn'] = None
    if actor is None or actor not in w.players:
        return
    candidates = [pid for pid in w.seat_order
                  if pid not in (owner, actor) and w.players[pid].alive]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('诤仁 requires a non-turn character')
    options = _zhengren_options(w, owner, actor)
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    round_no = w.turn_state.get('round_number')
    used = state.setdefault('used_round', {}).setdefault(round_no, [])
    if mode == 1:
        hand = list(w.cards_in(actor, '手牌'))
        picked = choose(w, ctx, sid, 'select_cards', choice_owner=actor,
                        target=target, candidates=hand, min=2, max=2)
        cards = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(cards, list) or len(cards) != 2 or not set(cards) <= set(hand):
            raise RuleError('诤仁 requires two cards to give')
        w.move_cards(cards, Zone.HAND, target, reason='give', actor=actor,
                     source_skill=sid)
        used.append(1)
    elif mode == 2:
        pool = w.cards_in_zones(actor, ['HAND', 'EQUIPMENT'])
        picked = choose(w, ctx, sid, 'select_cards', choice_owner=actor,
                        target=actor, candidates=pool, min=2, max=2)
        cards = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(cards, list) or len(cards) != 2 or not set(cards) <= set(pool):
            raise RuleError('诤仁 requires two cards to discard')
        w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                     actor=actor, source_skill=sid)
        w.draw(target, 2, reason='zhengren')
        used.append(2)
    elif mode == 3:
        actor_hand = list(w.cards_in(actor, '手牌'))
        target_hand = list(w.cards_in(target, '手牌'))
        if not actor_hand or not target_hand:
            return
        def _suit_count(pid, hand):
            counts = {}
            for uid in hand:
                suit = w.effective(uid, 'suit', pid)
                counts[suit] = counts.get(suit, 0) + 1
            return counts
        a_counts = _suit_count(actor, actor_hand)
        t_counts = _suit_count(target, target_hand)
        a_suit = max(a_counts, key=a_counts.get)
        t_suit = min(t_counts, key=t_counts.get)
        a_card = next(uid for uid in actor_hand
                      if w.effective(uid, 'suit', actor) == a_suit)
        t_card = next(uid for uid in target_hand
                      if w.effective(uid, 'suit', target) == t_suit)
        w.move_cards([a_card], Zone.HAND, target, reason='give', actor=actor,
                     source_skill=sid)
        w.move_cards([t_card], Zone.HAND, actor, reason='give', actor=target,
                     source_skill=sid)
        used.append(3)
    else:
        raise RuleError('诤仁 requires an available option')


def _xunyu_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('xunyu', {})


def juxian_ready(w, ctx, args):
    owner = ctx['owner']
    if w.turn_state.get('actor') != owner:
        return False
    event = ctx['event']
    payload = event.payload or {}
    dest = payload.get('to') or [None]
    if dest[0] != 'DISCARD_PILE':
        return False
    origin = payload.get('from') or {}
    other = [info for info in origin.values()
             if isinstance(info, (list, tuple)) and len(info) > 1
             and info[1] not in (None, owner)]
    if not other:
        return False
    reason = payload.get('reason')
    if reason not in ('use_card', 'play_card', 'discard', 'play'):
        return False
    state = _xunyu_state(w, owner)
    if state.get('turn') != w.turn_state['number']:
        return False
    return int(state.get('count') or 0) < 3


def juxian(rt, w, ctx, sid, node):
    """举贤：你的回合内，其他角色的牌进入弃牌堆时，你获得之（每回合至多3）。"""
    owner = ctx['owner']
    payload = ctx['event'].payload or {}
    moved = list(payload.get('cards') or [])
    origin = payload.get('from') or {}
    gainable = [uid for uid in moved
                if (origin.get(uid) or [None, None])[1] not in (None, owner)]
    if not gainable:
        return
    state = _xunyu_state(w, owner)
    count = int(state.get('count') or 0)
    for uid in gainable:
        if count >= 3:
            break
        if w.locate(uid)[0] == 'DISCARD_PILE':
            w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                         actor=owner, source_skill=sid)
            count += 1
    state['count'] = count


def xunyu_turn_reset(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = _xunyu_state(w, owner)
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['count'] = 0


def xianshi(rt, w, ctx, sid, node):
    """先识：一名其他角色摸牌阶段开始时，观看牌堆顶三张并用任意张手牌替换等量。"""
    owner = ctx['owner']
    pile = w.zones[('DRAW_PILE', None, None)]
    top = list(pile[:3])
    if not top:
        return
    view = w._new('PRIVATE_VIEW', source=owner,
                  payload={'cards': list(top), 'visible_to': [owner]}, skill=sid)
    w._stage(view, 'PRIVATE_VIEW')
    w._end(view)
    hand = list(w.cards_in(owner, '手牌'))
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=0, max=min(3, len(top), len(hand)))
    swaps = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(swaps, list) or not set(swaps) <= set(hand) or len(swaps) > len(top):
        raise RuleError('先识 requires a subset of own hand cards')
    if not swaps:
        return
    pick = choose(w, ctx, sid, 'select_cards', candidates=top,
                  min=len(swaps), max=len(swaps))
    taken = pick.get('cards') if isinstance(pick, dict) else None
    if not isinstance(taken, list) or len(taken) != len(swaps) or not set(taken) <= set(top):
        raise RuleError('先识 requires equal number of top cards')
    if taken:
        w.move_cards(taken, Zone.HAND, owner, reason='xianshi_gain',
                     actor=owner, source_skill=sid)
    for uid in swaps:
        w.move_cards([uid], Zone.DRAW_PILE, None, top=True,
                     reason='xianshi_put', actor=owner, source_skill=sid)


def wangzuo(rt, w, ctx, sid, node):
    """王佐：跳过摸牌/出牌/弃牌阶段之一，然后令一名其他角色获得一个相同的阶段。"""
    owner = ctx['owner']
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'phase': p} for p in ('DRAW', 'PLAY', 'DISCARD')])
    phase = answer.get('phase') if isinstance(answer, dict) else None
    if phase not in ('DRAW', 'PLAY', 'DISCARD'):
        raise RuleError('王佐 requires a phase')
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('王佐 requires another living character')
    try:
        w.skip_phase(owner, phase, skill=sid)
    except Exception:
        pass
    state = _xunyu_state(w, owner)
    state['grant'] = {'target': target, 'phase': phase}


def wangzuo_grant(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = _xunyu_state(w, owner)
    info = state.get('grant') or {}
    actor = w.turn_state.get('actor')
    if info.get('target') != actor:
        return
    phase = info.get('phase')
    state.pop('grant', None)
    if phase not in ('DRAW', 'PLAY', 'DISCARD'):
        return
    state['reset_after'] = True
    w.start_phase(phase)


def wangzuo_reset(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = _xunyu_state(w, owner)
    if not state.get('reset_after'):
        return
    state['reset_after'] = False
    w._last_phase = -1


def _zhi_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('zhi', {})


def zhi_init(rt, w, ctx, sid, node):
    """移志初始化：记录游戏开始时手牌数作为基准。"""
    owner = ctx['owner']
    state = _zhi_state(w, owner)
    state['baseline'] = len(w.cards_in(owner, '手牌'))
    state.setdefault('stance', '昔')


def _zhi_stance(w, owner):
    state = _zhi_state(w, owner)
    return state.get('stance') or '昔'


def ercai_xi(w, ctx, args):
    owner = ctx['owner']
    if _zhi_stance(w, owner) != '昔':
        return False
    event = ctx['event']
    target = getattr(event, 'target', None)
    if target in (None, owner) or target not in w.players:
        return False
    return w.players[target].hp < w.players[owner].hp


def ercai_jin(w, ctx, args):
    owner = ctx['owner']
    if _zhi_stance(w, owner) != '今':
        return False
    event = ctx['event']
    if getattr(event, 'source', None) != owner:
        return False
    target = getattr(event, 'target', None)
    if target in (None, owner) or target not in w.players:
        return False
    return len(w.cards_in(target, '手牌')) < len(w.cards_in(owner, '手牌'))


def yizhi_ready(w, ctx, args):
    owner = ctx['owner']
    if w.cards_in(owner, '手牌'):
        return False
    base = int(_zhi_state(w, owner).get('baseline') or 0)
    return base > 0


def yizhi(rt, w, ctx, sid, node):
    """贰材·移志：失去所有手牌后，令济时增加一个基本牌名，摸两张并移志。"""
    owner = ctx['owner']
    state = _zhi_state(w, owner)
    names = state.setdefault('jishi_names', [])
    for name in ('杀', '火杀', '雷杀', '桃', '酒'):
        if name not in names:
            names.append(name)
            break
    w.draw(owner, 2, reason='yizhi')
    state['stance'] = '今' if _zhi_stance(w, owner) == '昔' else '昔'
    state['baseline'] = len(w.cards_in(owner, '手牌'))


def jishi(rt, w, ctx, sid, node):
    """济时：每种牌名每轮限一次，弃一张牌视为使用一张【桃】。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if len(cards) != 1:
        raise RuleError('济时 requires one card')
    state = _zhi_state(w, owner)
    round_no = w.turn_state.get('round_number')
    used = state.setdefault('jishi_used', {}).setdefault(round_no, [])
    name = '桃'
    if name in used:
        raise RuleError('济时 requires an unused card name this round')
    if int(state.get('lose_hp_pending') or 0) > 0:
        state['lose_hp_pending'] = 0
        w.lose_hp(owner, 1, source=owner)
    w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)
    used.append(name)
    state['lose_hp_pending'] = 1
    if w.players[owner].hp >= w.players[owner].max_hp:
        return
    w.recover(owner, 1, source=owner)


def quanshi(rt, w, ctx, sid, node):
    """权时：受到伤害后，获得X张点数6~9的牌（X为济时记录的基本牌名数），
    可以交给伤害来源其中任意张，然后获得造成此伤害的牌。"""
    owner = ctx['owner']
    event = ctx['event']
    state = _zhi_state(w, owner)
    x = len(state.get('jishi_names') or [])
    if x <= 0:
        return
    deck = list(w.zones[('DRAW_PILE', None, None)])
    pool = [uid for uid in deck
            if 6 <= int(w.effective(uid, 'rank', owner) or 0) <= 9]
    gained = []
    for uid in pool[:x]:
        if w.locate(uid)[0] == 'DRAW_PILE':
            w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                         actor=owner, source_skill=sid)
            gained.append(uid)
    source = getattr(event, 'source', None)
    if gained and source in w.players and w.players[source].alive:
        answer = choose(w, ctx, sid, 'select_cards', candidates=gained,
                        min=0, max=len(gained))
        picked = answer.get('cards') if isinstance(answer, dict) else None
        if isinstance(picked, list) and picked and set(picked) <= set(gained):
            w.move_cards(picked, Zone.HAND, source, reason='give',
                         actor=owner, source_skill=sid)
    cards = list((event.payload or {}).get('subcards') or [])
    card = (event.payload or {}).get('card')
    uids = cards or ([card] if card else [])
    for uid in uids:
        if w.locate(uid)[0] in ('PROCESSING', 'DISCARD_PILE'):
            w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                         actor=owner, source_skill=sid)


def weiqi_choose(rt, w, ctx, sid, node):
    """违器：游戏开始时选择一名其他角色作为违器对象。"""
    owner = ctx['owner']
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('违器 requires another character')
    state = _zhi_state(w, owner)
    state['weiqi'] = target


def weiqi_ready(w, ctx, args):
    owner = ctx['owner']
    state = _zhi_state(w, owner)
    return state.get('weiqi') == w.turn_state.get('actor')


def weiqi_mark(rt, w, ctx, sid, node):
    """违器：违器角色出牌阶段开始时，观看其手牌并选择至多X张（X=当前体力）。"""
    owner = ctx['owner']
    state = _zhi_state(w, owner)
    bound = state.get('weiqi')
    if bound is None:
        return
    hand = list(w.cards_in(bound, '手牌'))
    if not hand:
        return
    view = w._new('PRIVATE_VIEW', source=owner,
                  payload={'cards': list(hand), 'visible_to': [owner]},
                  skill=sid)
    w._stage(view, 'PRIVATE_VIEW')
    w._end(view)
    limit = min(w.players[owner].hp, len(hand))
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=0, max=max(0, limit))
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or not set(picked) <= set(hand):
        raise RuleError('违器 requires a subset of the bound character hand')
    state['watch'] = list(picked)


def weiqi_watch_used(rt, w, ctx, sid, node):
    """违器：本回合其使用被选牌结算结束后：昔须交给你一张手牌，今你可使用同名牌。"""
    owner = ctx['owner']
    state = _zhi_state(w, owner)
    watch = list(state.get('watch') or [])
    if not watch:
        return
    view = (ctx['event'].payload or {}).get('card_view') or {}
    if ctx['event'].payload.get('name') not in [None] and not view:
        return
    using = {uid for uid in (ctx['event'].payload.get('subcards') or [])}
    hit = [uid for uid in watch if uid in using]
    if not hit:
        return
    for uid in hit:
        watch.remove(uid)
    state['watch'] = watch
    bound = state.get('weiqi')
    if bound in (None, owner):
        return
    if _zhi_stance(w, owner) == '昔':
        pool = w.cards_in(bound, '手牌')
        if pool:
            give = choose(w, ctx, sid, 'select_skill_card', candidates=pool,
                          target=owner)
            if give in pool:
                w.move_cards([give], Zone.HAND, owner, reason='skill_gain',
                             actor=owner, source_skill=sid)
    else:
        w.draw(owner, 1, reason='weiqi_jin')


def xiangyi_bound_damage(rt, w, ctx, sid, node):
    """向义：违器角色造成伤害后，你摸两张（每回合限一次）。"""
    owner = ctx['owner']
    if not w.players[owner].alive:
        return
    state = _zhi_state(w, owner)
    event = ctx['event']
    bound = state.get('weiqi')
    if bound not in w.players or not w.players[bound].alive:
        return
    if getattr(event, 'source', None) != bound:
        return
    if state.get('xiangyi_bound_turn') == w.turn_state['number']:
        return
    state['xiangyi_bound_turn'] = w.turn_state['number']
    w.draw(owner, 2, reason='xiangyi')


def xiangyi_self_damage(rt, w, ctx, sid, node):
    """向义：你于回合外造成伤害后，令违器角色将手牌摸至你的手牌数（至多5，每回合限一次）。"""
    owner = ctx['owner']
    state = _zhi_state(w, owner)
    event = ctx['event']
    if getattr(event, 'source', None) != owner:
        return
    if w.turn_state.get('actor') == owner:
        return
    if state.get('xiangyi_self_turn') == w.turn_state['number']:
        return
    bound = state.get('weiqi')
    if bound in (None, owner) or not w.players[bound].alive:
        return
    state['xiangyi_self_turn'] = w.turn_state['number']
    target = min(5, len(w.cards_in(owner, '手牌')))
    need = target - len(w.cards_in(bound, '手牌'))
    if need > 0:
        w.draw(bound, need, reason='xiangyi')


WEILUAN_STATS = ('draw', 'hand_limit', 'slash_limit', 'attack_range')


def _fuhuanghou_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('fuhuanghou', {})


def weiluan_round_begin(w, ctx, args):
    owner = ctx['owner']
    state = _fuhuanghou_state(w, owner)
    round_no = (w.turn_state.get('number') or 0)
    return state.get('round') != w.turn_state.get('round_number')


def weiluan(rt, w, ctx, sid, node):
    """危鸾：每轮开始分配 +1 值至你与一名其他角色；总加值不等则各失去1点体力。"""
    owner = ctx['owner']
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('危鸾 requires another living character')
    options = [{'mode': n} for n in range(0, len(WEILUAN_STATS) + 1)]
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    self_count = answer.get('mode') if isinstance(answer, dict) else None
    if not isinstance(self_count, int) or not 0 <= self_count <= len(WEILUAN_STATS):
        raise RuleError('危鸾 requires an allocation')
    self_stats = list(WEILUAN_STATS[:self_count])
    other_stats = list(WEILUAN_STATS[self_count:])
    state = _fuhuanghou_state(w, owner)
    state['round'] = w.turn_state.get('round_number')
    state['target'] = target
    state['self_stats'] = self_stats
    state['other_stats'] = other_stats
    state['bonus'] = 1
    for stat in self_stats:
        _apply_weiluan_stat(w, owner, stat, 1, sid)
    for stat in other_stats:
        _apply_weiluan_stat(w, target, stat, 1, sid)
    if len(self_stats) != len(other_stats):
        w.lose_hp(owner, 1, source=owner)
        if w.players[target].alive:
            w.lose_hp(target, 1, source=owner)


def _apply_weiluan_stat(w, player, stat, value, sid):
    if stat == 'draw':
        return
    if stat == 'hand_limit':
        w.add_modifier(property='hand_limit', operation='ADD', value=value,
                       player=player, expires='ROUND_END', source_skill=sid)
    elif stat == 'slash_limit':
        w.add_modifier(property='slash_limit', operation='ADD', value=value,
                       player=player, expires='ROUND_END', source_skill=sid)
    elif stat == 'attack_range':
        w.add_modifier(property='attack_range', operation='ADD', value=value,
                       player=player, expires='ROUND_END', source_skill=sid)


def weiluan_draw(w, ctx, args):
    owner = ctx['owner']
    event = ctx['event']
    target = getattr(event, 'target', None)
    state = _fuhuanghou_state(w, owner)
    if state.get('round') != w.turn_state.get('round_number'):
        return False
    if state.get('target') == target and 'draw' in (state.get('other_stats') or []):
        return True
    if target == owner and 'draw' in (state.get('self_stats') or []):
        return True
    return False


def qujian(rt, w, ctx, sid, node):
    """祛僭：出牌阶段限一次，视为使用一张【杀】；若造成伤害可强化危鸾。"""
    owner = ctx['owner']
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, category='基本牌',
                   rank_verification='pending')
    slash_limit = w._numeric_rule('slash_limit', 1, owner)
    slash_used = w.usage_counter.get(
        (owner, 'slash', 'phase', w.phase_state['number']), 0)
    if slash_limit is not None and slash_used >= slash_limit:
        return
    candidates = [pid for pid in w.seat_order
                  if pid != owner and w.players[pid].alive
                  and w.distance(owner, pid) <= w.attack_range(owner)
                  and w.target_allowed(owner, pid, virtual)]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('祛僭 requires a legal target')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'name': '杀',
                                      'authorized_stage': 'SKILL_REQUEST'}
    try:
        try:
            w.use_card(owner, virtual, [target])
        except RuleError:
            return
    finally:
        w._active_skill_use_permission = previous
    state = _fuhuanghou_state(w, owner)
    if any(isinstance(e, object) and getattr(e, 'event_type', '') == 'DAMAGE'
           for e in w.events[-6:]):
        state['bonus'] = int(state.get('bonus') or 1) + 1


def shuhui(rt, w, ctx, sid, node):
    """纾隤：限定技，令一名角色不能成为其他角色使用普通锦囊牌的目标。"""
    owner = ctx['owner']
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('纾隤 requires a living character')
    w.add_modifier(property='prohibited_names',
                   value=list(NORMAL_TRICKS), player=target,
                   expires='ROUND_END', source_skill=sid)


def zhongxin_used_names(w, owner):
    used = []
    for e in w.events:
        if e.event_type == 'CARD_USE' and e.source == owner:
            name = (e.payload or {}).get('name')
            if name and name not in used:
                used.append(name)
    return used


def zhongxin(rt, w, ctx, sid, node):
    """众信：使用非装备牌结算结束后，令一名其他角色获得此牌并选择本回合未选过的一项。"""
    owner = ctx['owner']
    event = ctx['event']
    view = (event.payload or {}).get('card_view') or {}
    if view.get('category') == '装备牌':
        return
    uid = event.card
    if not uid:
        return
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('众信 requires another character')
    state = _zhi_state(w, owner)
    card_name = view.get('name')
    key = f'{w.turn_state["number"]}:{card_name}'
    used = state.setdefault('zhongxin_used', {}).setdefault(key, [])
    w.move_cards([uid], Zone.HAND, target, reason='give', actor=owner,
                 source_skill=sid)
    options = [{'mode': m} for m in (1, 2, 3, 4) if m not in used]
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                    target=target, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    used.append(mode)
    if mode == 1:
        pool = [cid for cid in w.cards_in(target, '手牌')
                if w.effective(cid, 'name', target) != card_name]
        if pool:
            give = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                          candidates=pool, target=owner)
            if give in pool:
                w.move_cards([give], Zone.HAND, owner, reason='skill_gain',
                             actor=owner, source_skill=sid)
    elif mode == 2:
        records = list(state.get('zhongxin_records') or [])
        pool = [cid for cid in w.cards_in(target, '手牌')
                if w.effective(cid, 'name', target) in records]
        if pool:
            w.move_cards(pool, Zone.HAND, owner, reason='skill_gain',
                         actor=owner, source_skill=sid)
    elif mode == 3:
        w.add_modifier(property='damage_received_bonus', operation='ADD',
                       value=1, player=target, expires='TURN_END',
                       source_skill=sid)
    elif mode == 4:
        state.setdefault('zhongxin_records', [])
        for name in ('杀', '火杀', '雷杀', '桃', '酒'):
            if name not in state['zhongxin_records']:
                state['zhongxin_records'].append(name)
                break


def tianqi(rt, w, ctx, sid, node):
    """天启：将一名角色手牌中本回合被使用过牌名的牌置于其武将牌上，
    直到其下次受到伤害。"""
    owner = ctx['owner']
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('天启 requires a living character')
    used = zhongxin_used_names(w, owner)
    pool = [uid for uid in w.cards_in(target, '手牌')
            if w.effective(uid, 'name', target) in used]
    if not pool:
        return
    w.move_cards(pool, Zone.SPECIAL_ZONE, target, reason='tianqi',
                 actor=owner, source_skill=sid)
    state = _zhi_state(w, owner)
    state.setdefault('tianqi', {})[target] = list(pool)
    records = set(state.get('zhongxin_records') or [])
    placed_names = {w.effective(uid, 'name', target) for uid in pool}
    hand_left = w.cards_in(target, '手牌')
    if placed_names & records or not hand_left:
        need = w.players[target].max_hp - len(w.cards_in(target, '手牌'))
        if need > 0:
            w.draw(target, need, reason='tianqi_fill')


def tianqi_return(rt, w, ctx, sid, node):
    """天启：目标下次受到伤害后，取其武将牌上的牌回手。"""
    owner = ctx['owner']
    state = _zhi_state(w, owner)
    pending = state.get('tianqi') or {}
    target = getattr(ctx['event'], 'target', None)
    cards = pending.get(target)
    if not cards:
        return
    pending.pop(target, None)
    live = [uid for uid in cards
            if uid in set(w.cards_in_zones(target, ['SPECIAL_ZONE']))]
    if live:
        w.move_cards(live, Zone.HAND, target, reason='tianqi_return',
                     actor=target, source_skill=sid)


def _sunquan_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('sunquan', {})


def chengfan(rt, w, ctx, sid, node):
    """承帆：摸牌阶段多摸一张，且改为获得等量张点数10~J的牌。"""
    owner = ctx['owner']
    event = ctx['event']
    state = _sunquan_state(w, owner)
    bonus = int(state.get('chengfan_bonus') or 0)
    low, high = 10, 13 + bonus
    need = 3 + bonus
    event.payload['count'] = 0
    gained = 0
    for uid in list(w.zones[('DRAW_PILE', None, None)]):
        if gained >= need:
            break
        rank = int(w.effective(uid, 'rank', owner) or 0)
        if low <= rank <= high:
            w.move_cards([uid], Zone.HAND, owner, reason='draw',
                         actor=owner, source_skill=sid)
            gained += 1
    if gained < need:
        for uid in list(w.zones[('DISCARD_PILE', None, None)]):
            if gained >= need:
                break
            rank = int(w.effective(uid, 'rank', owner) or 0)
            if low <= rank <= high:
                w.move_cards([uid], Zone.HAND, owner, reason='draw',
                             actor=owner, source_skill=sid)
                gained += 1
    if gained < need and w.players[owner].alive:
        w.draw(owner, need - gained, reason='chengfan_fallback')


def zhenxian(rt, w, ctx, sid, node):
    """镇舷：出牌阶段限三次，重铸一张牌（点数不可与本次阶段已重铸重复）。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if len(cards) != 1:
        raise RuleError('镇舷 requires one card')
    uid = cards[0]
    rank = int(w.effective(uid, 'rank', owner) or 0)
    state = _sunquan_state(w, owner)
    if state.get('phase') != w.phase_state.get('number'):
        state['phase'] = w.phase_state.get('number')
        state['ranks'] = []
        state['last_rank'] = None
    if rank in (state.get('ranks') or []):
        raise RuleError('镇舷 cannot reforge the same rank twice')
    adjacent = state.get('last_rank') is not None and abs(rank - state['last_rank']) == 1
    state['ranks'] = list(state.get('ranks') or []) + [rank]
    state['last_rank'] = rank
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='reforge',
                 actor=owner, source_skill=sid)
    w.draw(owner, 1, reason='zhenxian')
    if not adjacent:
        return
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('镇舷 requires another character')
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
    if not pool:
        return
    pick = choose(w, ctx, sid, 'select_skill_card', candidates=pool,
                  target=target)
    if pick not in pool:
        raise RuleError('镇舷 requires one card of the target')
    w.move_cards([pick], Zone.HAND, owner, reason='skill_gain',
                 actor=owner, source_skill=sid)


def lihai(rt, w, ctx, sid, node):
    """犁海：出牌阶段结束时，若装备数为全场最多，承帆区间与摸牌数+1。"""
    owner = ctx['owner']
    equip = len(w.cards_in(owner, '装备区的牌'))
    others = [len(w.cards_in(pid, '装备区的牌')) for pid in w.players
              if pid != owner]
    if equip <= 0 or (others and equip < max(others)):
        return
    state = _sunquan_state(w, owner)
    state['chengfan_bonus'] = int(state.get('chengfan_bonus') or 0) + 1


def lihai_discard_to_draw(rt, w, ctx, sid, node):
    """犁海：下个弃牌阶段改为摸牌阶段（近似：跳过弃牌并摸等量牌）。"""
    owner = ctx['owner']
    state = _sunquan_state(w, owner)
    if state.get('discard_to_draw') != w.phase_state.get('number'):
        return
    w.skip_current_phase(owner, skill=sid)
    w.draw(owner, 2, reason='lihai')


def lihai_mark(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = _sunquan_state(w, owner)
    state['discard_to_draw'] = w.phase_state.get('number') + 1


def _xushi_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('xushi', {})


def liaochou(rt, w, ctx, sid, node):
    """勠仇：受到伤害后，从本轮未选过的项中选一项（X=本轮发动次数含本次）。"""
    owner = ctx['owner']
    state = _xushi_state(w, owner)
    round_no = w.turn_state.get('round_number')
    if state.get('round') != round_no:
        state['round'] = round_no
        state['count'] = 0
        state['used'] = []
    state['count'] = int(state.get('count') or 0) + 1
    x = state['count']
    used = state.setdefault('used', [])
    options = [{'mode': m} for m in (1, 2, 3) if m not in used]
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in (1, 2, 3):
        raise RuleError('勠仇 requires an option')
    used.append(mode)
    if mode == 1:
        others = [pid for pid in w.seat_order
                  if pid != owner and w.players[pid].alive][:x]
        w.set_chained(owner, True)
        for pid in others:
            w.set_chained(pid, True)
    elif mode == 2:
        chained = [pid for pid in w.players
                   if w.players[pid].chained and w.players[pid].alive]
        w.draw(owner, x + 1, reason='liaochou')
        for pid in chained:
            if pid != owner:
                w.draw(pid, x + 1, reason='liaochou')
    else:
        state['slash_bonus'] = x


def liaochou_slash_bonus(w, ctx, args):
    owner = ctx['owner']
    state = _xushi_state(w, owner)
    if not state.get('slash_bonus'):
        return False
    event = ctx['event']
    if getattr(event, 'source', None) != owner:
        return False
    view = (event.payload or {}).get('card_view') or {}
    return view.get('name') in ('杀', '火杀', '雷杀')


def liaochou_apply(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = _xushi_state(w, owner)
    bonus = int(state.get('slash_bonus') or 0)
    state['slash_bonus'] = 0
    if bonus:
        ctx['event'].payload['amount'] = int(ctx['event'].payload.get('amount') or 1) + bonus


def shizhu_ready(w, ctx, args):
    owner = ctx['owner']
    return w.players[owner].hp < w.players[owner].max_hp


def shizhu(rt, w, ctx, sid, node):
    """誓诛：准备阶段若已受伤（或濒死时），回复1点体力并选择未执行过的一项。"""
    owner = ctx['owner']
    state = _xushi_state(w, owner)
    w.recover(owner, 1, source=owner)
    done = state.setdefault('shizhu_done', [])
    options = [{'mode': m} for m in (1, 2) if m not in done]
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    done.append(mode)
    if mode == 1:
        state['liaochou_play'] = True
    elif mode == 2:
        w.add_modifier(property='slash_extra_target_count', operation='ADD',
                       value=1, player=owner, expires='PERMANENT',
                       source_skill=sid)


def _zhushixing_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('zhushixing', {})


def _prev_alive(w, pid):
    order = [p for p in w.seat_order if w.players[p].alive]
    if pid not in order or len(order) < 2:
        return None
    idx = order.index(pid)
    return order[(idx - 1) % len(order)]


def xunjing(rt, w, ctx, sid, node):
    """寻经：观看牌堆顶一张，令上家交一张牌；花色不同可继续上家；结算后若
    获得过同花色牌，将X张手牌交给一名其他角色。"""
    owner = ctx['owner']
    pile = w.zones[('DRAW_PILE', None, None)]
    if not pile:
        return
    viewed = pile[0]
    view = w._new('PRIVATE_VIEW', source=owner,
                  payload={'cards': [viewed], 'visible_to': [owner]}, skill=sid)
    w._stage(view, 'PRIVATE_VIEW')
    w._end(view)
    suit = w.effective(viewed, 'suit', owner)
    gained_same = 0
    giver = _prev_alive(w, owner)
    while giver is not None:
        hand = list(w.cards_in(giver, '手牌'))
        if not hand:
            break
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=giver,
                     candidates=hand, target=owner)
        if uid not in hand:
            raise RuleError('寻经 requires one card from the upstream player')
        card_suit = w.effective(uid, 'suit', giver)
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
        if card_suit == suit:
            gained_same += 1
            break
        giver = _prev_alive(w, giver)
    if gained_same <= 0:
        return
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('寻经 requires another character')
    hand = list(w.cards_in(owner, '手牌'))
    count = min(gained_same, len(hand))
    if count <= 0:
        return
    picked = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=count, max=count)
    cards = picked.get('cards') if isinstance(picked, dict) else None
    if not isinstance(cards, list) or len(cards) != count or not set(cards) <= set(hand):
        raise RuleError('寻经 requires giving X hand cards')
    w.move_cards(cards, Zone.HAND, target, reason='give', actor=owner,
                 source_skill=sid)


def qiusuo(rt, w, ctx, sid, node):
    """求索：首个回合开始获得一张点数为2的非装备牌。"""
    owner = ctx['owner']
    state = _zhushixing_state(w, owner)
    if state.get('qiusuo_started'):
        return
    state['qiusuo_started'] = True
    uid = _find_qiusuo_card(w, owner, 2)
    if uid:
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
        state['qiusuo_card'] = uid


def _find_qiusuo_card(w, owner, rank):
    for zone in (('DRAW_PILE', None, None), ('DISCARD_PILE', None, None)):
        for uid in list(w.zones[zone]):
            if int(w.effective(uid, 'rank', owner) or 0) != rank:
                continue
            if w.effective(uid, 'category', owner) in (
                    '武器', '防具', '坐骑（-1）', '坐骑（+1）'):
                continue
            return uid
    return None


def qiusuo_watch(rt, w, ctx, sid, node):
    """求索：失去此牌时获得一张点数+1的非装备牌（连续追踪）。"""
    owner = ctx['owner']
    state = _zhushixing_state(w, owner)
    tracked = state.get('qiusuo_card')
    if not tracked:
        return
    payload = ctx['event'].payload or {}
    moved = list(payload.get('cards') or [])
    if tracked not in moved:
        return
    state['qiusuo_card'] = None
    rank = int(w.effective(tracked, 'rank', owner) or 0) + 1
    if rank > 13:
        return
    uid = _find_qiusuo_card(w, owner, rank)
    if uid:
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
        state['qiusuo_card'] = uid
        state['qiusuo_count'] = int(state.get('qiusuo_count') or 0) + 1
    else:
        w.add_modifier(property='hand_limit', value=None, player=owner,
                       expires='TURN_END', source_skill=sid)


EFFECTS = {'XUNJING': xunjing, 'QIUSUO': qiusuo,
           'QIUSUO_WATCH': qiusuo_watch,
           'CHENGFAN': chengfan, 'ZHENXIAN': zhenxian,
           'LIHAI': lihai, 'LIHAI_SKIP': lihai_discard_to_draw,
           'LIHAI_MARK': lihai_mark, 'LIAOCHOU': liaochou,
           'LIAOCHOU_APPLY': liaochou_apply, 'SHIZHU': shizhu,
           'WEILUAN': weiluan, 'QUJIAN': qujian, 'SHUHUI': shuhui,
           'ZHONGXIN': zhongxin, 'TIANQI': tianqi,
           'TIANQI_RETURN': tianqi_return,
           'ZHI_INIT': zhi_init, 'YIZHI': yizhi, 'JISHI': jishi,
           'QUANSHI': quanshi,
           'WEIQI_CHOOSE': weiqi_choose, 'WEIQI_MARK': weiqi_mark,
           'WEIQI_WATCH_USED': weiqi_watch_used,
           'XIANGYI_BOUND': xiangyi_bound_damage,
           'XIANGYI_SELF': xiangyi_self_damage,
           'JUXIAN': juxian, 'XUNYU_RESET': xunyu_turn_reset,
           'XIANSHI': xianshi, 'WANGZUO': wangzuo,
           'WANGZUO_GRANT': wangzuo_grant,
           'WANGZUO_RESET': wangzuo_reset,
           'JIJIAN_MARK': jijian_mark, 'JIJIAN_HIT': jijian_hit,
           'ZHENGREN_MARK': zhengren_mark_damage,
           'ZHENGREN': zhengren,
           'GUJIN_MARK_TARGET': gujin_mark_target,
           'GUJIN_TURN_END': gujin_turn_end,
           'GUJIN_DODGE': gujin_dodge, 'QUMOU': qumou,
           'QUMOU_APPLY': qumou_apply, 'QUMOU_PROHIBIT': qumou_prohibit,
           'YINREN': yinren, 'YINREN_JIANXIONG': yinren_jianxiong,
           'YINREN_XINGSHANG': yinren_xingshang,
           'YINREN_MINGJIAN': yinren_mingjian,
           'DUOQUAN': duoquan, 'DUOQUAN_NULLIFY': duoquan_nullify,
           'DUOQUAN_GAIN': duoquan_gain,
           'HUIXIN_SYNC': huixin_sync, 'JIFENG': jifeng,
           'MIAOBI_PLACE': miaobi_place, 'MIAOBI_RESOLVE': miaobi_resolve,
           'YANZHENG': yanzheng, 'YANZHENG_DAMAGE': yanzheng_damage,
           'YANZHENG_RESET': yanzheng_reset, 'GAOJIE': gaojie,
           'JUEJUE_WATCH': juejue_watch, 'JUEJUE_RESOLVE': juejue_resolve,
           'QINGSHI': qingshi, 'QINGSHI_DRAW': qingshi_draw,
           'JCH_QINGJUE': qingjue, 'JCH_QINGJUE_SKIP': qingjue_skip,
           'WEIMO_ARM': weimo_arm, 'WEIMO_INIT': weimo_init,
           'WEIMO_WATCH': weimo_watch,
           'LANCE': lance}
EXPRESSIONS = {'QINGSHI_READY': qingshi_ready,
               'GAOJIE_PROHIBITED': gaojie_prohibited,
               'MIAOBI_PREPARE': miaobi_prepare,
               'YINREN_LEVEL': yinren_level,
               'DUOQUAN_MATCH': duoquan_match,
               'QUMOU_ACTIVE': qumou_active,
               'QUMOU_LOCKED': qumou_locked,
               'JIJIAN_READY': jijian_ready,
               'ZHENGREN_READY': zhengren_ready,
               'JUXIAN_READY': juxian_ready,
               'ERCAI_XI': ercai_xi, 'ERCAI_JIN': ercai_jin,
               'YIZHI_READY': yizhi_ready,
               'WEIQI_READY': weiqi_ready,
               'WEILUAN_DRAW': weiluan_draw,
               'LIAOCHOU_BONUS': liaochou_slash_bonus,
               'SHIZHU_READY': shizhu_ready}
