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
    choice = choose(w, ctx, sid, 'choose_mode',
                    options=[{'name': n} for n in NORMAL_TRICKS])
    name = choice.get('name') if isinstance(choice, dict) else None
    if name not in NORMAL_TRICKS:
        raise RuleError('览策 requires a normal trick name')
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
        w.use_card(owner, virtual, targets)
    finally:
        w._active_skill_use_permission = previous


EFFECTS = {'WEIMO_ARM': weimo_arm, 'WEIMO_INIT': weimo_init,
           'WEIMO_WATCH': weimo_watch,
           'LANCE': lance}
EXPRESSIONS = {}
