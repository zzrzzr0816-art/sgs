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


EFFECTS = {'QIAOMENG': qiaomeng, 'ANXU_BASE': anxu_base,
           'JUECE_BASE': juece_base, 'MIEJI_BASE': miejie_base,
           'PINGKOU_BASE': pingkou_base, 'YANYU_REFORGE': yanyu_reforge,
           'YANYU_REWARD': yanyu_reward,
           'QIETING_BASE_MARK': qieting_base_mark,
           'QIETING_BASE': qieting_base, 'XIANZHOU_BASE': xianzhou_base}
EXPRESSIONS = {'ANY_OTHER_NO_HAND': any_other_no_hand,
               'NOT_MAX_HAND': not_max_hand}
