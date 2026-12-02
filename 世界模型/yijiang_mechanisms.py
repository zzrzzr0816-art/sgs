"""一将成名系列机制原语（仅参数化执行原语，不做武将名分派）。"""
from .core import RuleError, Zone
from .advanced_mechanisms import choose

SLASH = ('杀', '火杀', '雷杀')
EQUIPMENT = ('武器', '防具', '坐骑（-1）', '坐骑（+1）', '宝物')


def qiaomeng(rt, w, ctx, sid, node):
    """趫猛：弃置目标一张牌；若为装备牌则改为获得之。"""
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
        raise RuleError('趫猛 must choose one card of the target')
    category = w.effective(uid, 'category', target)
    if category in EQUIPMENT:
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    else:
        w.move_cards([uid], Zone.DISCARD_PILE, reason='discard',
                     actor=owner, source_skill=sid)


def _hand_count(w, pid):
    return len(w.cards_in(pid, '手牌'))


def anxu_base(rt, w, ctx, sid, node):
    """安恤（一将基础版）：选两名手牌数不同的其他角色，手牌多者交给少者一张手牌；
    然后若两者手牌数相等，你摸一张牌或回复1点体力。"""
    owner = ctx['owner']
    targets = ctx['args'].get('target')
    if not isinstance(targets, list) or len(targets) != 2:
        raise RuleError('安恤 requires exactly two other targets')
    a, b = targets
    if any(t not in w.players or not w.players[t].alive or t == owner
           for t in targets):
        raise RuleError('安恤 requires two living other characters')
    if _hand_count(w, a) == _hand_count(w, b):
        raise RuleError('安恤 requires different hand counts')
    high, low = (a, b) if _hand_count(w, a) > _hand_count(w, b) else (b, a)
    pool = w.cards_in(high, '手牌')
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool, target=high)
    if uid not in pool:
        raise RuleError('安恤 requires one hand card from the high-hand target')
    w.move_cards([uid], Zone.HAND, low, reason='give', actor=high,
                 source_skill=sid)
    if _hand_count(w, high) == _hand_count(w, low):
        answer = choose(w, ctx, sid, 'choose_mode', target=owner,
                        options=[{'mode': 'draw'}, {'mode': 'recover'}])
        mode = answer.get('mode') if isinstance(answer, dict) else None
        if mode == 'draw':
            w.draw(owner, 1, reason='anxu')
        elif mode == 'recover':
            w.recover(owner, 1, source=owner)
        else:
            raise RuleError('安恤 requires draw or recover choice')


def any_other_no_hand(w, ctx, args):
    owner = ctx['owner']
    return any(pid != owner and w.players[pid].alive
               and not w.cards_in(pid, '手牌') for pid in w.players)


def juece_base(rt, w, ctx, sid, node):
    """绝策（一将基础版）：结束阶段，可以对一名没有手牌的其他角色造成1点伤害。"""
    owner = ctx['owner']
    candidates = [pid for pid in w.seat_order
                  if pid != owner and w.players[pid].alive
                  and not w.cards_in(pid, '手牌')]
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('绝策 must choose a handless other character')
    w.damage(owner, target, 1, skill=sid)


def miejie_base(rt, w, ctx, sid, node):
    """灭计（一将基础版）：将一张黑色锦囊牌置于牌堆顶并选择一名其他角色；
    该角色弃置一张锦囊牌，或依次弃置两张非锦囊牌（不足则只需弃1张）。"""
    owner = ctx['owner']
    pool = [uid for uid in w.cards_in(owner, '手牌')
            if w.effective(uid, 'color', owner) == 'black'
            and w.effective(uid, 'category', owner) == '锦囊牌']
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('灭计 requires a black trick card in hand')
    w.move_cards([uid], Zone.DRAW_PILE, None, top=True, reason='miejie_top',
                 actor=owner, source_skill=sid)
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        return
    hand = list(w.cards_in(target, '手牌'))
    tricks = [u for u in hand if w.effective(u, 'category', target) == '锦囊牌']
    others = [u for u in hand if w.effective(u, 'category', target) != '锦囊牌']
    discard = min(2, len(others))
    options = [{'mode': 'non_trick'}] if discard else []
    if tricks:
        options.insert(0, {'mode': 'trick'})
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target, target=target,
                    options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'trick':
        picked = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                        target=target, candidates=tricks)
        if picked not in tricks:
            raise RuleError('灭计 requires one trick card of the target')
        w.move_cards([picked], Zone.DISCARD_PILE, None, reason='discard',
                     actor=target, source_skill=sid)
    elif mode == 'non_trick':
        picked = choose(w, ctx, sid, 'select_cards', choice_owner=target,
                        target=target, candidates=others,
                        min=discard, max=discard)
        cards = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(cards, list) or len(cards) != discard \
                or not set(cards) <= set(others):
            raise RuleError('灭计 requires discarding non-trick cards')
        w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                     actor=target, source_skill=sid)


def pingkou_base(rt, w, ctx, sid, node):
    """平寇（一将基础版）：回合结束后对至多X名其他角色各造成1点伤害
    （X为本回合跳过的阶段数），不获得装备牌。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault('pingkou', {})
    count = int(state.pop('pending', 0) or 0)
    if count <= 0 or not w.players[owner].alive:
        return
    candidates = [pid for pid in w.seat_order
                  if pid != owner and w.players[pid].alive]
    picked = []
    while candidates and len(picked) < count:
        pool = [pid for pid in candidates if pid not in picked]
        if not pool:
            break
        options = [{'target': pid} for pid in pool] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        if target not in pool:
            raise RuleError('平寇 requires an enumerated target')
        picked.append(target)
    for target in picked:
        w.damage(owner, target, 1, skill=sid)


def yanyu_reforge(rt, w, ctx, sid, node):
    """燕语：重铸一张【杀】（弃置并摸一张），记入本回合重铸次数。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if len(cards) != 1:
        raise RuleError('燕语 requires exactly one slash card')
    uid = cards[0]
    if w.locate(uid)[:2] != ('HAND', owner):
        raise RuleError('燕语 requires an own hand card')
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='reforge',
                 actor=owner, source_skill=sid)
    w.draw(owner, 1, reason='yanyu')
    state = w.players[owner].character.skill_state.setdefault('yanyu', {})
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['count'] = 0
    state['count'] = int(state.get('count') or 0) + 1


def _gender(w, pid):
    character = w.players[pid].character
    if getattr(character, 'gender_override', None):
        return character.gender_override
    template = w.templates.get(character.template_id) or {}
    return (template.get('base_state') or {}).get('gender')


def yanyu_reward(rt, w, ctx, sid, node):
    """燕语：出牌阶段结束时，可以令一名男性角色摸X张牌（X为重铸次数，至多2）。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault('yanyu', {})
    count = min(2, int(state.get('count') or 0))
    if count <= 0:
        return
    state['count'] = 0
    candidates = [pid for pid in w.seat_order
                  if w.players[pid].alive and pid != owner
                  and _gender(w, pid) == 'male']
    if not candidates:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('燕语 requires an enumerated male character')
    w.draw(target, count, reason='yanyu')


def not_max_hand(w, ctx, args):
    owner = ctx['owner']
    mine = len(w.cards_in(owner, '手牌'))
    others = [len(w.cards_in(pid, '手牌')) for pid in w.players
              if pid != owner and w.players[pid].alive]
    return not others or mine < max(others)


def qieting_base_mark(rt, w, ctx, sid, node):
    """窃听（一将基础版）：记录每个角色本回合是否对另一名角色造成过伤害。"""
    owner = ctx['owner']
    event = ctx['event']
    source = event.source
    target = event.target
    if source in (None, owner) or target == source:
        return
    state = w.players[owner].character.skill_state.setdefault('qieting_base', {})
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['damaged'] = []
    if source not in state['damaged']:
        state['damaged'].append(source)


def qieting_base(rt, w, ctx, sid, node):
    """窃听（一将基础版）：其他角色回合结束时，若其本回合未对另一名角色
    造成过伤害，你可以三选一：获得其一张手牌/获得其装备/摸一张牌。"""
    owner = ctx['owner']
    other = ctx['event'].source
    if other in (None, owner) or other not in w.players:
        return
    if not w.players[other].alive or not w.players[owner].alive:
        return
    state = w.players[owner].character.skill_state.setdefault('qieting_base', {})
    if state.get('turn') == w.turn_state['number'] and other in state.get('damaged', []):
        return
    hand = sorted(w.cards_in(other, '手牌'))
    equip = sorted(w.cards_in(other, '装备区的牌'))
    options = []
    if hand:
        options.append({'mode': 1})
    if equip:
        options.append({'mode': 2})
    options.append({'mode': 3})
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1 and hand:
        uid = w.rng.choice(hand)
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    elif mode == 2 and equip:
        uid = w.rng.choice(equip)
        w.move_cards([uid], Zone.EQUIPMENT, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    elif mode == 3:
        w.draw(owner, 1, reason='qieting')
    else:
        raise RuleError('窃听 requires an available option')


def xianzhou_base(rt, w, ctx, sid, node):
    """献州（一将基础版）：将装备区所有牌交给一名其他角色，然后该角色
    选择一项：1.令你回复X点体力；2.对其攻击范围内至多X名角色各造成1点伤害。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
        raise RuleError('献州 requires another living character')
    equip = list(w.cards_in(owner, '装备区的牌'))
    count = len(equip)
    if equip:
        w.move_cards(equip, Zone.HAND, target, reason='xianzhou_give',
                     actor=owner, source_skill=sid)
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                    target=target, options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        w.recover(owner, count, source=owner)
        return
    if mode != 2:
        raise RuleError('献州 requires mode 1 or mode 2')
    if count <= 0:
        return
    victims = [pid for pid in w.seat_order
               if pid != target and w.players[pid].alive
               and w.distance(target, pid) <= w.attack_range(target)]
    picked = []
    while victims and len(picked) < count:
        pool = [pid for pid in victims if pid not in picked]
        if not pool:
            break
        options = [{'target': pid} for pid in pool] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                        target=target, options=options)
        pick = answer.get('target') if isinstance(answer, dict) else None
        if pick is None:
            break
        if pick not in pool:
            raise RuleError('献州 requires an enumerated target')
        picked.append(pick)
    for victim in picked:
        w.damage(target, victim, 1, skill=sid)


NORMAL_TRICKS = ['过河拆桥', '顺手牵羊', '决斗', '无中生有', '南蛮入侵',
                 '万箭齐发', '桃园结义', '五谷丰登', '借刀杀人', '火攻',
                 '铁索连环', '无懈可击']
TARGETED_TRICKS = {'过河拆桥', '顺手牵羊', '决斗', '借刀杀人', '火攻',
                   '铁索连环'}


def qice(rt, w, ctx, sid, node):
    """奇策：将所有手牌当任意一张普通锦囊牌使用。"""
    owner = ctx['owner']
    material = list(w.cards_in(owner, '手牌'))
    if not material:
        return
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'name': name} for name in NORMAL_TRICKS])
    name = answer.get('name') if isinstance(answer, dict) else None
    if name not in NORMAL_TRICKS:
        raise RuleError('奇策 requires a normal trick name')
    targets = []
    if name in TARGETED_TRICKS:
        candidates = [pid for pid in w.seat_order
                      if pid != owner and w.players[pid].alive]
        if candidates:
            pick = choose(w, ctx, sid, 'select_player', candidates=candidates,
                          allow_none=True)
            if pick is not None:
                targets = [pick]
    virtual = w.virtual_card(name, list(material))
    virtual.update(source_skill=sid, category='锦囊牌',
                   rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'name': name, 'authorized_stage': 'SKILL_REQUEST'}
    try:
        try:
            w.use_card(owner, virtual, targets)
        except RuleError:
            return
    finally:
        w._active_skill_use_permission = previous


def zhiyu(rt, w, ctx, sid, node):
    """智愚：受到伤害后摸一张牌并展示手牌；若颜色均相同，伤害来源弃一张手牌。"""
    owner = ctx['owner']
    event = ctx['event']
    w.draw(owner, 1, reason='zhiyu')
    hand = list(w.cards_in(owner, '手牌'))
    if hand:
        reveal = w._new('CARD_REVEAL', source=owner,
                        payload={'cards': list(hand), 'visible_to': list(w.players),
                                 'hand_owner': owner, 'full_hand': True}, skill=sid)
        w._stage(reveal, 'CARD_REVEALED')
        w._end(reveal)
    colors = {w.effective(uid, 'color', owner) for uid in hand}
    if len(colors) != 1:
        return
    source = getattr(event, 'source', None)
    if source in (None, owner) or not w.players[source].alive:
        return
    pool = list(w.cards_in(source, '手牌'))
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=source,
                 target=source, candidates=pool)
    if uid not in pool:
        raise RuleError('智愚 requires one hand card of the damage source')
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard',
                 actor=source, source_skill=sid)


def shenxing(rt, w, ctx, sid, node):
    """慎行：弃置X张牌摸一张（X为本阶段发动此技能的次数，从1开始）。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    state = w.players[owner].character.skill_state.setdefault('shenxing', {})
    if state.get('phase') != w.phase_state['number']:
        state['phase'] = w.phase_state['number']
        state['count'] = 0
    need = int(state.get('count') or 0) + 1
    if len(cards) != need:
        raise RuleError('慎行 requires X cards (X = this phase activation count)')
    w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)
    w.draw(owner, 1, reason='shenxing')
    state['count'] = need


def bingyi(rt, w, ctx, sid, node):
    """秉壹：结束阶段展示所有手牌；颜色均相同则令至多X名角色各摸一张牌。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    if hand:
        reveal = w._new('CARD_REVEAL', source=owner,
                        payload={'cards': list(hand), 'visible_to': list(w.players),
                                 'hand_owner': owner, 'full_hand': True}, skill=sid)
        w._stage(reveal, 'CARD_REVEALED')
        w._end(reveal)
    colors = {w.effective(uid, 'color', owner) for uid in hand}
    if not hand or len(colors) != 1:
        return
    limit = len(hand)
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    picked = []
    while picked.__len__() < limit:
        pool = [pid for pid in candidates if pid not in picked]
        if not pool:
            break
        options = [{'target': pid} for pid in pool] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        if target not in pool:
            raise RuleError('秉壹 requires an enumerated target')
        picked.append(target)
    for pid in picked:
        w.draw(pid, 1, reason='bingyi')


def gongqi_base(rt, w, ctx, sid, node):
    """弓骑（一将基础版）：弃置一张牌，本阶段攻击范围无限；
    若弃置的是装备牌，可以弃置一名其他角色的一张牌。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if len(cards) != 1:
        raise RuleError('弓骑 requires exactly one card')
    uid = cards[0]
    w.modifiers.append(__import__('世界模型.core', fromlist=['Modifier']).Modifier(
        property='attack_range', value=99, operation='SET', player=owner,
        expires='PHASE_END', source_skill=sid))
    category = w.effective(uid, 'category', owner)
    if category not in ('武器', '防具', '坐骑（-1）', '坐骑（+1）'):
        return
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('弓骑 requires an enumerated target')
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    card = choose(w, ctx, sid, 'select_skill_card', candidates=pool, target=target)
    if card not in pool:
        raise RuleError('弓骑 requires one card of the target')
    w.move_cards([card], Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)


def jiefan_base(rt, w, ctx, sid, node):
    """解烦（一将基础版）：选择一名角色；所有角色各选择弃置一张武器牌，
    或令该角色摸一张牌。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        raise RuleError('解烦 requires a living character')
    order = list(w.seat_order)
    start = order.index(owner)
    sequence = [order[(start + i) % len(order)] for i in range(len(order))]
    for pid in sequence:
        if not w.players[pid].alive:
            continue
        weapons = [uid for uid in w.cards_in_zones(pid, ['HAND', 'EQUIPMENT'])
                   if w.effective(uid, 'category', pid) == '武器']
        options = [{'mode': 'draw'}]
        if weapons:
            options.insert(0, {'mode': 'weapon'})
        answer = choose(w, ctx, sid, 'choose_mode', choice_owner=pid,
                        target=pid, options=options)
        mode = answer.get('mode') if isinstance(answer, dict) else None
        if mode == 'weapon':
            uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=pid,
                         target=pid, candidates=weapons)
            if uid not in weapons:
                raise RuleError('解烦 requires one weapon card')
            w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard',
                         actor=pid, source_skill=sid)
        else:
            w.draw(target, 1, reason='jiefan')


def chengxiang(rt, w, ctx, sid, node):
    """称象：亮出牌堆顶四张，获得其中任意张点数之和不大于13的牌。"""
    owner = ctx['owner']
    deck = list(w.zones[('DRAW_PILE', None, None)][:4])
    if not deck:
        return
    reveal = w._new('CARD_REVEAL', source=owner,
                    payload={'cards': list(deck), 'visible_to': list(w.players),
                             'reveal_from': 'DRAW_PILE'}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    answer = choose(w, ctx, sid, 'select_cards', candidates=deck,
                    min=0, max=len(deck))
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or any(uid not in deck for uid in picked):
        raise RuleError('称象 requires a subset of the revealed cards')
    total = sum(int(w.effective(uid, 'rank', owner)) for uid in picked)
    if total > 13:
        raise RuleError('称象 requires rank sum <= 13')
    if picked:
        w.move_cards(picked, Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    rest = [uid for uid in deck if uid not in picked]
    if rest:
        w.move_cards(rest, Zone.DISCARD_PILE, None, reason='chengxiang_rest',
                     actor=owner, source_skill=sid)


def renxin_transfer(rt, w, ctx, sid, node):
    """仁心：将其他角色受到的致命伤害转移给自己。"""
    owner = ctx['owner']
    event = ctx['event']
    victim = event.target
    if victim in (None, owner) or victim not in w.players:
        return
    transfer = w._new('DAMAGE_TRANSFER', victim, owner,
                      {'damage_event': event.event_id, 'old_target': victim},
                      skill=sid)
    event.target = owner
    event.payload.setdefault('transfer_history', []).append(
        {'from': victim, 'to': owner, 'skill': sid})
    w._stage(transfer, 'DAMAGE_TRANSFERRED')
    w._end(transfer)


def zongxuan(rt, w, ctx, sid, node):
    """纵玄：你的牌因弃置进入弃牌堆后，可以将其中任意张置于牌堆顶。"""
    owner = ctx['owner']
    event = ctx['event']
    payload = event.payload or {}
    moved = list(payload.get('cards') or [])
    origin = payload.get('from') or {}
    own = [uid for uid in moved
           if (origin.get(uid) or [None, None])[1] == owner]
    if not own:
        return
    answer = choose(w, ctx, sid, 'select_cards', candidates=own,
                    min=0, max=len(own))
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or any(uid not in own for uid in picked):
        raise RuleError('纵玄 requires a subset of the discarded cards')
    if picked:
        w.move_cards(picked, Zone.DRAW_PILE, None, top=True,
                     reason='zongxuan_top', actor=owner, source_skill=sid)


def zhiyan(rt, w, ctx, sid, node):
    """直言：令一名角色摸一张牌并展示；装备牌则其使用并回复1点体力，
    否则你摸一张牌。"""
    owner = ctx['owner']
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('直言 requires a living character')
    deck = list(w.zones[('DRAW_PILE', None, None)])
    if not deck:
        return
    uid = deck[0]
    w.draw(target, 1, reason='zhiyan')
    if w.locate(uid)[:2] != ('HAND', target):
        uid = w.cards_in(target, '手牌')[-1]
    revealed = w._new('CARD_REVEAL', source=target,
                      payload={'cards': [uid], 'visible_to': list(w.players),
                               'hand_owner': target}, skill=sid)
    w._stage(revealed, 'CARD_REVEALED')
    w._end(revealed)
    if w.effective(uid, 'category', target) == '装备牌' or \
            w.effective(uid, 'category', target) in ('武器', '防具',
                                                    '坐骑（-1）', '坐骑（+1）'):
        w.move_cards([uid], Zone.EQUIPMENT, target, reason='zhiyan_equip',
                     actor=target, source_skill=sid)
        w.recover(target, 1, source=owner)
    else:
        w.draw(owner, 1, reason='zhiyan')


def qingxi(rt, w, ctx, sid, node):
    """倾袭：对他人造成伤害时，令其选择弃置等同攻击范围张数手牌并卸下你的武器，
    或令此伤害+1。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if event.source != owner or target in (None, owner):
        return
    attack = max(1, int(w.attack_range(owner)))
    hand = list(w.cards_in(target, '手牌'))
    weapon = w.players[owner].equipment_slots.get('weapon')
    options = [{'mode': 2}]
    if weapon and len(hand) >= attack:
        options.insert(0, {'mode': 1})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=target,
                    target=target, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        picked = choose(w, ctx, sid, 'select_cards', choice_owner=target,
                        target=target, candidates=hand, min=attack, max=attack)
        cards = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(cards, list) or len(cards) != attack \
                or not set(cards) <= set(hand):
            raise RuleError('倾袭 requires discarding attack-range cards')
        w.move_cards(cards, Zone.DISCARD_PILE, None, reason='discard',
                     actor=target, source_skill=sid)
        w.move_cards([weapon], Zone.DISCARD_PILE, None, reason='discard',
                     actor=owner, source_skill=sid)
    elif mode == 2:
        event.payload['amount'] = int(event.payload.get('amount') or 1) + 1
    else:
        raise RuleError('倾袭 requires mode 1 or mode 2')


def huituo(rt, w, ctx, sid, node):
    """恢拓：受到伤害后，令一名角色判定；红色回复1点体力，黑色摸X张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    candidates = [pid for pid in w.seat_order if w.players[pid].alive]
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('恢拓 requires a living character')
    result = w.judge(target, purpose={'kind': 'skill', 'source_skill': sid})
    color = (result or {}).get('color')
    if color == 'red':
        w.recover(target, 1, source=owner)
    else:
        x = int(event.payload.get('final_amount')
                or event.payload.get('amount') or 1)
        w.draw(target, max(1, x), reason='huituo')


def mingjian(rt, w, ctx, sid, node):
    """明鉴：出牌阶段限一次，将所有手牌交给一名其他角色；
    其下回合手牌上限+1、出杀次数上限+1。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive or target == owner:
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


def huaiyi(rt, w, ctx, sid, node):
    """怀异：展示所有手牌，弃置其中一种颜色的牌，然后获得至多X名其他角色
    各一张牌（X为弃置的手牌数）。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    reveal = w._new('CARD_REVEAL', source=owner,
                    payload={'cards': list(hand), 'visible_to': list(w.players),
                             'hand_owner': owner, 'full_hand': True}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    reds = [uid for uid in hand if w.effective(uid, 'color', owner) == 'red']
    blacks = [uid for uid in hand if w.effective(uid, 'color', owner) == 'black']
    options = []
    if reds:
        options.append({'color': 'red', 'count': len(reds)})
    if blacks:
        options.append({'color': 'black', 'count': len(blacks)})
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    color = answer.get('color') if isinstance(answer, dict) else None
    if color not in ('red', 'black'):
        raise RuleError('怀异 requires discarding one color')
    discarded = reds if color == 'red' else blacks
    w.move_cards(discarded, Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)
    x = len(discarded)
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    gained = 0
    while gained < x and others:
        pool = [pid for pid in others if pid not in ()]
        options = [{'target': pid} for pid in others] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        if target not in others:
            raise RuleError('怀异 requires an enumerated target')
        cards = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
        if not cards:
            others.remove(target)
            continue
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=cards,
                     target=target)
        if uid not in cards:
            raise RuleError('怀异 requires one card of the target')
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
        gained += 1
        others.remove(target)


def qiangshi_reveal(rt, w, ctx, sid, node):
    """强识：出牌阶段开始时，展示一名其他角色的一张手牌并记录类别。"""
    owner = ctx['owner']
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive and w.cards_in(pid, '手牌')]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('强识 requires an enumerated character')
    cards = list(w.cards_in(target, '手牌'))
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=cards,
                 target=target)
    if uid not in cards:
        raise RuleError('强识 requires one hand card of the target')
    revealed = w._new('CARD_REVEAL', source=target,
                      payload={'cards': [uid], 'visible_to': list(w.players),
                               'hand_owner': target}, skill=sid)
    w._stage(revealed, 'CARD_REVEALED')
    w._end(revealed)
    category = w.effective(uid, 'category', target)
    state = w.players[owner].character.skill_state.setdefault('qiangshi', {})
    state['turn'] = w.turn_state['number']
    state['category'] = category


def qiangshi_draw(rt, w, ctx, sid, node):
    """强识：本回合使用与展示牌类别相同的牌时，可以摸一张牌。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('qiangshi') or {}
    if state.get('turn') != w.turn_state['number']:
        return
    category = state.get('category')
    event = ctx['event']
    card = event.payload.get('card_view') or {}
    if card.get('category') != category:
        return
    w.draw(owner, 1, reason='qiangshi')


def xiantu(rt, w, ctx, sid, node):
    """献图：其他角色出牌阶段开始时，摸两张并交给其两张；阶段结束时若其未
    杀死过角色，你失去1点体力。"""
    owner = ctx['owner']
    event = ctx['event']
    actor = event.source
    if actor in (None, owner) or actor not in w.players:
        return
    w.draw(owner, 2, reason='xiantu')
    hand = list(w.cards_in(owner, '手牌'))
    if len(hand) >= 2:
        answer = choose(w, ctx, sid, 'select_cards', candidates=hand, min=2, max=2)
        cards = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(cards, list) or len(cards) != 2 \
                or not set(cards) <= set(hand):
            raise RuleError('献图 requires giving two hand cards')
        w.move_cards(cards, Zone.HAND, actor, reason='give', actor=owner,
                     source_skill=sid)
    state = w.players[owner].character.skill_state.setdefault('xiantu', {})
    state['phase'] = w.phase_state['number']
    state['target'] = actor
    state['killed'] = False


def xiantu_mark_kill(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('xiantu') or {}
    event = ctx['event']
    if state.get('phase') != w.phase_state['number']:
        return
    if event.source == state.get('target'):
        state['killed'] = True


def xiantu_end(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.pop('xiantu', None)
    if not state or state.get('phase') != w.phase_state['number']:
        return
    if not state.get('killed'):
        w.lose_hp(owner, 1, source=owner)


def zishou_activate(rt, w, ctx, sid, node):
    """自守：记录本回合已发动（用于“不能选择其他角色为目标”的限制）。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault('zishou', {})
    state['turn'] = w.turn_state['number']


def zishou_targets(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('zishou') or {}
    if state.get('turn') != w.turn_state['number']:
        return []
    return [pid for pid in w.players if pid != owner and w.players[pid].alive]


def zongshi_hand_bonus(w, ctx, args):
    owner = ctx['owner']
    living = sum(1 for pid in w.players
                 if pid != owner and w.players[pid].alive)
    return max(0, living)


def zongshi_mark(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.setdefault('zongshi', {})
    state['turn'] = w.turn_state['number']


def zongshi_slash_bonus(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('zongshi') or {}
    if state.get('turn') != w.turn_state['number']:
        return 0
    return sum(1 for pid in w.players
               if pid != owner and w.players[pid].alive)


def jigong(rt, w, ctx, sid, node):
    """急攻：出牌阶段开始时摸两张；本回合手牌上限为本回合造成的伤害数。"""
    owner = ctx['owner']
    w.draw(owner, 2, reason='jigong')
    state = w.players[owner].character.skill_state.setdefault('jigong', {})
    state['turn'] = w.turn_state['number']


def jigong_active(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('jigong') or {}
    return state.get('turn') == w.turn_state['number']


def shifei(rt, w, ctx, sid, node):
    """饰非：需要闪时，令当前回合角色摸一张；若其手牌不为全场唯一最多，
    弃置手牌最多角色的一张牌，视为使用或打出一张【闪】（此牌对你无效）。"""
    owner = ctx['owner']
    event = ctx['event']
    actor = w.turn_state.get('actor')
    if actor in (None, owner) or actor not in w.players or not w.players[actor].alive:
        return
    w.draw(actor, 1, reason='shifei')
    counts = {pid: len(w.cards_in(pid, '手牌'))
              for pid in w.players if w.players[pid].alive}
    top = max(counts.values())
    if counts.get(actor) == top and list(counts.values()).count(top) == 1:
        return
    if len([pid for pid in counts if counts[pid] == top]) > 1:
        options = [{'target': pid} for pid in counts if counts[pid] == top]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        richest = answer.get('target') if isinstance(answer, dict) else None
        if richest not in counts or counts[richest] != top:
            raise RuleError('饰非 requires an enumerated richest character')
    else:
        richest = next(pid for pid, count in counts.items() if count == top)
    pool = w.cards_in_zones(richest, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool,
                 target=richest)
    if uid not in pool:
        raise RuleError('饰非 requires one card of the richest character')
    w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)
    event.payload['effect_nullified'] = True


def zenghui(rt, w, ctx, sid, node):
    """谮毁：使用杀/普通锦囊指定唯一目标时，令另一名角色选择交牌代替成为
    使用者，或令其也成为此牌的目标。"""
    owner = ctx['owner']
    event = ctx['event']
    use_id = event.payload.get('use_id')
    use_event = next((e for e in w.events if e.event_id == use_id), None)
    if use_event is None:
        return
    targets = list(use_event.payload.get('targets') or [])
    if len(targets) != 1:
        return
    current = targets[0]
    candidates = [pid for pid in w.seat_order
                  if pid not in (owner, current) and w.players[pid].alive]
    if not candidates:
        return
    other = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if other not in candidates:
        raise RuleError('谮毁 requires an enumerated character')
    pool = w.cards_in_zones(other, ['HAND', 'EQUIPMENT'])
    options = [{'mode': 2}]
    if pool:
        options.insert(0, {'mode': 1})
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=other,
                    target=other, options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1 and pool:
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=other,
                     target=other, candidates=pool)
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


ZHANJUE_SID = 'annual.刘谌.skill_1'


def _zhanjue_state(w, owner):
    state = w.players[owner].character.skill_state.setdefault('zhanjue', {})
    if state.get('phase') != w.phase_state['number']:
        state['phase'] = w.phase_state['number']
        state['draws'] = 0
        state['damaged'] = []
    return state


def zhanjue_ready(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('zhanjue') or {}
    if state.get('disabled_phase') == w.phase_state['number']:
        return False
    return bool(w.cards_in(owner, '手牌'))


def zhanjue(rt, w, ctx, sid, node):
    """战绝：将所有手牌当【决斗】使用。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('战绝 requires an enumerated target')
    _zhanjue_state(w, owner)['damaged'] = []
    virtual = w.virtual_card('决斗', list(hand))
    virtual.update(source_skill=ZHANJUE_SID, category='锦囊牌',
                   rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': ZHANJUE_SID,
                                      'name': '决斗',
                                      'authorized_stage': 'SKILL_REQUEST'}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


def zhanjue_mark_damaged(rt, w, ctx, sid, node):
    owner = ctx['owner']
    event = ctx['event']
    view = (event.payload or {}).get('card_view') or {}
    if view.get('source_skill') != ZHANJUE_SID:
        return
    state = _zhanjue_state(w, owner)
    target = event.target
    if target and target not in state['damaged']:
        state['damaged'].append(target)


def zhanjue_after(rt, w, ctx, sid, node):
    """战绝：结算后你与受伤角色各摸一张；同阶段摸过两张则失效。"""
    owner = ctx['owner']
    event = ctx['event']
    view = ((event.payload or {}).get('card_view') or {})
    if view.get('source_skill') != ZHANJUE_SID:
        return
    if not w.players[owner].alive:
        return
    state = _zhanjue_state(w, owner)
    damaged = [pid for pid in state.get('damaged', [])
               if pid in w.players and w.players[pid].alive]
    w.draw(owner, 1, reason='zhanjue')
    state['draws'] = int(state.get('draws') or 0) + 1
    for pid in damaged:
        w.draw(pid, 1, reason='zhanjue')
    if state['draws'] >= 2:
        state['disabled_phase'] = w.phase_state['number']


def qinwang_window(w, ctx, args):
    owner = ctx['owner']
    ev = ctx['event']
    window_id = (ev.payload or {}).get('window_id')
    win = next((x for x in w.response_windows if x.window_id == window_id), None)
    return bool(win and win.responder == owner and win.requested_response == '杀')


def qinwang(rt, w, ctx, sid, node):
    """勤王：需要打出【杀】时，令另一名角色替你打出一张【杀】。"""
    owner = ctx['owner']
    event = ctx['event']
    window_id = (event.payload or {}).get('window_id')
    if window_id is None:
        return
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    helper = choose(w, ctx, sid, 'select_player', candidates=others)
    if helper not in others:
        raise RuleError('勤王 requires an enumerated character')
    slashes = [uid for uid in w.cards_in(helper, '手牌')
               if w.effective(uid, 'name', helper) in ('杀', '火杀', '雷杀')]
    if not slashes:
        return
    agree = choose(w, ctx, sid, 'choose_mode', choice_owner=helper,
                   target=helper,
                   options=[{'mode': 'yes'}, {'mode': 'no'}])
    if (agree.get('mode') if isinstance(agree, dict) else None) != 'yes':
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=helper,
                 target=helper, candidates=slashes)
    if uid not in slashes:
        raise RuleError('勤王 requires one slash of the helper')
    w.move_cards([uid], Zone.HAND, owner, reason='qinwang',
                 actor=helper, source_skill=sid)
    state = w.players[owner].character.skill_state.setdefault('qinwang', {})
    state['window'] = window_id
    state['card'] = uid


def _jianying_state(w, owner):
    state = w.players[owner].character.skill_state.setdefault('jianying', {})
    if state.get('phase') != w.phase_state['number']:
        state['phase'] = w.phase_state['number']
        state['last'] = None
        state['suit'] = None
    return state


def jianying_track(rt, w, ctx, sid, node):
    """渐营：记录本阶段上一张使用牌的花色与点数。"""
    owner = ctx['owner']
    view = (ctx['event'].payload or {}).get('card_view') or {}
    if not view.get('suit'):
        return
    state = _jianying_state(w, owner)
    state['last'] = {'suit': view.get('suit'), 'rank': view.get('rank')}


def jianying_match(w, ctx, args):
    owner = ctx['owner']
    if w.phase_state.get('phase') != 'PLAY':
        return False
    state = _jianying_state(w, owner)
    last = state.get('last')
    if not last:
        return False
    view = (ctx['event'].payload or {}).get('card_view') or {}
    return view.get('suit') == last.get('suit') or view.get('rank') == last.get('rank')


def jianying_pending(w, ctx, args):
    owner = ctx['owner']
    if w.phase_state.get('phase') != 'PLAY':
        return False
    state = _jianying_state(w, owner)
    if not state.get('suit'):
        return False
    view = (ctx['event'].payload or {}).get('card_view') or {}
    return view.get('category') in ('基本牌', '锦囊牌')


def jianying_suit(rt, w, ctx, sid, node):
    """渐营：指定一种花色，本阶段下一张基本牌/普通锦囊视为该花色。"""
    owner = ctx['owner']
    state = _jianying_state(w, owner)
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'suit': suit} for suit in
                             ('spade', 'heart', 'club', 'diamond')])
    suit = answer.get('suit') if isinstance(answer, dict) else None
    if suit not in ('spade', 'heart', 'club', 'diamond'):
        raise RuleError('渐营 requires a suit')
    state['suit'] = suit


def jianying_apply(rt, w, ctx, sid, node):
    """渐营：把本阶段下一张基本牌/锦囊牌的花色改为指定花色。"""
    owner = ctx['owner']
    state = _jianying_state(w, owner)
    suit = state.get('suit')
    if not suit:
        return
    event = ctx['event']
    view = event.payload.setdefault('card_view', {})
    view['suit'] = suit
    view['color'] = 'red' if suit in ('heart', 'diamond') else 'black'
    state['suit'] = None


def shibei(rt, w, ctx, sid, node):
    """矢北：本回合第1次受伤回复1；第2次随机弃置你与来源各一张；第3次失去所有体力。"""
    owner = ctx['owner']
    if not w.players[owner].alive:
        return
    event = ctx['event']
    state = w.players[owner].character.skill_state.setdefault('shibei', {})
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['count'] = 0
    state['count'] = int(state.get('count') or 0) + 1
    count = state['count']
    if count == 1:
        w.recover(owner, 1, source=owner)
        return
    if count == 2:
        source = getattr(event, 'source', None)
        pools = [(owner, '自己')]
        if source in w.players and source != owner:
            pools.append((source, '来源'))
        for pid, _ in pools:
            cards = w.cards_in_zones(pid, ['HAND', 'EQUIPMENT'])
            if not cards:
                continue
            uid = w.rng.choice(sorted(cards))
            w.move_cards([uid], Zone.DISCARD_PILE, None, reason='discard',
                         actor=owner, source_skill=sid)
        return
    w.lose_hp(owner, w.players[owner].hp, source=owner)


def qiaoshuo(rt, w, ctx, sid, node):
    """巧说：与一名角色拼点；赢则本阶段下一张基本/锦囊可多或少选目标且无距离，
    没赢则本阶段不能使用锦囊牌。"""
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
    if result == 'WIN':
        state['won'] = w.phase_state['number']
        w.add_modifier(property='slash_extra_target_count', operation='ADD',
                       value=1, player=owner, expires='PHASE_END',
                       source_skill=sid)
        w.add_modifier(property='slash_distance_unlimited', value=True,
                       player=owner, expires='PHASE_END', source_skill=sid)
        w.add_modifier(property='trick_distance_unlimited', value=True,
                       player=owner, expires='PHASE_END', source_skill=sid)
    else:
        state['lost'] = w.phase_state['number']


def qiaoshuo_lost(w, ctx, args):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get('qiaoshuo') or {}
    if state.get('lost') != w.phase_state['number']:
        return False
    event = ctx['event']
    view = (event.payload or {}).get('card_view') or {}
    return view.get('category') == '锦囊牌'


def qiaoshuo_prohibit(rt, w, ctx, sid, node):
    """巧说没赢：本阶段不能使用锦囊牌（取消该次使用）。"""
    ctx['event'].cancelled = True


def zongshi(rt, w, ctx, sid, node):
    """纵适：拼点后，赢则随机获得一张锦囊牌；没赢则获得自己拼点的牌。"""
    owner = ctx['owner']
    event = ctx['event']
    payload = event.payload or {}
    result = payload.get('result')
    cards = list(payload.get('cards') or [])
    if result == 'WIN':
        deck = list(w.zones[('DRAW_PILE', None, None)])
        pool = [uid for uid in deck
                if w.effective(uid, 'category', owner) == '锦囊牌']
        if not pool:
            return
        uid = w.rng.choice(sorted(pool))
        w.move_cards([uid], Zone.HAND, owner, reason='skill_gain',
                     actor=owner, source_skill=sid)
    else:
        if not cards:
            return
        own = cards[0]
        if w.locate(own)[0] == 'DISCARD_PILE':
            w.move_cards([own], Zone.HAND, owner, reason='skill_gain',
                         actor=owner, source_skill=sid)


def _liufeng_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('liufeng', {})


def xiansi(rt, w, ctx, sid, node):
    """陷嗣：准备阶段将至多两名角色各一张牌置于武将牌上称为“逆”。"""
    owner = ctx['owner']
    others = [pid for pid in w.seat_order
              if pid != owner and w.players[pid].alive]
    if not others:
        return
    state = _liufeng_state(w, owner)
    zoned = set(w.cards_in_zones(owner, ['SPECIAL_ZONE']))
    state['ni'] = [uid for uid in (state.get('ni') or []) if uid in zoned]
    picked = []
    for _ in range(2):
        pool = [pid for pid in others if pid not in picked
                and w.cards_in_zones(pid, ['HAND', 'EQUIPMENT', 'JUDGE'])]
        if not pool:
            break
        options = [{'target': pid} for pid in pool] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        cards = w.cards_in_zones(target, ['HAND', 'EQUIPMENT', 'JUDGE'])
        if not cards:
            continue
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=cards,
                     target=target)
        if uid not in cards:
            raise RuleError('陷嗣 requires one card of the target')
        w.move_cards([uid], Zone.SPECIAL_ZONE, owner, reason='xiansi',
                     actor=owner, source_skill=sid)
        state.setdefault('ni', []).append(uid)
        picked.append(target)


def xiansi_ready(w, ctx, args):
    owner = ctx['owner']
    event = ctx['event']
    view = (event.payload or {}).get('card_view') or {}
    if view.get('name') not in ('杀', '火杀', '雷杀'):
        return False
    if getattr(event, 'target', None) != owner:
        return False
    state = _liufeng_state(w, owner)
    zoned = set(w.cards_in_zones(owner, ['SPECIAL_ZONE']))
    return len([uid for uid in (state.get('ni') or []) if uid in zoned]) >= 2


def xiansi_yi(rt, w, ctx, sid, node):
    """陷嗣：移去两张“逆”，视为该【杀】对你已使用/对你无效（近似）。"""
    owner = ctx['owner']
    state = _liufeng_state(w, owner)
    zoned = set(w.cards_in_zones(owner, ['SPECIAL_ZONE']))
    ni = [uid for uid in (state.get('ni') or []) if uid in zoned]
    if len(ni) < 2:
        return
    used = ni[:2]
    w.move_cards(used, Zone.DISCARD_PILE, None, reason='discard',
                 actor=owner, source_skill=sid)
    state['ni'] = [uid for uid in ni if uid not in used]
    ctx['event'].payload['effect_nullified'] = True


def _zhongyao_state(w, owner):
    return w.players[owner].character.skill_state.setdefault('zhongyao', {})


def zuoding_ready(w, ctx, args):
    owner = ctx['owner']
    event = ctx['event']
    source = getattr(event, 'source', None)
    if source in (None, owner):
        return False
    if w.phase_state.get('phase') != 'PLAY':
        return False
    view = (event.payload or {}).get('card_view') or {}
    if view.get('suit') != 'spade':
        return False
    state = _zhongyao_state(w, owner)
    return state.get('damage_phase') != w.phase_state.get('number')


def zuoding(rt, w, ctx, sid, node):
    """佐定：其他角色出牌阶段使用黑桃牌指定目标后（此阶段此前无伤害），
    可以令其中一个目标摸一张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    use_id = (event.payload or {}).get('use_id')
    use_event = next((e for e in w.events if e.event_id == use_id), None)
    targets = list((use_event.payload.get('targets') or [])) if use_event else []
    if not targets:
        targets = [getattr(event, 'target', None)]
    targets = [pid for pid in targets if pid in w.players and w.players[pid].alive]
    if not targets:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('佐定 requires one of the card targets')
    w.draw(target, 1, reason='zuoding')


def zuoding_mark_damage(rt, w, ctx, sid, node):
    owner = ctx['owner']
    state = _zhongyao_state(w, owner)
    state['damage_phase'] = w.phase_state.get('number')


def huomo_track(rt, w, ctx, sid, node):
    owner = ctx['owner']
    view = (ctx['event'].payload or {}).get('card_view') or {}
    if view.get('category') != '基本牌':
        return
    state = _zhongyao_state(w, owner)
    if state.get('turn') != w.turn_state['number']:
        state['turn'] = w.turn_state['number']
        state['used_basic'] = []
    name = view.get('name')
    if name and name not in state['used_basic']:
        state['used_basic'].append(name)


def huomo(rt, w, ctx, sid, node):
    """活墨：将一张黑色非基本牌置于牌堆顶，视为使用一张本回合未用过的基本牌。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if len(cards) != 1:
        return
    uid = cards[0]
    if w.locate(uid)[:2] != ('HAND', owner):
        # 选择回放可能来自旧世界（材料已被移走）：按“未发动”处理，不阻塞结算。
        return
    category = w.effective(uid, 'category', owner)
    if category in ('基本牌',) or w.effective(uid, 'color', owner) != 'black':
        raise RuleError('活墨 requires a black non-basic card')
    state = _zhongyao_state(w, owner)
    used = list(state.get('used_basic') or []
                ) if state.get('turn') == w.turn_state['number'] else []
    player = w.players[owner]
    pool = []
    if '桃' not in used and player.hp < player.max_hp:
        pool.append('桃')
    wine_key = (owner, 'wine', 'turn', w.turn_state['number'])
    if '酒' not in used and w.usage_counter.get(wine_key, 0) < 1:
        pool.append('酒')
    probe = w.virtual_card('杀', [])
    slash_limit = w._numeric_rule('slash_limit', 1, owner)
    slash_used = w.usage_counter.get(
        (owner, 'slash', 'phase', w.phase_state['number']), 0)
    slash_targets = [pid for pid in w.seat_order
                     if pid != owner and w.players[pid].alive
                     and w.distance(owner, pid) <= w.attack_range(owner)
                     and w.target_allowed(owner, pid, probe)]
    slash_ok = (slash_limit is None or slash_used < slash_limit) and slash_targets
    if slash_ok:
        for name in ('杀', '火杀', '雷杀'):
            if name not in used:
                pool.append(name)
    if not pool:
        raise RuleError('活墨 has no currently usable basic card name')
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'name': name} for name in pool])
    name = answer.get('name') if isinstance(answer, dict) else None
    if name not in pool:
        raise RuleError('活墨 requires an unused basic card name')
    w.move_cards([uid], Zone.DRAW_PILE, None, top=True,
                 reason='huomo_top', actor=owner, source_skill=sid)
    virtual = w.virtual_card(name, [])
    virtual.update(source_skill=sid, category='基本牌',
                   rank_verification='pending')
    targets = []
    if name in ('杀', '火杀', '雷杀'):
        candidates = [pid for pid in w.seat_order
                      if pid != owner and w.players[pid].alive
                      and w.distance(owner, pid) <= w.attack_range(owner)
                      and w.target_allowed(owner, pid, virtual)]
        if candidates:
            pick = choose(w, ctx, sid, 'select_player', candidates=candidates)
            if pick in candidates:
                targets = [pick]
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'name': name,
                                      'authorized_stage': 'SKILL_REQUEST'}
    depth = len(w.event_stack)
    try:
        try:
            w.use_card(owner, virtual, targets)
        except RuleError:
            while len(w.event_stack) > depth:
                w.event_stack.pop()
            return
    finally:
        w._active_skill_use_permission = previous


EFFECTS = {'QIAOMENG': qiaomeng, 'ANXU_BASE': anxu_base,
           'JUECE_BASE': juece_base, 'MIEJI_BASE': miejie_base,
           'PINGKOU_BASE': pingkou_base, 'YANYU_REFORGE': yanyu_reforge,
           'YANYU_REWARD': yanyu_reward,
           'QIETING_BASE_MARK': qieting_base_mark,
           'QIETING_BASE': qieting_base, 'XIANZHOU_BASE': xianzhou_base,
           'QICE': qice, 'ZHIYU': zhiyu, 'SHENXING': shenxing,
           'BINGYI': bingyi, 'GONGQI_BASE': gongqi_base,
           'JIEFAN_BASE': jiefan_base, 'CHENGXIANG': chengxiang,
           'RENXIN_TRANSFER': renxin_transfer, 'ZONGXUAN': zongxuan,
           'ZHIYAN': zhiyan, 'QINGXI': qingxi, 'HUITUO': huituo,
           'MINGJIAN': mingjian, 'HUAIYI': huaiyi,
           'QIANGSHI_REVEAL': qiangshi_reveal,
           'QIANGSHI_DRAW': qiangshi_draw, 'XIANTU': xiantu,
           'XIANTU_MARK_KILL': xiantu_mark_kill, 'XIANTU_END': xiantu_end,
           'ZISHOU_ACTIVATE': zishou_activate, 'ZONGSHI_MARK': zongshi_mark,
           'JIGONG': jigong, 'SHIFEI': shifei, 'ZENGHUI': zenghui,
           'ZHANJUE': zhanjue, 'ZHANJUE_MARK_DAMAGED': zhanjue_mark_damaged,
           'ZHANJUE_AFTER': zhanjue_after, 'QINWANG': qinwang,
           'JIANYING_TRACK': jianying_track, 'JIANYING_SUIT': jianying_suit,
           'JIANYING_APPLY': jianying_apply, 'SHIBEI': shibei,
           'QIAOSHUO': qiaoshuo, 'QIAOSHUO_PROHIBIT': qiaoshuo_prohibit,
           'ZONGSHI': zongshi, 'XIANSI': xiansi, 'XIANSI_YI': xiansi_yi,
           'ZUODING': zuoding,
           'ZUODING_MARK': zuoding_mark_damage,
           'HUOMO_TRACK': huomo_track, 'HUOMO': huomo}
EXPRESSIONS = {'ANY_OTHER_NO_HAND': any_other_no_hand,
               'NOT_MAX_HAND': not_max_hand,
               'ZISHOU_TARGETS': zishou_targets,
               'ZONGSHI_HAND_BONUS': zongshi_hand_bonus,
               'ZONGSHI_SLASH_BONUS': zongshi_slash_bonus,
               'JIGONG_ACTIVE': jigong_active,
               'XIANSI_READY': xiansi_ready,
               'ZUODING_READY': zuoding_ready,
               'ZHANJUE_READY': zhanjue_ready,
               'QINWANG_WINDOW': qinwang_window,
               'JIANYING_MATCH': jianying_match,
               'JIANYING_PENDING': jianying_pending,
               'QIAOSHUO_LOST': qiaoshuo_lost}
