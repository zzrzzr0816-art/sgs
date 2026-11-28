"""限定·始 系列机制函数。"""
from .advanced_mechanisms import choose
from .core import RuleError

SLASH = ['杀', '火杀', '雷杀']
RECAST_ZONES = ['HAND', 'EQUIPMENT']


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


# --- 刘巴 -------------------------------------------------------------------

def duanbi(rt, w, ctx, sid, effect):
    """锻币：所有其他角色弃置至多3张（各为其手牌数一半向下取整），
    然后拥有者令一名角色获得其中随机三张。"""
    owner = ctx['owner']
    discarded = []
    for pid in _living(w):
        if pid == owner:
            continue
        hand = list(w.cards_in(pid, '手牌'))
        count = min(3, len(hand) // 2)
        if count <= 0:
            continue
        answer = choose(w, ctx, sid, 'select_cards', choice_owner=pid, target=pid,
                        candidates=hand, min=count, max=count)
        picked = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(picked, list) or len(picked) != count or len(set(picked)) != count:
            raise RuleError('锻币 must discard the required number of hand cards')
        if any(uid not in hand for uid in picked):
            raise RuleError('锻币 discard must use the offered hand cards')
        w.move_cards(picked, 'DISCARD_PILE', reason='duanbi', actor=owner, source_skill=sid)
        discarded.extend(picked)
    if not discarded:
        return
    recipients = _living(w)
    target = choose(w, ctx, sid, 'select_player', candidates=recipients)
    if target not in recipients:
        raise RuleError('锻币 requires an enumerated recipient')
    gift = [uid for uid in discarded if w.locate(uid)[0] == 'DISCARD_PILE']
    w.rng.shuffle(gift)
    gift = gift[:3]
    if gift:
        w.move_cards(gift, 'HAND', target, reason='duanbi_give', actor=owner, source_skill=sid)


def _single_target_use(w, ctx, use_id):
    use = next((e for e in w.events if e.event_id == use_id), None)
    return bool(use) and len(use.payload.get('targets') or []) == 1


def tongdu(rt, w, ctx, sid, effect):
    """统度：成为其他角色使用牌的唯一目标时，令一名角色重铸一张牌。"""
    owner = ctx['owner']
    candidates = _living(w)
    target = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if target not in candidates:
        raise RuleError('统度 requires an enumerated character')
    pool = w.cards_in_zones(target, RECAST_ZONES)
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                 target=target, candidates=pool)
    if uid not in pool:
        raise RuleError('统度 recast must use one of the target cards')
    w.move_cards([uid], 'DISCARD_PILE', reason='recast', actor=owner, source_skill=sid)
    w.draw(target, 1, reason='recast')


# --- 卞夫人 -----------------------------------------------------------------

def yuejian(rt, w, ctx, sid, effect):
    """约俭：结束阶段把手牌补至当前体力值。"""
    owner = ctx['owner']
    diff = w.players[owner].hp - len(w.cards_in(owner, '手牌'))
    if diff > 0:
        w.draw(owner, diff, reason='yuejian')


# --- 吴景 -------------------------------------------------------------------

def _cards_named(w, owner, name):
    return [uid for uid in w.cards_in(owner, '手牌')
            if w.effective(uid, 'name', owner) in ((SLASH) if name == '杀' else [name])]


def heji(rt, w, ctx, sid, effect):
    """合击：红色杀/决斗结算后，可对同一目标使用一张杀或决斗；
    非转化牌使用时随机获得一张红色牌。"""
    owner = ctx['owner']
    event = ctx['event']
    targets = event.payload.get('targets') or []
    if len(targets) != 1:
        return
    target = targets[0]
    if target not in w.players or target == owner or not w.players[target].alive:
        return
    from .agent_api import target_sets
    options = [{'name': None}]
    for uid in w.cards_in(owner, '手牌'):
        name = w.effective(uid, 'name', owner)
        if name in SLASH:
            if [target] in list(target_sets(w, owner, name, [uid])):
                options.append({'name': name, 'card': uid})
        elif name == '决斗':
            options.append({'name': name, 'card': uid})
    if len(options) == 1:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    picked = answer.get('card') if isinstance(answer, dict) else None
    if picked is None:
        return
    if picked not in w.cards_in(owner, '手牌'):
        raise RuleError('合击 must use one of the offered hand cards')
    reds = [uid for uid in w.zones[('DRAW_PILE', None, None)]
            if w.effective(uid, 'color', owner) == 'red']
    if reds:
        w.move_cards([w.rng.choice(sorted(reds))], 'HAND', owner, reason='heji',
                     actor=owner, source_skill=sid)
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid,
                                      'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': True, 'ignore_distance': True}
    try:
        w.use_card(owner, picked, [target])
    finally:
        w._active_skill_use_permission = previous


def liubing_suit(rt, w, ctx, sid, effect):
    """流兵：出牌阶段使用的第一张非虚拟杀的花色视为方块。"""
    owner = ctx['owner']
    event = ctx['event']
    key = (owner, sid, 'liubing', w.phase_state['number'])
    if w.turn_marks.get(key):
        return
    w.turn_marks[key] = True
    view = event.payload.get('card_view')
    if isinstance(view, dict):
        view['suit'] = 'diamond'
        view['color'] = 'red'


def liubing_gain(rt, w, ctx, sid, effect):
    """流兵：其他角色出牌阶段的非转化黑色杀未造成伤害时，拥有者获得之。"""
    owner = ctx['owner']
    event = ctx['event']
    if event.source in (None, owner) or not event.card:
        return
    damaged = any(e.event_type == 'DAMAGE' and not e.cancelled
                  and e.payload.get('final_amount', 0) > 0
                  and e.payload.get('card_use') == event.event_id for e in w.events)
    if damaged:
        return
    if w.locate(event.card)[0] not in ('PROCESSING', 'DISCARD_PILE', 'TABLE'):
        return
    w.move_cards([event.card], 'HAND', owner, reason='liubing', actor=owner, source_skill=sid)


# --- 孙翊 -------------------------------------------------------------------

def zaoli_mark(rt, w, ctx, sid, effect):
    """躁厉：使用或打出手牌时，若“厉”少于4个则获得一个。"""
    owner = ctx['owner']
    marks = w.players[owner].character.marks
    if marks.get('厉', 0) < 4:
        marks['厉'] = marks.get('厉', 0) + 1


def zaoli_turn(rt, w, ctx, sid, effect):
    """躁厉：回合开始时移去所有厉，弃任意张牌，摸等量牌（厉+弃牌），
    厉多于2时流失1点体力。"""
    owner = ctx['owner']
    marks = w.players[owner].character.marks
    removed = marks.get('厉', 0)
    if removed <= 0:
        return
    marks['厉'] = 0
    hand = list(w.cards_in(owner, '手牌'))
    discarded = []
    while hand:
        options = [{'card': uid} for uid in hand] + [{'card': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        uid = answer.get('card') if isinstance(answer, dict) else None
        if uid is None:
            break
        if uid not in hand:
            raise RuleError('躁厉 must discard one of the offered hand cards')
        hand.remove(uid)
        discarded.append(uid)
    if discarded:
        w.move_cards(discarded, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    w.draw(owner, removed + len(discarded), reason='zaoli')
    if removed > 2 and w.players[owner].alive and w.players[owner].hp > 0:
        w.lose_hp(owner, 1, source=owner)


# --- 崔琰 -------------------------------------------------------------------

def _contest(w, ctx, sid, owner, target, pools, subtype):
    committed = {}
    for participant in (owner, target):
        uid = choose(w, ctx, sid, 'contest_commit', choice_owner=participant,
                     candidates=pools[participant], participants=[owner, target])
        if uid not in pools[participant]:
            raise RuleError('拼点必须使用参与者的手牌')
        committed[participant] = uid
    ranks = {p: w.effective(u, 'rank', p, 'pindian') for p, u in committed.items()}
    if not all(isinstance(v, int) and 1 <= v <= 13 for v in ranks.values()):
        raise RuleError('拼点牌需要点数1..13')
    pindian = w._new('PINDIAN', source=owner, payload={'subtype': subtype,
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
    return committed, won, pindian


def yajun_contest(rt, w, ctx, sid, effect):
    """雅俊：用本回合获得的牌与一名其他角色拼点；赢则可置一张拼点牌于牌堆顶，
    没赢则本回合手牌上限-1。"""
    owner = ctx['owner']
    gained = [uid for uid in w.cards_in(owner, '手牌') if w.card_gained_this_turn(owner, uid)]
    targets = [pid for pid in _living(w) if pid != owner and w.cards_in(pid, '手牌')]
    if not gained or not targets:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('雅俊 requires an enumerated opponent')
    pools = {owner: gained, target: list(w.cards_in(target, '手牌'))}
    committed, won, pindian = _contest(w, ctx, sid, owner, target, pools, 'YAJUN')
    if won:
        options = [{'card': uid} for uid in committed.values()
                   if w.locate(uid)[0] == 'PROCESSING'] + [{'card': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        uid = answer.get('card') if isinstance(answer, dict) else None
        if uid is not None:
            if w.locate(uid)[0] != 'PROCESSING':
                raise RuleError('雅俊 must place one of the pindian cards')
            w.move_cards([uid], 'DRAW_PILE', top=True, reason='yajun', actor=owner,
                         source_skill=sid)
    else:
        w.add_modifier(property='hand_limit', operation='ADD', value=-1, player=owner,
                       expires='TURN_END', source_skill=sid)
    rest = [u for u in committed.values() if w.locate(u)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='pindian_cleanup', actor=owner,
                     source_skill=sid)
    w._stage(pindian, 'PINDIAN_END')
    w._end(pindian)


def zundi(rt, w, ctx, sid, effect):
    """尊嫡：判定黑色目标摸三张；红色目标可移动场上一张牌。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        raise RuleError('尊嫡 requires a living target')
    result = w.judge(owner, purpose={'kind': 'zundi', 'source_skill': sid})
    suit = result.get('suit') if isinstance(result, dict) else None
    color = result.get('color') if isinstance(result, dict) else None
    if color is None and suit in ('spade', 'club'):
        color = 'black'
    if color is None and suit in ('heart', 'diamond'):
        color = 'red'
    if color == 'black':
        w.draw(target, 3, reason='zundi')
        return
    if color != 'red':
        return
    pool = []
    for pid in _living(w):
        pool.extend(w.players[pid].equipment_slots.values())
        pool.extend(w.zones.get(('JUDGE', pid, None), []))
    pool = [uid for uid in pool if w.locate(uid)[0] in ('EQUIPMENT', 'JUDGE')]
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                 target=target, candidates=pool)
    if uid not in pool:
        raise RuleError('尊嫡 must move one field card')
    destinations = [pid for pid in _living(w) if pid != target] or [target]
    recipient = choose(w, ctx, sid, 'select_player', choice_owner=target,
                       candidates=destinations)
    if recipient not in destinations:
        raise RuleError('尊嫡 requires an enumerated destination')
    category = w.effective(uid, 'category', owner)
    if w.locate(uid)[0] == 'JUDGE':
        w.move_cards([uid], 'JUDGE', recipient, reason='zundi', actor=target, source_skill=sid)
    elif category in ('武器', '防具', '坐骑（-1）', '坐骑（+1）'):
        w.move_cards([uid], 'EQUIPMENT', recipient, reason='zundi', actor=target, source_skill=sid)
    else:
        w.move_cards([uid], 'HAND', recipient, reason='zundi', actor=target, source_skill=sid)


# --- 张昌蒲 -----------------------------------------------------------------

def difei(rt, w, ctx, sid, effect):
    """抵诽：受伤后摸一张并弃0-2张手牌，展示手牌；伤害牌无花色或无同花色则回复1。"""
    owner = ctx['owner']
    event = ctx['event']
    w.draw(owner, 1, reason='difei')
    pool = list(w.cards_in(owner, '手牌'))
    discarded = []
    for _ in range(2):
        options = [{'card': uid} for uid in pool] + [{'card': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        uid = answer.get('card') if isinstance(answer, dict) else None
        if uid is None:
            break
        if uid not in pool:
            raise RuleError('抵诽 must discard one of the offered hand cards')
        pool.remove(uid)
        discarded.append(uid)
    if discarded:
        w.move_cards(discarded, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    hand = list(w.cards_in(owner, '手牌'))
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': list(hand), 'visible_to': list(w.players)})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    suit = (event.payload.get('card_view') or {}).get('suit')
    if suit is None or not any(w.effective(uid, 'suit', owner) == suit for uid in hand):
        if w.players[owner].alive:
            w.recover(owner, 1, source=owner)


YANJIAO_KEY = '#yanjiao_draw'


def yanjiao(rt, w, ctx, sid, effect):
    """严教：将某种花色的所有手牌交给一名其他角色，对其造成1点伤害；
    下回合开始时摸等量牌。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    suits = sorted({w.effective(uid, 'suit', owner) for uid in hand if w.effective(uid, 'suit', owner)})
    if not suits:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'suit': s} for s in suits])
    suit = answer.get('suit') if isinstance(answer, dict) else None
    if suit not in suits:
        raise RuleError('严教 requires one of the hand card suits')
    cards = [uid for uid in hand if w.effective(uid, 'suit', owner) == suit]
    recipients = [pid for pid in _living(w) if pid != owner]
    if not cards or not recipients:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=recipients)
    if target not in recipients:
        raise RuleError('严教 requires an enumerated opponent')
    w.move_cards(cards, 'HAND', target, reason='yanjiao', actor=owner, source_skill=sid)
    w.players[owner].character.skill_state[YANJIAO_KEY] = len(cards)
    w.damage(owner, target, 1, skill=sid)


def yanjiao_turn(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    count = w.players[owner].character.skill_state.pop(YANJIAO_KEY, 0)
    if count > 0 and w.players[owner].alive:
        w.draw(owner, count, reason='yanjiao')


# --- 杜预 -------------------------------------------------------------------

WU_KU = '武库'
MIEWU_NAMES = ['杀', '火杀', '雷杀', '桃', '酒', '闪', '决斗', '过河拆桥', '顺手牵羊',
               '无中生有', '借刀杀人', '桃园结义', '五谷丰登', '万箭齐发', '南蛮入侵',
               '火攻', '铁索连环', '无懈可击', '乐不思蜀', '兵粮寸断', '闪电']
SLASH_NAMES = ('杀', '火杀', '雷杀')


def wuku_mark(rt, w, ctx, sid, effect):
    """武库：一名角色使用装备时获得一个武库标记（至多3）。"""
    owner = ctx['owner']
    marks = w.players[owner].character.marks
    if marks.get(WU_KU, 0) < 3:
        marks[WU_KU] = marks.get(WU_KU, 0) + 1


def sanchen(rt, w, ctx, sid, effect):
    """三陈：觉醒，加1点体力上限并回复1点体力，获得灭吴。"""
    owner = ctx['owner']
    player = w.players[owner]
    w.change_max_hp(owner, 1)
    if w.players[owner].hp < w.players[owner].max_hp:
        w.recover(owner, 1, source=owner)
    if 'skill' in effect:
        w.acquire_skill(owner, player.character.template_id, effect['skill'])


def miewu(rt, w, ctx, sid, effect):
    """灭吴：弃1个武库标记，将一张牌当任意基本牌/锦囊/延时锦囊使用，然后摸一张。"""
    owner = ctx['owner']
    marks = w.players[owner].character.marks
    if marks.get(WU_KU, 0) <= 0:
        return
    pool = list(w.cards_in(owner, '手牌'))
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('灭吴 must use one hand card as material')
    from .agent_api import target_sets
    options = [{'name': None}]
    for name in MIEWU_NAMES:
        category = '基本牌' if name in ('杀', '火杀', '雷杀', '桃', '酒', '闪') else '锦囊牌'
        for group in target_sets(w, owner, name, [uid]):
            options.append({'name': name, 'category': category, 'targets': group})
    if len(options) == 1:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    name = answer.get('name') if isinstance(answer, dict) else None
    if name is None:
        return
    marks[WU_KU] = max(0, marks.get(WU_KU, 0) - 1)
    virtual = w.virtual_card(name, [uid])
    virtual.update(source_skill=sid, category=answer.get('category'), rank_verification='pending',
                   allowed_material_zones=['HAND'])
    w.players[owner].character.skill_state[sid] = {'flush': True}
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': name,
                                      'authorized_stage': 'SKILL_REQUEST'}
    try:
        w.use_card(owner, virtual, answer.get('targets') or [])
    finally:
        w._active_skill_use_permission = previous


def miewu_flush(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    if w.players[owner].character.skill_state.pop(sid, None) and w.players[owner].alive:
        w.draw(owner, 1, reason='miewu')


# --- 糜夫人 -----------------------------------------------------------------

def qingyu(rt, w, ctx, sid, effect):
    """清玉：受到伤害时弃两张牌并防止之（不足两张则无法发动）。"""
    owner = ctx['owner']
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    if len(pool) < 2:
        return
    answer = choose(w, ctx, sid, 'select_cards', choice_owner=owner, target=owner,
                    candidates=pool, min=2, max=2)
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or len(picked) != 2 or len(set(picked)) != 2:
        raise RuleError('清玉 requires two cards')
    if any(uid not in pool for uid in picked):
        raise RuleError('清玉 discard must use the offered cards')
    w.move_cards(picked, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    ctx['event'].cancelled = True
    ctx['event'].payload['prevented_by'] = sid


# --- 王粲 -------------------------------------------------------------------

QIAI_DISABLED = 'qiai_disabled'
QIAI_CATS = 'qiai_categories'


def qiai(rt, w, ctx, sid, effect):
    """七哀：令一名角色从牌堆顶或拥有者随机两张手牌中选一张获得；
    本回合选择过同类型牌则其回复1点并摸一张，本回合技能失效。"""
    owner = ctx['owner']
    if w.turn_marks.get((owner, sid, QIAI_DISABLED, w.turn_state['number'])):
        raise RuleError('七哀 already resolved this turn')
    targets = _living(w)
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('七哀 requires an enumerated character')
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'source': 'deck'}, {'source': 'hand'}])
    source = answer.get('source') if isinstance(answer, dict) else None
    if source == 'deck':
        cards = w.take_top_cards(2, reason='qiai')
    elif source == 'hand':
        hand = list(w.cards_in(owner, '手牌'))
        w.rng.shuffle(hand)
        cards = hand[:2]
    else:
        raise RuleError('七哀 requires deck or hand as the source')
    if not cards:
        return
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': list(cards), 'visible_to': [target, owner]})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    if len(cards) == 1:
        gained = cards[0]
    else:
        gained = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                        target=target, candidates=list(cards))
        if gained not in cards:
            raise RuleError('七哀 requires one of the revealed cards')
    w.move_cards([gained], 'HAND', target, reason='qiai', actor=owner, source_skill=sid)
    rest = [uid for uid in cards if uid != gained]
    if rest:
        if source == 'deck':
            w.move_cards(rest, 'DRAW_PILE', top=True, reason='qiai', actor=owner, source_skill=sid)
    category = w.effective(gained, 'category', target)
    key = (owner, sid, QIAI_CATS, w.turn_state['number'])
    seen = w.turn_marks.setdefault(key, set())
    same = category in seen
    seen.add(category)
    if same:
        if w.players[target].alive and w.players[target].hp < w.players[target].max_hp:
            w.recover(target, 1, source=owner)
        if w.players[target].alive:
            w.draw(target, 1, reason='qiai')
        w.turn_marks[(owner, sid, QIAI_DISABLED, w.turn_state['number'])] = True


XI_MARK = '檄'


def shanxi(rt, w, ctx, sid, effect):
    """善檄：令一名其他角色获得或失去“檄”标记。"""
    owner = ctx['owner']
    targets = [pid for pid in _living(w) if pid != owner]
    if not targets:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('善檄 requires an enumerated other character')
    current = w.players[target].character.marks.get(XI_MARK, 0) > 0
    options = [{'mode': 'remove'}] if current else [{'mode': 'gain'}]
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'gain':
        w.players[target].character.marks[XI_MARK] = 1
    elif mode == 'remove':
        w.players[target].character.marks[XI_MARK] = 0
    else:
        raise RuleError('善檄 requires gain or remove')


def shanxi_recover(rt, w, ctx, sid, effect):
    """善檄：拥有檄的角色回复体力后弃两张牌，否则流失1点体力。"""
    owner = ctx['owner']
    target = ctx['event'].target
    if target not in w.players or not w.players[target].alive:
        return
    if w.players[target].character.marks.get(XI_MARK, 0) <= 0:
        return
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    if len(pool) >= 2:
        answer = choose(w, ctx, sid, 'select_cards', choice_owner=target, target=target,
                        candidates=pool, min=2, max=2)
        picked = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(picked, list) or len(picked) != 2 or len(set(picked)) != 2:
            raise RuleError('善檄 requires two cards')
        if any(uid not in pool for uid in picked):
            raise RuleError('善檄 discard must use the offered cards')
        w.move_cards(picked, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    elif w.players[target].hp > 0:
        w.lose_hp(target, 1, source=owner)


# --- 孔融 -------------------------------------------------------------------

QIAN_MARK = '谦'


def _mark(w, pid, name):
    return w.players[pid].character.marks.get(name, 0)


def lirang_grant(rt, w, ctx, sid, effect):
    """礼让：其他角色摸牌阶段开始时，若没有“谦”，令其多摸两张并获得“谦”。"""
    owner = ctx['owner']
    source = ctx['event'].source
    if source in (None, owner) or not w.players[source].alive:
        return
    if _mark(w, owner, QIAN_MARK) > 0:
        return
    w.players[owner].character.marks[QIAN_MARK] = 1
    w.draw(source, 2, reason='lirang')


def _phase_discarded_cards(w, source):
    start = 0
    for index, event in enumerate(w.events):
        if event.event_type == 'PHASE_START_DISCARD' and event.source == source:
            start = index
    cards = []
    for event in w.events[start:]:
        if event.event_type != 'CARD_MOVE' or event.cancelled or event.source != source:
            continue
        destination = event.payload.get('to') or ()
        if destination and destination[0] == 'DISCARD_PILE':
            cards.extend(uid for uid in event.payload.get('cards', [])
                         if w.locate(uid)[0] == 'DISCARD_PILE')
    return list(dict.fromkeys(cards))


def lirang_take(rt, w, ctx, sid, effect):
    """礼让：有“谦”时，弃牌阶段结束可获得其弃置的至多两张牌。"""
    owner = ctx['owner']
    source = ctx['event'].source
    if source in (None, owner) or _mark(w, owner, QIAN_MARK) <= 0:
        return
    pool = _phase_discarded_cards(w, source)
    if not pool:
        return
    picked = []
    while pool and len(picked) < 2:
        options = [{'card': uid} for uid in pool] + [{'card': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        uid = answer.get('card') if isinstance(answer, dict) else None
        if uid is None:
            break
        if uid not in pool:
            raise RuleError('礼让 must take one of the discarded cards')
        pool.remove(uid)
        picked.append(uid)
    if picked:
        w.move_cards(picked, 'HAND', owner, reason='lirang', actor=owner, source_skill=sid)


def lirang_skip(rt, w, ctx, sid, effect):
    """礼让：有“谦”时跳过下一个摸牌阶段并移除“谦”。"""
    owner = ctx['owner']
    if _mark(w, owner, QIAN_MARK) <= 0:
        return
    w.skip_phase(owner, 'DRAW', skill=sid)
    w.players[owner].character.marks[QIAN_MARK] = 0


def mingshi(rt, w, ctx, sid, effect):
    """名仕：受伤后若有“谦”，来源弃一张区域内牌；黑色获得之，红色回复1点。"""
    owner = ctx['owner']
    event = ctx['event']
    source = event.source
    if _mark(w, owner, QIAN_MARK) <= 0:
        return
    if source in (None, owner) or not w.players[source].alive:
        return
    pool = list(w.cards_in_zones(source, ['HAND', 'EQUIPMENT']))
    pool.extend(w.zones.get(('JUDGE', source, None), []))
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=source,
                 target=source, candidates=pool)
    if uid not in pool:
        raise RuleError('名仕 must discard one card of the damage source')
    color = w.effective(uid, 'color', source)
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=source, source_skill=sid)
    if color == 'black':
        if w.locate(uid)[0] == 'DISCARD_PILE':
            w.move_cards([uid], 'HAND', owner, reason='mingshi', actor=owner, source_skill=sid)
    elif color == 'red' and w.players[owner].alive:
        w.recover(owner, 1, source=owner)


# --- 周处 -------------------------------------------------------------------

EQUIP_CATEGORIES = ('武器', '防具', '坐骑（-1）', '坐骑（+1）')
CATEGORIES = ('基本牌', '锦囊牌', '装备牌')
CHUHAI_STATUS = '#chuhai_status'   # ACTIVE / SUCCESS / FAILED


def xianghai_setup(rt, w, ctx, sid, effect):
    """乡害：锁定技，手牌区装备牌只能当酒使用（禁止原用途）。"""
    owner = ctx['owner']
    w.add_modifier(property='card_category_prohibited',
                   value={'categories': list(EQUIP_CATEGORIES)}, player=owner,
                   expires='PERMANENT', source_skill=sid)


def _chuhai_status(w, owner):
    return w.players[owner].character.skill_state.get(CHUHAI_STATUS, 'ACTIVE')


def _gain_from_piles(rt, w, ctx, sid, owner, category):
    pile = list(w.zones[('DRAW_PILE', None, None)]) + list(w.zones[('DISCARD_PILE', None, None)])
    pool = [uid for uid in pile if w.effective(uid, 'category', owner) == category]
    if not pool:
        return None
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('除害 must gain one card of the required category')
    w.move_cards([uid], 'HAND', owner, reason='chuhai', actor=owner, source_skill=sid)
    return uid


def chuhai(rt, w, ctx, sid, effect):
    """除害：摸一张后与一名其他角色拼点（点数+4-装备数）；
    赢则观看其手牌并获得其拥有的类型牌各一张。"""
    owner = ctx['owner']
    if _chuhai_status(w, owner) != 'ACTIVE':
        raise RuleError('除害 mission already resolved')
    targets = [pid for pid in _living(w) if pid != owner and w.cards_in(pid, '手牌')]
    if not targets:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('除害 requires an enumerated opponent')
    w.draw(owner, 1, reason='chuhai')
    bonus = max(0, 4 - len(w.players[owner].equipment_slots))
    pools = {owner: list(w.cards_in(owner, '手牌')),
             target: list(w.cards_in(target, '手牌'))}
    if not pools[owner]:
        return
    committed, won, pindian = _contest(w, ctx, sid, owner, target, pools, 'CHUHAI')
    ranks = pindian.payload['ranks_by_player']
    adjusted = ranks[owner] + bonus
    won = adjusted > ranks[target]
    pindian.payload.update(winner=owner if won else None,
                           result='WIN' if won else 'NOT_WIN',
                           adjusted_rank=adjusted)
    if not won and adjusted <= 6:
        w.players[owner].character.skill_state[CHUHAI_STATUS] = 'FAILED'
    if won:
        hand = list(w.cards_in(target, '手牌'))
        reveal = w._new('CARD_REVEAL', source=target, skill=sid,
                        payload={'cards': hand, 'visible_to': [owner]})
        w._stage(reveal, 'CARD_REVEALED')
        w._end(reveal)
        for category in CATEGORIES:
            if any(w.effective(uid, 'category', target) == category for uid in hand):
                _gain_from_piles(rt, w, ctx, sid, owner, category)
    rest = [u for u in committed.values() if w.locate(u)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='pindian_cleanup', actor=owner,
                     source_skill=sid)
    w._stage(pindian, 'PINDIAN_END')
    w._end(pindian)


def chuhai_success(rt, w, ctx, sid, effect):
    """使命成功：装备区不少于3张装备时，体力回复至上限，获得彰名，失去乡害。"""
    owner = ctx['owner']
    if _chuhai_status(w, owner) != 'ACTIVE':
        return
    player = w.players[owner]
    w.players[owner].character.skill_state[CHUHAI_STATUS] = 'SUCCESS'
    if player.hp < player.max_hp:
        w.recover(owner, player.max_hp - player.hp, source=owner)
    if 'skill' in effect:
        w.acquire_skill(owner, player.character.template_id, effect['skill'])
    lost = effect.get('lose')
    if lost and lost not in player.character.disabled_skills:
        player.character.disabled_skills.append(lost)


def zhangming_hit(rt, w, ctx, sid, effect):
    """彰名：伤害其他角色后，其随机弃一张手牌，拥有者获得其他类型牌各一张，
    这些牌不计入本回合手牌上限。"""
    owner = ctx['owner']
    target = ctx['event'].target
    if target in (None, owner) or target not in w.players or not w.players[target].alive:
        return
    hand = list(w.cards_in(target, '手牌'))
    if hand:
        discarded = w.rng.choice(sorted(hand))
        excluded = w.effective(discarded, 'category', target)
        w.move_cards([discarded], 'DISCARD_PILE', reason='discard', actor=target,
                     source_skill=sid)
        needed = [c for c in CATEGORIES if c != excluded]
    else:
        needed = list(CATEGORIES)
    gained = []
    for category in needed:
        uid = _gain_from_piles(rt, w, ctx, sid, owner, category)
        if uid:
            gained.append(uid)
    if gained:
        w.add_modifier(property='hand_limit', operation='ADD', value=len(gained),
                       player=owner, expires='TURN_END', source_skill=sid)


# --- 蒋钦 -------------------------------------------------------------------

def jianyi(rt, w, ctx, sid, effect):
    """俭衣：本回合有防具牌被弃置且仍在弃牌堆时，获得其中一张。"""
    owner = ctx['owner']
    start = 0
    for index, event in enumerate(w.events):
        if event.event_type == 'TURN_START':
            start = index
    pool = []
    for event in w.events[start:]:
        if event.event_type != 'CARD_MOVE' or event.cancelled:
            continue
        destination = event.payload.get('to') or ()
        if not destination or destination[0] != 'DISCARD_PILE':
            continue
        for uid in event.payload.get('cards', []):
            if w.locate(uid)[0] == 'DISCARD_PILE' and w.effective(uid, 'category') == '防具':
                pool.append(uid)
    pool = list(dict.fromkeys(pool))
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('俭衣 must gain one of the discarded armor cards')
    w.move_cards([uid], 'HAND', owner, reason='jianyi', actor=owner, source_skill=sid)


def shangyi(rt, w, ctx, sid, effect):
    """尚义：令目标查看你的手牌，然后你查看其手牌并获得其中一张。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('尚义 requires another living character')
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': list(w.cards_in(owner, '手牌')),
                             'visible_to': [target]})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    hand = list(w.cards_in(target, '手牌'))
    if not hand:
        return
    reveal = w._new('CARD_REVEAL', source=target, skill=sid,
                    payload={'cards': list(hand), 'visible_to': [owner]})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('尚义 must gain one of the target hand cards')
    w.move_cards([uid], 'HAND', owner, reason='shangyi', actor=owner, source_skill=sid)


# --- 蔡贞姬 -----------------------------------------------------------------

def sheyi(rt, w, ctx, sid, effect):
    """舍裔：将X张牌交给受伤角色（X为拥有者体力值），并防止此伤害。"""
    owner = ctx['owner']
    victim = ctx['event'].target
    count = w.players[owner].hp
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    if count <= 0 or len(pool) < count:
        return
    answer = choose(w, ctx, sid, 'select_cards', choice_owner=owner, target=owner,
                    candidates=pool, min=count, max=count)
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or len(picked) != count or len(set(picked)) != count:
        raise RuleError('舍裔 must give the required number of cards')
    if any(uid not in pool for uid in picked):
        raise RuleError('舍裔 must give the offered cards')
    w.move_cards(picked, 'HAND', victim, reason='sheyi', actor=owner, source_skill=sid)
    ctx['event'].cancelled = True
    ctx['event'].payload['prevented_by'] = sid


def _used_categories_this_turn(w):
    start = 0
    for index, event in enumerate(w.events):
        if event.event_type == 'TURN_START':
            start = index
    used = set()
    for event in w.events[start:]:
        if event.event_type != 'CARD_USE' or event.cancelled:
            continue
        category = (event.payload.get('card_view') or {}).get('category')
        if category:
            used.add(category)
    return used


def tianyin(rt, w, ctx, sid, effect):
    """天音：获得本回合未使用过的类型牌各一张；未获得则弃其他角色一张牌。"""
    owner = ctx['owner']
    used = _used_categories_this_turn(w)
    gained = 0
    for category in CATEGORIES:
        if category in used:
            continue
        pool = [uid for uid in w.zones[('DRAW_PILE', None, None)]
                if w.effective(uid, 'category', owner) == category]
        if not pool:
            continue
        uid = w.rng.choice(sorted(pool))
        w.move_cards([uid], 'HAND', owner, reason='tianyin', actor=owner, source_skill=sid)
        gained += 1
    if gained:
        return
    pool = []
    for pid in _living(w):
        if pid == owner:
            continue
        pool.extend(w.cards_in_zones(pid, ['HAND', 'EQUIPMENT']))
        pool.extend(w.zones.get(('JUDGE', pid, None), []))
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('天音 must discard one card of another character')
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)


# --- 羊祜 -------------------------------------------------------------------

MINGFA_KEY = '#mingfa_card'


def mingfa_reveal(rt, w, ctx, sid, effect):
    """明伐：结束阶段将一张手牌明置于旁，下个出牌阶段开始时可与其拼点。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    if not hand:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=hand)
    if uid not in hand:
        raise RuleError('明伐 must reveal one hand card')
    w.players[owner].character.skill_state[MINGFA_KEY] = uid
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': [uid], 'visible_to': list(w.players)})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)


def mingfa_contest(rt, w, ctx, sid, effect):
    """明伐：用明伐牌拼点（点数+2）；赢则获得其一张牌并随机获得点数少1的牌，
    没赢则本回合使用牌不能选择其他角色。"""
    owner = ctx['owner']
    uid = w.players[owner].character.skill_state.get(MINGFA_KEY)
    if not uid or w.locate(uid)[0] != 'HAND':
        w.players[owner].character.skill_state.pop(MINGFA_KEY, None)
        return
    targets = [pid for pid in _living(w) if pid != owner and w.cards_in(pid, '手牌')]
    if not targets:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('明伐 requires an enumerated opponent')
    w.players[owner].character.skill_state.pop(MINGFA_KEY, None)
    pools = {owner: [uid], target: list(w.cards_in(target, '手牌'))}
    committed, _, pindian = _contest(w, ctx, sid, owner, target, pools, 'MINGFA')
    ranks = dict(pindian.payload['ranks_by_player'])
    adjusted = ranks[owner] + 2
    pindian.payload.update(adjusted_rank=adjusted)
    won = adjusted > ranks[target]
    if won:
        pindian.payload.update(winner=owner, result='WIN')
        pool = list(w.cards_in(target, '手牌'))
        if pool:
            gained = choose(w, ctx, sid, 'select_skill_card', choice_owner=owner,
                            target=target, candidates=pool)
            if gained not in pool:
                raise RuleError('明伐 must gain one of the target cards')
            w.move_cards([gained], 'HAND', owner, reason='mingfa', actor=owner, source_skill=sid)
        wanted = adjusted - 1
        pool = [cid for cid in w.zones[('DRAW_PILE', None, None)]
                if w.effective(cid, 'rank', owner) == wanted]
        if pool:
            w.move_cards([w.rng.choice(sorted(pool))], 'HAND', owner, reason='mingfa',
                         actor=owner, source_skill=sid)
    else:
        pindian.payload.update(winner=None, result='NOT_WIN')
        w.add_modifier(property='use_self_target_only', value=True, player=owner,
                       expires='TURN_END', source_skill=sid)
    rest = [u for u in committed.values() if w.locate(u)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='pindian_cleanup', actor=owner,
                     source_skill=sid)
    w._stage(pindian, 'PINDIAN_END')
    w._end(pindian)


SLOT_FOR_CATEGORY = {'武器': 'weapon', '防具': 'armor',
                     '坐骑（-1）': 'offensive_mount', '坐骑（+1）': 'defensive_mount'}


def rongbei(rt, w, ctx, sid, effect):
    """戎备：令一名角色随机获得并使用其空装备栏对应类型的装备牌。"""
    owner = ctx['owner']
    targets = _living(w)
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('戎备 requires an enumerated character')
    for category, slot in SLOT_FOR_CATEGORY.items():
        if slot in w.players[target].equipment_slots:
            continue
        pool = [uid for uid in w.zones[('DRAW_PILE', None, None)]
                if w.effective(uid, 'category') == category]
        if not pool:
            continue
        uid = w.rng.choice(sorted(pool))
        w.move_cards([uid], 'HAND', target, reason='rongbei', actor=owner, source_skill=sid)
        try:
            w.equip(target, uid)
        except RuleError:
            w.move_cards([uid], 'DISCARD_PILE', reason='rongbei', actor=owner, source_skill=sid)


# --- 袁涣 -------------------------------------------------------------------

QINGJUE_DONE = '#qingjue_round'


def qingjue(rt, w, ctx, sid, effect):
    """请决：摸一张后与使用者拼点；赢则此牌无效，没赢则此牌目标改为拥有者。"""
    owner = ctx['owner']
    event = ctx['event']
    use_id = event.payload.get('use_id')
    use = next((e for e in w.events if e.event_id == use_id), None)
    if use is None:
        return
    source = use.source
    if source in (None, owner) or not w.players[source].alive:
        return
    w.draw(owner, 1, reason='qingjue')
    pools = {owner: list(w.cards_in(owner, '手牌')),
             source: list(w.cards_in(source, '手牌'))}
    if not pools[owner] or not pools[source]:
        return
    committed, won, pindian = _contest(w, ctx, sid, owner, source, pools, 'QINGJUE')
    if won:
        use.payload['effect_nullified_card'] = True
        use.payload['nullified_by'] = sid
    else:
        targets = list(use.payload.get('targets') or [])
        replaced = [owner if pid == event.target else pid for pid in targets]
        use.payload['targets'] = replaced
        use.payload['target_replaced_by'] = sid
    rest = [u for u in committed.values() if w.locate(u)[0] == 'PROCESSING']
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='pindian_cleanup', actor=owner,
                     source_skill=sid)
    w._stage(pindian, 'PINDIAN_END')
    w._end(pindian)


FENGJIE_KEY = '#fengjie_target'


def fengjie_choose(rt, w, ctx, sid, effect):
    """奉节：准备阶段指定一名其他角色，直到下回合开始。"""
    owner = ctx['owner']
    targets = [pid for pid in _living(w) if pid != owner]
    if not targets:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('奉节 requires an enumerated other character')
    w.players[owner].character.skill_state[FENGJIE_KEY] = target


def fengjie_clear(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    w.players[owner].character.skill_state.pop(FENGJIE_KEY, None)


def fengjie_act(rt, w, ctx, sid, effect):
    """奉节：目标角色的结束阶段，拥有者摸至4张或弃至其体力值。"""
    owner = ctx['owner']
    target = w.players[owner].character.skill_state.get(FENGJIE_KEY)
    if target is None or target not in w.players or not w.players[target].alive:
        return
    hp = w.players[target].hp
    options = []
    if len(w.cards_in(owner, '手牌')) < 4:
        options.append({'mode': 'draw'})
    if len(w.cards_in(owner, '手牌')) > hp:
        options.append({'mode': 'discard'})
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'draw':
        diff = 4 - len(w.cards_in(owner, '手牌'))
        if diff > 0:
            w.draw(owner, diff, reason='fengjie')
    elif mode == 'discard':
        pool = list(w.cards_in(owner, '手牌'))
        picked = []
        while pool and len(pool) + len(picked) > hp:
            options = [{'card': uid} for uid in pool]
            answer = choose(w, ctx, sid, 'choose_mode', options=options)
            uid = answer.get('card') if isinstance(answer, dict) else None
            if uid not in pool:
                raise RuleError('奉节 must discard one of the offered hand cards')
            pool.remove(uid)
            picked.append(uid)
        if picked:
            w.move_cards(picked, 'DISCARD_PILE', reason='discard', actor=owner,
                         source_skill=sid)


# --- 陈武董袭 ---------------------------------------------------------------

def yilie(rt, w, ctx, sid, effect):
    """毅烈：出牌阶段开始时选择额外使用杀或杀被闪抵消摸牌，或以背水兼得。"""
    owner = ctx['owner']
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'mode': 'extra_slash'}, {'mode': 'dodge_draw'},
                             {'mode': 'beishui'}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in ('extra_slash', 'dodge_draw', 'beishui'):
        raise RuleError('毅烈 requires one of the three options')
    if mode in ('extra_slash', 'beishui'):
        w.add_modifier(property='slash_limit', operation='ADD', value=1, player=owner,
                       expires='PHASE_END', source_skill=sid)
    if mode in ('dodge_draw', 'beishui'):
        w.turn_marks[(owner, sid, 'dodge_draw', w.turn_state['number'])] = True
    if mode == 'beishui':
        w.lose_hp(owner, 1, source=owner)


def fenming(rt, w, ctx, sid, effect):
    """奋命：令体力不大于拥有者的角色横置；已横置则获得其一张牌。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('奋命 requires another living character')
    if w.players[target].hp > w.players[owner].hp:
        raise RuleError('奋命 target must not have more hp')
    if not w.players[target].chained:
        w.set_chained(target, True)
        return
    pool = list(w.cards_in_zones(target, ['HAND', 'EQUIPMENT']))
    pool.extend(w.zones.get(('JUDGE', target, None), []))
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=owner,
                 target=target, candidates=pool)
    if uid not in pool:
        raise RuleError('奋命 must gain one of the target cards')
    w.move_cards([uid], 'HAND', owner, reason='fenming', actor=owner, source_skill=sid)


# --- 骆统 -------------------------------------------------------------------

QINZHENG_KEY = '#qinzheng_count'
QINZHENG_GAINS = {3: ['杀', '火杀', '雷杀', '闪'],
                  5: ['桃', '酒'],
                  8: ['无中生有', '决斗']}


def qinzheng(rt, w, ctx, sid, effect):
    """勤政：累计使用或打出第3/5/8的倍数张牌时，获得对应名称的随机牌。"""
    owner = ctx['owner']
    state = w.players[owner].character.skill_state
    count = state.get(QINZHENG_KEY, 0) + 1
    state[QINZHENG_KEY] = count
    gained = 0
    for step, names in QINZHENG_GAINS.items():
        if count % step != 0:
            continue
        pool = [uid for uid in w.zones[('DRAW_PILE', None, None)]
                if w.effective(uid, 'name', owner) in names]
        if not pool:
            continue
        uid = w.rng.choice(sorted(pool))
        w.move_cards([uid], 'HAND', owner, reason='qinzheng', actor=owner, source_skill=sid)
        gained += 1


# --- 高览 -------------------------------------------------------------------

def _skill_virtual_use(w, owner, sid, name, targets, category='基本牌', distance=False):
    targets = targets if isinstance(targets, list) else ([targets] if targets else [])
    virtual = w.virtual_card(name, [])
    virtual.update(source_skill=sid, category=category, rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': name,
                                      'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': True, 'ignore_distance': distance}
    try:
        w.use_card(owner, virtual, targets)
    finally:
        w._active_skill_use_permission = previous


def jungong(rt, w, ctx, sid, effect):
    """峻攻：弃X+1张牌或流失X+1点体力，视为使用无次数距离限制的杀；
    此杀造成伤害则本回合技能失效。"""
    owner = ctx['owner']
    turn = w.turn_state['number']
    if w.turn_marks.get((owner, sid, 'disabled', turn)):
        raise RuleError('峻攻 is disabled until end of turn')
    count = w.turn_marks.get((owner, sid, 'count', turn), 0)
    need = count + 1
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    options = []
    if len(pool) >= need:
        options.append({'mode': 'discard'})
    if w.players[owner].hp > need:
        options.append({'mode': 'lose_hp'})
    if not options:
        raise RuleError('峻攻 cannot pay the cost')
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 'discard':
        picked = choose(w, ctx, sid, 'select_cards', choice_owner=owner, target=owner,
                        candidates=pool, min=need, max=need)
        cards = picked.get('cards') if isinstance(picked, dict) else None
        if not isinstance(cards, list) or len(cards) != need or len(set(cards)) != need:
            raise RuleError('峻攻 requires the required number of cards')
        if any(uid not in pool for uid in cards):
            raise RuleError('峻攻 must discard the offered cards')
        w.move_cards(cards, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    elif mode == 'lose_hp':
        w.lose_hp(owner, need, source=owner)
    else:
        raise RuleError('峻攻 requires a cost choice')
    if not w.players[owner].alive or w.players[owner].hp <= 0:
        return
    w.turn_marks[(owner, sid, 'count', turn)] = need
    targets = [pid for pid in _living(w) if pid != owner]
    if not targets:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=targets)
    if target not in targets:
        raise RuleError('峻攻 requires an enumerated target')
    w.turn_marks[(owner, sid, 'pending', turn)] = True
    _skill_virtual_use(w, owner, sid, '杀', target, distance=True)


def jungong_hit(rt, w, ctx, sid, effect):
    """峻攻：此杀造成伤害则本回合技能失效。"""
    owner = ctx['owner']
    event = ctx['event']
    use = next((e for e in w.events if e.event_id == event.payload.get('card_use')), None)
    if use is None:
        return
    if (use.payload.get('card_view') or {}).get('source_skill') != sid:
        return
    w.turn_marks[(owner, sid, 'disabled', w.turn_state['number'])] = True


EFFECTS = {'DUANBI': duanbi, 'TONGDU': tongdu, 'YUEJIAN': yuejian, 'HEJI': heji,
           'LIUBING_SUIT': liubing_suit, 'LIUBING_GAIN': liubing_gain,
           'ZAOLI_MARK': zaoli_mark, 'ZAOLI_TURN': zaoli_turn,
           'YAJUN_CONTEST': yajun_contest, 'ZUNDI': zundi,
           'DIFEI': difei, 'YANJIAO': yanjiao, 'YANJIAO_TURN': yanjiao_turn,
           'WUKU_MARK': wuku_mark, 'SANCHEN': sanchen,
           'MIEWU': miewu, 'MIEWU_FLUSH': miewu_flush,
           'QINGYU': qingyu, 'QIAI': qiai, 'SHANXI': shanxi,
           'SHANXI_RECOVER': shanxi_recover,
           'LIRANG_GRANT': lirang_grant, 'LIRANG_TAKE': lirang_take,
           'LIRANG_SKIP': lirang_skip, 'MINGSHI': mingshi,
           'XIANGHAI_SETUP': xianghai_setup, 'CHUHAI': chuhai,
           'CHUHAI_SUCCESS': chuhai_success, 'ZHANGMING_HIT': zhangming_hit,
           'JIANYI': jianyi, 'SHANGYI': shangyi, 'SHEYI': sheyi, 'TIANYIN': tianyin,
           'MINGFA_REVEAL': mingfa_reveal, 'MINGFA_CONTEST': mingfa_contest,
           'RONGBEI': rongbei, 'QINGJUE': qingjue,
           'FENGJIE_CHOOSE': fengjie_choose, 'FENGJIE_CLEAR': fengjie_clear,
           'FENGJIE_ACT': fengjie_act,
           'YILIE': yilie, 'FENMING': fenming,
           'QINZHENG': qinzheng, 'JUNGONG': jungong, 'JUNGONG_HIT': jungong_hit}


def _selected_categories_distinct(w, ctx, args):
    cards = ctx['args'].get('cards') or []
    categories = {w.effective(uid, 'category', ctx['owner']) for uid in cards}
    return len(categories) == len(cards) and bool(cards)


def _heji_single_target(w, ctx, args):
    targets = args[0] or []
    return len(targets) == 1


def _other_hand_total(w, ctx, args):
    owner = args[0]
    return sum(len(w.cards_in(pid, '手牌')) for pid in _living(w) if pid != owner)


EXPRESSIONS = {'SELECTED_CATEGORIES_DISTINCT': _selected_categories_distinct,
               'HEJI_SINGLE_TARGET': _heji_single_target,
               'OTHER_HAND_TOTAL': _other_hand_total,
               'LIVING_COUNT': lambda w, ctx, args: len(_living(w)),
               'IS_PHYSICAL_USE': lambda w, ctx, args: args[0] is not None,
               'HP_ODD': lambda w, ctx, args: w.players[args[0]].hp % 2 == 1,
               'HP_MINUS_HAND': lambda w, ctx, args: max(
                   0, w.players[args[0]].hp - len(w.cards_in(args[0], '手牌'))),
               'CHUHAI_ACTIVE': lambda w, ctx, args: _chuhai_status(w, args[0]) == 'ACTIVE',
               'MINGFA_READY': lambda w, ctx, args: bool(
                   w.players[args[0]].character.skill_state.get(MINGFA_KEY))
               and w.locate(w.players[args[0]].character.skill_state.get(MINGFA_KEY))[0] == 'HAND',
               'TARGET_HAS_HAND': lambda w, ctx, args: bool(w.cards_in(args[0], '手牌')),
               'FENGJIE_ACTIVE': lambda w, ctx, args: (
                   w.players[args[1]].character.skill_state.get(FENGJIE_KEY) == args[0]),
               'YILIE_DODGE_READY': lambda w, ctx, args: bool(
                   w.turn_marks.get((args[0], 'limited.chenwudongxi.yilie',
                                     'dodge_draw', w.turn_state['number']))),
               'SINGLE_TARGET_USE': lambda w, ctx, args: _single_target_use(w, ctx, args[0])}
