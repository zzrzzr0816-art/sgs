"""万象·乾 技能机制。仅本文件负责该卦机制的实现。"""
from .core import RuleError
from .advanced_mechanisms import choose, resource_add

SLASH = ('杀', '火杀', '雷杀')
BASIC = ('杀', '火杀', '雷杀', '闪', '桃', '酒')
JIEYU_NAMES = ('杀', '闪', '桃', '酒')


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _use_event(w, ctx):
    event = ctx.get('event')
    if event is None:
        return None
    use_id = event.payload.get('use_id')
    if not use_id:
        return None
    return next((item for item in w.events if item.event_id == use_id), None)


def _skill_id(w, owner, name):
    template = w.templates[w.players[owner].character.template_id]
    return next((s['skill_id'] for s in template['skills'] if s['name'] == name), None)


def _has_skill(w, owner, name):
    template = w.templates[w.players[owner].character.template_id]
    skill = next((s for s in template['skills'] if s['name'] == name), None)
    if skill is None:
        return False
    return skill['skill_id'] in w.players[owner].character.acquired_skills


def _round_number(w):
    from .active_mechanisms import round_info
    return round_info(w)[0]


def female_count(w):
    return sum(1 for p in _living(w) if w.gender_of(p) == 'female')


# ---------------- 关索 ----------------

def zhengnan(rt, w, ctx, sid, effect):
    """征南：一名角色进入濒死时摸三张，并获得武圣/当先/制蛮之一。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    used = state.setdefault('used', [])
    if target in used:
        return
    template = w.templates[w.players[owner].character.template_id]
    owned = {s['name'] for s in template['skills']
             if s['skill_id'] in w.players[owner].character.acquired_skills}
    options = [name for name in ('武圣', '当先', '制蛮') if name not in owned]
    if not options:
        return
    used.append(target)
    w.draw(owner, 3, reason='zhengnan')
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'name': name} for name in options])
    name = answer.get('name') if isinstance(answer, dict) else None
    if name not in options:
        raise RuleError('征南 requires one of the granted skills')
    skill = next(s for s in template['skills'] if s['name'] == name)
    w.acquire_skill(owner, w.players[owner].character.template_id,
                    skill['skill_id'])


def zhengnan_ready(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid) or {}
    if len(state.get('used') or []) >= len(w.players):
        return False
    template = w.templates[w.players[owner].character.template_id]
    owned = {s['name'] for s in template['skills']
             if s['skill_id'] in w.players[owner].character.acquired_skills}
    return any(name not in owned for name in ('武圣', '当先', '制蛮'))


def dangxian(rt, w, ctx, sid, effect):
    """当先：回合开始从弃牌堆获得一张【杀】。"""
    owner = ctx['owner']
    card = next((uid for uid in w.zones[('DISCARD_PILE', None, None)]
                 if w.effective(uid, 'name', owner) == '杀'), None)
    if card is None:
        return
    w.move_cards([card], 'HAND', owner, reason='dangxian',
                 actor=owner, source_skill=sid)


def zhiman(rt, w, ctx, sid, effect):
    """制蛮：防止伤害并改为获得目标区域一张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if not target or target == owner or target not in w.players:
        return
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', target=target,
                 candidates=pool)
    if uid not in pool:
        raise RuleError('制蛮 requires one card of the target')
    event.payload['amount'] = 0
    w.move_cards([uid], 'HAND', owner, reason='zhiman',
                 actor=owner, source_skill=sid)


# ---------------- 刘琦 ----------------

def wenji(rt, w, ctx, sid, effect):
    """问计：令一名其他角色交给你一张牌，本阶段同名牌不能被响应。"""
    owner = ctx['owner']
    others = [p for p in _living(w) if p != owner]
    candidates = [p for p in others if w.cards_in(p, '手牌')]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('问计 requires a character with hand cards')
    hand = list(w.cards_in(target, '手牌'))
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                 target=target, candidates=hand)
    if uid not in hand:
        raise RuleError('问计 requires one hand card of the target')
    name = w.effective(uid, 'name', owner)
    w.move_cards([uid], 'HAND', owner, reason='wenji',
                 actor=owner, source_skill=sid)
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    state['name'] = name
    state['phase'] = w.phase_state['number']


def wenji_mark(rt, w, ctx, sid, effect):
    """问计：本阶段同名牌使用后不能被其他角色响应。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('phase') != w.phase_state['number']:
        return
    if (event.payload.get('card_view') or {}).get('name') != state.get('name'):
        return
    event.payload['no_response'] = True


def tunjiang(rt, w, ctx, sid, effect):
    """屯江：本回合未指定其他角色为目标的出牌阶段后摸X张。"""
    owner = ctx['owner']
    if tunjiang_ready(w, owner, sid):
        others = [p for p in _living(w) if p != owner]
        w.draw(owner, len(others), reason='tunjiang')


def tunjiang_ready(w, owner, sid):
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START':
            start = index
    for item in w.events[start:]:
        if item.event_type != 'CARD_USE' or item.cancelled or item.source != owner:
            continue
        if any(t != owner for t in (item.payload.get('targets') or [])):
            return False
    return True


# ---------------- 张星彩 ----------------

def shenxian(rt, w, ctx, sid, effect):
    """甚贤：有基本牌进入弃牌堆后摸一张牌（按牌面实体判定）。"""
    event = ctx['event']
    if event.payload.get('reason') == 'shenxian':
        return
    if _shenxian_basic_lost(w, event):
        w.draw(ctx['owner'], 1, reason='shenxian')


def _shenxian_basic_lost(w, event):
    destination = tuple(event.payload.get('to') or ())
    if not destination or destination[0] != 'DISCARD_PILE':
        return False
    reason = str(event.payload.get('reason') or '')
    if 'discard' not in reason and '弃置' not in reason:
        return False
    for uid in event.payload.get('cards') or []:
        card = w.cards.get(uid)
        if card is not None and card.category == '基本牌':
            return True
    return False


def shenxian_ready(w, owner, event):
    return _shenxian_basic_lost(w, event)


def qiangwu(rt, w, ctx, sid, effect):
    """枪舞：弃一张手牌，本回合点数更大的杀不计次数且无距离限制。"""
    owner = ctx['owner']
    cards = ctx['args'].get('cards') or []
    if not cards:
        return
    rank = w.effective(cards[0], 'rank', owner)
    if rank is None:
        return
    w.add_modifier(property='slash_rank_distance', value={'min_rank': rank},
                   player=owner, expires='TURN_END', source_skill=sid)
    w.add_modifier(property='slash_rank_count_exempt',
                   value={'min_rank': rank}, player=owner,
                   expires='TURN_END', source_skill=sid)


# ---------------- 李丰 ----------------

def tunchu_flag(rt, w, ctx, sid, effect):
    state = w.players[ctx['owner']].character.skill_state.setdefault(sid, {})
    state['store'] = True


def tunchu_store(rt, w, ctx, sid, effect):
    """屯储：可将任意张手牌置于武将牌上称为“粮”。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if not state.get('store'):
        return
    state['store'] = False
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=0, max=len(hand))
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or not set(picked) <= set(hand):
        raise RuleError('屯储 requires a subset of hand cards')
    if not picked:
        return
    w.move_cards(picked, 'SPECIAL_ZONE', owner, reason='tunchu',
                 actor=owner, source_skill=sid)
    state['liang'] = list(state.get('liang') or []) + picked


def liang_ban(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid) or {}
    return {'names': list(SLASH)} if state.get('liang') else {'names': []}


def shuliang(rt, w, ctx, sid, effect):
    """输粮：弃一张“粮”，令手牌少于体力的角色摸两张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.source
    if not target or target not in w.players or not w.players[target].alive:
        return
    state = w.players[owner].character.skill_state.get(sid) or {}
    liang = [u for u in (state.get('liang') or []) if w.locate(u)[0] != 'OUT_OF_GAME']
    if not liang:
        return
    uid = liang[0] if len(liang) == 1 else choose(
        w, ctx, sid, 'select_skill_card', candidates=liang)
    if uid not in liang:
        raise RuleError('输粮 requires one stored card')
    w.move_cards([uid], 'DISCARD_PILE', None, reason='shuliang',
                 actor=owner, source_skill=sid)
    state['liang'] = [u for u in liang if u != uid]
    w.draw(target, 2, reason='shuliang')


# ---------------- 王元姬 ----------------

def equipment_colors(w, owner):
    colors = set()
    for uid in w.cards_in(owner, '装备区的牌'):
        color = w.effective(uid, 'color', owner)
        if color:
            colors.add(color)
    return colors


def qianchong_free(w, owner, sid):
    return len(equipment_colors(w, owner)) != 1


def weimu_active(w, owner, sid):
    return 'black' in equipment_colors(w, owner)


def mingzhe_active(w, owner, sid):
    return 'red' in equipment_colors(w, owner)


def shangjian_lost(w, owner):
    """本回合你失去的牌数。"""
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START':
            start = index
    total = 0
    for item in w.events[start:]:
        if item.event_type != 'CARD_MOVE' or item.stage != 'AFTER_CARD_MOVE':
            continue
        for uid, old in (item.payload.get('from') or {}).items():
            if old[0] in ('HAND', 'EQUIPMENT') and old[1] == owner:
                destination = tuple(item.payload.get('to') or ())
                if destination and destination[1] == owner and destination[0] in ('HAND', 'EQUIPMENT'):
                    continue
                total += 1
    return total


def shangjian_draw(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    lost = shangjian_lost(w, owner)
    if 0 < lost <= w.players[owner].hp:
        w.draw(owner, lost, reason='shangjian')


def mingzhe(rt, w, ctx, sid, effect):
    """明哲：回合外因使用/打出/弃置失去红色牌时摸一张牌。"""
    owner = ctx['owner']
    if w.turn_state.get('actor') == owner:
        return
    if not mingzhe_active(w, owner, sid):
        return
    event = ctx['event']
    for uid, old in (event.payload.get('from') or {}).items():
        if old[0] not in ('HAND', 'EQUIPMENT') or old[1] != owner:
            continue
        if uid in w.cards and w.effective(uid, 'color', owner) == 'red':
            w.draw(owner, 1, reason='mingzhe')
            return


def mingzhe_ready(w, owner, sid, event):
    if w.turn_state.get('actor') == owner or not mingzhe_active(w, owner, sid):
        return False
    for uid, old in (event.payload.get('from') or {}).items():
        if old[0] in ('HAND', 'EQUIPMENT') and old[1] == owner \
                and uid in w.cards and w.effective(uid, 'color', owner) == 'red':
            return True
    return False


# ---------------- 诸葛恪 ----------------

def _window(w, window_id):
    return next((item for item in w.response_windows
                 if item.window_id == window_id), None)


def aocai_ready(w, owner, event, start=None):
    if event.payload.get('requested') is None:
        return False
    if w.turn_state.get('actor') == owner:
        return False
    pile = w.zones[('DRAW_PILE', None, None)]
    for uid in pile[:2]:
        if w.effective(uid, 'category', owner) not in ('基本牌',):
            continue
        name = w.effective(uid, 'name', owner)
        requested = event.payload.get('requested')
        if name == requested or (requested in SLASH and name in SLASH):
            return True
    return False


def aocai(rt, w, ctx, sid, effect):
    """傲才：回合外观看牌堆顶两张，可使用或打出其中一张所需基本牌。"""
    owner = ctx['owner']
    event = ctx['event']
    window_id = event.payload.get('window_id')
    window = _window(w, window_id)
    if window is None:
        return
    pile = w.zones[('DRAW_PILE', None, None)]
    cards = list(pile[:2])
    if not cards:
        return
    view = w._new('PRIVATE_VIEW', source=owner,
                  payload={'cards': list(cards), 'visible_to': [owner]},
                  skill=sid)
    w._stage(view, 'PRIVATE_VIEW')
    w._end(view)
    requested = event.payload.get('requested')
    usable = [uid for uid in cards
              if w.effective(uid, 'category', owner) == '基本牌'
              and (w.effective(uid, 'name', owner) == requested
                   or (requested in SLASH
                       and w.effective(uid, 'name', owner) in SLASH))]
    if not usable:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'use'}, {'mode': 'skip'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'use':
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=usable,
                 target=owner)
    if uid not in usable:
        raise RuleError('傲才 requires a usable basic card')
    w.move_cards([uid], 'HAND', owner, reason='aocai',
                 actor=owner, source_skill=sid)
    # 引擎不允许在 RESPONSE_WINDOW_OPEN 触发器内直接 respond；牌已入手，
    # 由决策层在窗口的合法动作里正常打出/使用。


def duwu_ready(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('disabled_turn') == w.turn_state['number']:
        return False
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    for pid in _living(w):
        if pid == owner:
            continue
        if w.distance(owner, pid) > w.attack_range(owner):
            continue
        if len(pool) >= max(1, w.players[pid].hp):
            return True
    return False


def duwu(rt, w, ctx, sid, effect):
    """黩武：弃置X张牌（X为目标体力且至少1）对其造成1点伤害。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('黩武 requires a living other target')
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    amount = max(1, w.players[target].hp)
    if len(pool) < amount:
        raise RuleError('黩武 requires X cards')
    answer = choose(w, ctx, sid, 'select_cards', candidates=pool,
                    min=amount, max=amount)
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or len(picked) != amount \
            or not set(picked) <= set(pool):
        raise RuleError('黩武 requires discarding X cards')
    w.move_cards(picked, 'DISCARD_PILE', None, reason='discard',
                 actor=owner, source_skill=sid)
    before = w.players[target].hp
    w.damage(owner, target, 1, skill=sid)
    if before > 0 and w.players[target].hp <= 0:
        w.lose_hp(owner, 1, source=owner)
        state = w.players[owner].character.skill_state.setdefault(sid, {})
        state['disabled_turn'] = w.turn_state['number']


# ---------------- 霍峻 ----------------

def sidai_ready(w, owner):
    return any(w.effective(uid, 'category', owner) == '基本牌'
               for uid in w.cards_in(owner, '手牌'))


def sidai(rt, w, ctx, sid, effect):
    """伺怠：将所有基本手牌当作一张无次数限制的普通杀使用。"""
    owner = ctx['owner']
    cards = [uid for uid in w.cards_in(owner, '手牌')
             if w.effective(uid, 'category', owner) == '基本牌']
    if not cards:
        return
    candidates = [p for p in _living(w)
                  if p != owner and w.slash_reach_ok(owner, p)]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('伺怠 requires a legal slash target')
    names = {w.effective(uid, 'name', owner) for uid in cards}
    virtual = w.virtual_card('杀', list(cards))
    virtual.update(source_skill=sid, category='基本牌',
                   rank_verification='pending')
    if '酒' in names:
        virtual['damage_bonus'] = 1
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
    state.update({'use_id': use_id, 'target': target, 'tao': '桃' in names,
                  'shan': '闪' in names})


def sidai_bonus(rt, w, ctx, sid, effect):
    """伺怠：【酒】令此杀伤害+1（已由虚拟牌 damage_bonus 处理）。"""
    return


def sidai_maxhp(rt, w, ctx, sid, effect):
    """伺怠：【桃】令受伤角色扣减1点体力上限。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if not state.get('use_id'):
        return
    if event.source != owner or event.target != state.get('target'):
        return
    if not state.get('tao'):
        return
    state['tao'] = False
    w.change_max_hp(event.target, -1)


def sidai_clear(rt, w, ctx, sid, effect):
    """伺怠：此杀结算结束后清理临时状态。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('use_id') == event.event_id:
        w.players[owner].character.skill_state.pop(sid, None)


def sidai_cost(rt, w, ctx, sid, effect):
    """伺怠：【闪】令目标须弃置一张基本牌方可响应此杀。"""
    owner = ctx['owner']
    event = ctx['event']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if not state.get('shan'):
        return
    window = _window(w, event.payload.get('window_id'))
    if window is None or window.responder != state.get('target'):
        return
    if event.payload.get('requested') not in ('闪',):
        return
    basics = [uid for uid in w.cards_in(window.responder, '手牌')
              if w.effective(uid, 'category', window.responder) == '基本牌']
    state['shan'] = False
    if not basics:
        window.valid_responses = []
        window.allow_pass = True


def jieyu(rt, w, ctx, sid, effect):
    """竭御：从弃牌堆随机获得X个牌名各一张（X=3-上次后成为伤害牌目标次数，至少1）。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    count = int(state.get('hits') or 0)
    amount = max(1, 3 - count)
    names = list(w.rng.sample(JIEYU_NAMES, min(amount, len(JIEYU_NAMES))))
    for name in names:
        card = next((uid for uid in w.zones[('DISCARD_PILE', None, None)]
                     if w.effective(uid, 'name', owner) == name), None)
        if card is not None:
            w.move_cards([card], 'HAND', owner, reason='jieyu',
                         actor=owner, source_skill=sid)
    state['hits'] = 0


def jieyu_hit(rt, w, ctx, sid, effect):
    """竭御：统计成为其他角色伤害类卡牌目标的次数。"""
    owner = ctx['owner']
    event = ctx['event']
    if event.source == owner:
        return
    name = (event.payload.get('card_view') or {}).get('name')
    if name not in SLASH + ('决斗', '南蛮入侵', '万箭齐发', '火攻'):
        return
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    state['hits'] = int(state.get('hits') or 0) + 1


# ---------------- 鲍三娘 ----------------

def wuniang(rt, w, ctx, sid, effect):
    """武娘：使用/打出杀后获得一名其他角色区域一张牌，其摸一张，
    姓名含“关索”的角色摸一张。"""
    owner = ctx['owner']
    others = [p for p in _living(w)
              if p != owner and w.cards_in_zones(p, ['HAND', 'EQUIPMENT', 'JUDGE'])]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('武娘 requires a character with cards')
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
    uid = choose(w, ctx, sid, 'select_skill_card', target=target,
                 candidates=pool)
    if uid not in pool:
        raise RuleError('武娘 requires one card of the target')
    w.move_cards([uid], 'HAND', owner, reason='wuniang',
                 actor=owner, source_skill=sid)
    w.draw(target, 1, reason='wuniang')
    for pid in _living(w):
        if '关索' in w.players[pid].character.template_id:
            w.draw(pid, 1, reason='wuniang')


def xushen(rt, w, ctx, sid, effect):
    """许身：脱离濒死后回复1点体力；若关索不在场，可令一名其他角色
    用关索替换武将牌并摸三张牌。"""
    owner = ctx['owner']
    w.recover(owner, 1, source=owner)
    if any('关索' in w.players[p].character.template_id for p in _living(w)):
        return
    others = [p for p in _living(w) if p != owner]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('许身 requires another living character')
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                    options=[{'mode': 'yes'}, {'mode': 'no'}])
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'yes':
        return
    w.replace_character_identity(target, '万象/乾/关索')
    w.standard_runtime.install(w, target)
    w.draw(target, 3, reason='xushen')


def zhennan(rt, w, ctx, sid, effect):
    """镇南：成为多目标锦囊牌的目标后，可对一名其他角色造成1点伤害。"""
    owner = ctx['owner']
    others = [p for p in _living(w) if p != owner]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('镇南 requires another living character')
    w.damage(owner, target, 1, skill=sid)


def _zhennan_ready(w, ctx, args):
    event = ctx.get('event')
    if event is None:
        return False
    use = None
    if event.payload.get('use_id'):
        use = next((item for item in w.events
                    if item.event_id == event.payload.get('use_id')), None)
    view = ((use.payload.get('card_view') if use else None)
            or event.payload.get('card_view') or {})
    targets = ((use.payload.get('targets') if use else None)
               or event.payload.get('targets') or [])
    return view.get('category') == '锦囊牌' and len(targets) > 1


def zhennan_ready(w, owner):
    event = None
    return True


# ---------------- 邓芝 ----------------

def jimeng_ready(w, owner):
    if len(w.cards_in(owner, '手牌')) + 1 < w.players[owner].hp:
        return False
    return any(p != owner and w.players[p].alive
               and w.cards_in_zones(p, ['HAND', 'EQUIPMENT', 'JUDGE'])
               for p in w.players)


def jimeng(rt, w, ctx, sid, effect):
    """急盟：获得一名其他角色一张牌，然后交给其X张牌（X为当前体力值）。"""
    owner = ctx['owner']
    others = [p for p in _living(w) if p != owner
              and w.cards_in_zones(p, ['HAND', 'EQUIPMENT', 'JUDGE'])]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('急盟 requires a character with cards')
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
    uid = choose(w, ctx, sid, 'select_skill_card', target=target,
                 candidates=pool)
    if uid not in pool:
        raise RuleError('急盟 requires one card of the target')
    w.move_cards([uid], 'HAND', owner, reason='jimeng',
                 actor=owner, source_skill=sid)
    hand = list(w.cards_in(owner, '手牌'))
    give = min(w.players[owner].hp, len(hand))
    if not give:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=hand,
                    min=give, max=give)
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or len(picked) != give \
            or not set(picked) <= set(hand):
        raise RuleError('急盟 requires giving exactly X cards')
    w.move_cards(picked, 'HAND', target, reason='jimeng',
                 actor=owner, source_skill=sid)


def shuaiyan_ready(w, owner):
    return len(w.cards_in(owner, '手牌')) > 1


def shuaiyan(rt, w, ctx, sid, effect):
    """率言：弃牌阶段开始展示所有手牌，令一名其他角色交给你一张牌。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    if len(hand) <= 1:
        return
    view = w._new('CARD_REVEAL', source=owner,
                  payload={'cards': list(hand), 'visible_to': list(w.players)},
                  skill=sid)
    w._stage(view, 'CARD_REVEALED')
    w._end(view)
    others = [p for p in _living(w) if p != owner and w.cards_in(p, '手牌')]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('率言 requires a character with hand cards')
    pool = list(w.cards_in(target, '手牌'))
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                 target=target, candidates=pool)
    if uid not in pool:
        raise RuleError('率言 requires one hand card of the target')
    w.move_cards([uid], 'HAND', owner, reason='shuaiyan',
                 actor=owner, source_skill=sid)


EFFECTS = {
    'ZHENGNAN': zhengnan, 'DANGXIAN': dangxian, 'ZHIMAN': zhiman,
    'WENJI': wenji, 'WENJI_MARK': wenji_mark, 'TUNJIANG': tunjiang,
    'SHENXIAN': shenxian, 'QIANGWU': qiangwu,
    'TUNCHU_FLAG': tunchu_flag, 'TUNCHU_STORE': tunchu_store,
    'SHULIANG': shuliang,
    'SHANGJIAN': shangjian_draw, 'MINGZHE': mingzhe,
    'AOCAI': aocai, 'DUWU': duwu,
    'SIDAI': sidai, 'SIDAI_BONUS': sidai_bonus, 'SIDAI_MAXHP': sidai_maxhp,
    'SIDAI_CLEAR': sidai_clear,
    'SIDAI_COST': sidai_cost, 'JIEYU': jieyu, 'JIEYU_HIT': jieyu_hit,
    'WUNIANG': wuniang, 'XUSHEN': xushen, 'ZHENNAN': zhennan,
    'JIMENG': jimeng, 'SHUAIYAN': shuaiyan,
}

EXPRESSIONS = {
    'FEMALE_COUNT': lambda w, ctx, args: female_count(w),
    'ZHENGNAN_READY': lambda w, ctx, args: zhengnan_ready(w, args[0], args[1]),
    'WENJI_NAME': lambda w, ctx, args: (
        (w.players[args[0]].character.skill_state.get(args[1]) or {}).get(
            'phase') == w.phase_state['number']
        and (w.players[args[0]].character.skill_state.get(args[1]) or {}).get(
            'name') == args[2]),
    'TUNJIANG_READY': lambda w, ctx, args: tunjiang_ready(w, args[0], args[1]),
    'SHENXIAN_READY': lambda w, ctx, args: shenxian_ready(
        w, args[0], ctx['event']),
    'LIANG_BAN': lambda w, ctx, args: liang_ban(w, args[0], args[1]),
    'LIANG_COUNT': lambda w, ctx, args: len(
        (w.players[args[0]].character.skill_state.get(args[1]) or {}).get(
            'liang') or []),
    'QIANCHONG_FREE': lambda w, ctx, args: qianchong_free(w, args[0], args[1]),
    'WEIMU_ACTIVE': lambda w, ctx, args: weimu_active(w, args[0], args[1]),
    'MINGZHE_READY': lambda w, ctx, args: mingzhe_ready(
        w, args[0], args[1], ctx['event']),
    'SHANGJIAN_LOST': lambda w, ctx, args: shangjian_lost(w, args[0]),
    'AOCAI_READY': lambda w, ctx, args: aocai_ready(
        w, args[0], ctx['event'], None),
    'DUWU_READY': lambda w, ctx, args: duwu_ready(w, args[0], args[1]),
    'SIDAI_READY': lambda w, ctx, args: sidai_ready(w, args[0]),
    'TARGET_HAS_CARDS': lambda w, ctx, args: bool(
        ctx['event'].target and ctx['event'].target in w.players
        and w.cards_in_zones(ctx['event'].target,
                             ['HAND', 'EQUIPMENT', 'JUDGE'])),
    'WENJI_READY': lambda w, ctx, args: any(
        p != args[0] and w.players[p].alive and w.cards_in(p, '手牌')
        for p in w.players),
    'SHANGJIAN_READY': lambda w, ctx, args: (
        0 < shangjian_lost(w, args[0]) <= w.players[args[0]].hp),
    'ZHENNAN_READY': lambda w, ctx, args: _zhennan_ready(w, ctx, args),
    'JIMENG_READY': lambda w, ctx, args: jimeng_ready(w, args[0]),
    'SHUAIYAN_READY': lambda w, ctx, args: shuaiyan_ready(w, args[0]),
    'SHULIANG_READY': lambda w, ctx, args: bool(
        (w.players[args[0]].character.skill_state.get(args[1]) or {}).get(
            'liang')) and (ctx['event'].source or args[0]) in w.players
        and w.players[ctx['event'].source].alive
        and len(w.cards_in(ctx['event'].source, '手牌'))
        < w.players[ctx['event'].source].hp,
}
