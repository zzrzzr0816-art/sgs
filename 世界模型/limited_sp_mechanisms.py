"""限定/SP 系列机制函数。"""
import itertools

from .advanced_mechanisms import choose
from .core import RuleError

ZONES = ['HAND', 'EQUIPMENT', 'JUDGE']
SLASH = ['杀', '火杀', '雷杀']


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


# --- SP太史慈 ---------------------------------------------------------------

def _jixu_discard_and_slash(w, ctx, sid, owner, pid):
    if pid not in w.players or not w.players[pid].alive:
        return False
    cards = w.cards_in_zones(pid, ['HAND', 'EQUIPMENT'])
    if cards:
        uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=pid,
                     target=pid, candidates=cards)
        if uid not in cards:
            raise RuleError('击虚 must discard one card of the wrong guesser')
        w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    if not w.slash_reach_ok(owner, pid):
        return False
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, category='基本牌', rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': '杀',
                                      'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': True}
    try:
        w.use_card(owner, virtual, [pid])
    finally:
        w._active_skill_use_permission = previous
    return True


def _jixu_advance(w, ctx, sid, owner, state):
    while state.get('queue'):
        pid = state['queue'].pop(0)
        if _jixu_discard_and_slash(w, ctx, sid, owner, pid):
            return
    w.draw(owner, state.get('count', 0), reason='jixu')
    w.players[owner].character.skill_state.pop(sid, None)


def jixu(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    hp = w.players[owner].hp
    others = [pid for pid in _living(w) if pid != owner and w.players[pid].hp <= hp]
    if not others:
        return
    truth = any(w.effective(uid, 'name', owner) in SLASH
                for uid in w.cards_in(owner, '手牌'))
    wrong = []
    for pid in others:
        guess = choose(w, ctx, sid, 'jixu_guess', choice_owner=pid, target=pid)
        if guess is not truth:
            wrong.append(pid)
    if not wrong:
        w.skip_phase(owner, 'PLAY')
        return
    state = {'queue': list(wrong), 'count': len(wrong)}
    w.players[owner].character.skill_state[sid] = state
    _jixu_advance(w, ctx, sid, owner, state)


def jixu_flush(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict):
        return
    if not w.players[owner].alive:
        w.players[owner].character.skill_state.pop(sid, None)
        return
    _jixu_advance(w, ctx, sid, owner, state)


# --- SP姜维 -----------------------------------------------------------------

def kunfen(rt, w, ctx, sid, effect):
    """困奋：结束阶段失去1点体力，然后摸两张牌（濒死时不摸牌）。"""
    owner = ctx['owner']
    w.lose_hp(owner, 1, source=owner)
    if w.players[owner].alive and w.players[owner].hp > 0:
        w.draw(owner, 2, reason='kunfen')


def fengliang(rt, w, ctx, sid, effect):
    """逢亮：濒死时减1点体力上限，将体力回复至3点，然后获得指定技能。"""
    owner = ctx['owner']
    player = w.players[owner]
    if not player.alive:
        return
    w.change_max_hp(owner, -1)
    target = min(3, w.players[owner].max_hp)
    if w.players[owner].hp < target:
        w.recover(owner, target - w.players[owner].hp, source=owner)
    if 'skill' in effect:
        w.acquire_skill(owner, w.players[owner].character.template_id, effect['skill'])


# --- SP孙尚香 ---------------------------------------------------------------

LIANGZHU_KEY = '#liangzhu_targets'


def liangzhu(rt, w, ctx, sid, effect):
    """良助：其出牌阶段回复体力后，摸一张或令其摸两张。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    actual = event.payload.get('actual_amount', event.payload.get('amount', 0))
    if actual <= 0 or target not in w.players or not w.players[target].alive:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        w.draw(owner, 1, reason='liangzhu')
    elif mode == 2:
        w.draw(target, 2, reason='liangzhu')
        w.players[owner].character.skill_state.setdefault(LIANGZHU_KEY, set()).add(target)
    else:
        raise RuleError('良助 requires mode 1 or mode 2')


def fanxiang(rt, w, ctx, sid, effect):
    """返乡：加1点体力上限，回复1点体力，失去原技能并获得新技能。"""
    owner = ctx['owner']
    player = w.players[owner]
    w.change_max_hp(owner, 1)
    if w.players[owner].hp < w.players[owner].max_hp:
        w.recover(owner, 1, source=owner)
    lost = effect.get('lose')
    if lost and lost not in player.character.disabled_skills:
        player.character.disabled_skills.append(lost)
    player.character.skill_state.pop(LIANGZHU_KEY, None)
    if 'skill' in effect:
        w.acquire_skill(owner, player.character.template_id, effect['skill'])


def _liangzhu_wounded_target(w, ctx, args):
    owner = args[0]
    targets = w.players[owner].character.skill_state.get(LIANGZHU_KEY) or ()
    return any(pid in w.players and w.players[pid].alive
               and w.players[pid].hp < w.players[pid].max_hp for pid in targets)


# --- SP庞德 -----------------------------------------------------------------

def juesi(rt, w, ctx, sid, effect):
    """决死：目标弃一张牌；若不是杀，拥有者获得之并视为对其使用决斗。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('决死 requires another living character')
    pool = w.cards_in_zones(target, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                 target=target, candidates=pool)
    if uid not in pool:
        raise RuleError('决死 discard must be one of the target cards')
    is_slash = w.effective(uid, 'name', target) in SLASH
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    if is_slash:
        return
    w.move_cards([uid], 'HAND', owner, reason='skill_gain', actor=owner, source_skill=sid)
    virtual = w.virtual_card('决斗', [])
    virtual.update(source_skill=sid, rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': '决斗',
                                      'authorized_stage': 'SKILL_REQUEST', 'ignore_limit': True}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


# --- SP徐庶 -----------------------------------------------------------------

def _dealt_damage_this_turn(w, actor):
    start = 0
    for index, event in enumerate(w.events):
        if event.event_type == 'TURN_START' and event.source == actor:
            start = index
    return any(event.event_type == 'DAMAGE' and event.source == actor and not event.cancelled
               and event.payload.get('final_amount', 0) > 0 for event in w.events[start:])


def zhuhai(rt, w, ctx, sid, effect):
    """诛害：弃一张牌，视为对结束阶段的回合角色使用无距离限制的杀。"""
    owner = ctx['owner']
    target = ctx['event'].source
    if target not in w.players or target == owner or not w.players[target].alive:
        return
    pool = w.cards_in_zones(owner, ['HAND', 'EQUIPMENT'])
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('诛害 requires one of the owner cards')
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    virtual = w.virtual_card('杀', [])
    virtual.update(source_skill=sid, rank_verification='pending')
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': '杀',
                                      'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': True, 'ignore_distance': True}
    try:
        w.use_card(owner, virtual, [target])
    finally:
        w._active_skill_use_permission = previous


def jianyan(rt, w, ctx, sid, effect):
    """荐言：选择一种类型或颜色，随机亮出牌堆中一张，令一名男性角色获得之。"""
    owner = ctx['owner']
    modes = ['基本牌', '锦囊牌', '装备牌', 'red', 'black']
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': m} for m in modes])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode not in modes:
        raise RuleError('荐言 requires a card category or color')
    pile = list(w.zones[('DRAW_PILE', None, None)])
    if mode in ('red', 'black'):
        candidates = [uid for uid in pile if w.effective(uid, 'color', owner) == mode]
    else:
        candidates = [uid for uid in pile if w.effective(uid, 'category', owner) == mode]
    if not candidates:
        return
    uid = w.rng.choice(sorted(candidates))
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': [uid], 'visible_to': list(w.players)})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    males = [pid for pid in w.players if w.players[pid].alive and w.gender_of(pid) == 'male']
    if not males:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=males)
    if target not in males:
        raise RuleError('荐言 requires a male character')
    w.move_cards([uid], 'HAND', target, reason='jianyan', actor=owner, source_skill=sid)


# --- SP曹仁 -----------------------------------------------------------------

def _reveal_to_owner(w, ctx, sid, cards, viewer):
    event = w._new('CARD_REVEAL', source=viewer, skill=sid,
                   payload={'cards': list(cards), 'visible_to': [viewer, ctx['owner']]})
    w._stage(event, 'CARD_REVEALED')
    w._end(event)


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


def weikui(rt, w, ctx, sid, effect):
    """伪溃：失去1点体力并观看目标手牌；有闪则视为出杀且本回合距离为1，
    否则弃目标一张手牌。"""
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or target == owner or not w.players[target].alive:
        raise RuleError('伪溃 requires another living character')
    w.lose_hp(owner, 1, source=owner)
    if not w.players[owner].alive or w.players[owner].hp <= 0:
        return
    hand = list(w.cards_in(target, '手牌'))
    if not hand:
        return
    _reveal_to_owner(w, ctx, sid, hand, target)
    if any(w.effective(uid, 'name', target) == '闪' for uid in hand):
        w.add_modifier(property='distance', operation='SET', value=1, player=owner,
                       card=target, expires='TURN_END', source_skill=sid)
        _skill_virtual_use(w, owner, sid, '杀', target)
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=owner,
                 target=target, candidates=hand)
    if uid not in hand:
        raise RuleError('伪溃 must discard one of the viewed hand cards')
    w.move_cards([uid], 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)


def lizhan(rt, w, ctx, sid, effect):
    """励战：令任意名已受伤的角色各摸一张牌。"""
    owner = ctx['owner']
    pool = [pid for pid in w.players if w.players[pid].alive
            and w.players[pid].hp < w.players[pid].max_hp]
    picked = []
    while pool:
        options = [{'target': pid} for pid in pool] + [{'target': None}]
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        target = answer.get('target') if isinstance(answer, dict) else None
        if target is None:
            break
        if target not in pool:
            raise RuleError('励战 requires an enumerated wounded target')
        picked.append(target)
        pool.remove(target)
    for pid in picked:
        w.draw(pid, 1, reason='lizhan')


# --- SP蔡文姬 ---------------------------------------------------------------

def chenqing(rt, w, ctx, sid, effect):
    """陈情：令一名其他角色摸四弃四；若花色各不相同，视为对濒死角色使用桃。"""
    owner = ctx['owner']
    dying = ctx['event'].target
    candidates = [pid for pid in w.players if w.players[pid].alive and pid != dying]
    if not candidates:
        return
    actor = choose(w, ctx, sid, 'select_player', candidates=candidates)
    if actor not in candidates:
        raise RuleError('陈情 requires an enumerated character')
    w.draw(actor, 4, reason='chenqing')
    hand = list(w.cards_in(actor, '手牌'))
    count = min(4, len(hand))
    if count <= 0:
        return
    answer = choose(w, ctx, sid, 'select_cards', choice_owner=actor, target=actor,
                    candidates=hand, min=count, max=count)
    picked = answer.get('cards') if isinstance(answer, dict) else None
    if not isinstance(picked, list) or len(picked) != count or len(set(picked)) != count:
        raise RuleError('陈情 must discard four cards')
    if any(uid not in hand for uid in picked):
        raise RuleError('陈情 discard must use the drawn hand cards')
    suits = {w.effective(uid, 'suit', actor) for uid in picked}
    w.move_cards(picked, 'DISCARD_PILE', reason='discard', actor=actor, source_skill=sid)
    if len(suits) == 4 and w.players[dying].alive:
        w.recover(dying, 1, source=actor)


MOSHI_EXCLUDED = ['无懈可击', '乐不思蜀', '兵粮寸断', '闪电']


def moshi_record(rt, w, ctx, sid, effect):
    """默识：记录出牌阶段内使用过的前两张基本牌或普通锦囊牌。"""
    owner = ctx['owner']
    event = ctx['event']
    name = event.payload.get('name')
    category = (event.payload.get('card_view') or {}).get('category')
    if name in MOSHI_EXCLUDED or category not in ('基本牌', '锦囊牌'):
        return
    state = w.players[owner].character.skill_state.setdefault(sid, {})
    if state.get('turn') != w.turn_state['number']:
        state.clear()
        state.update(turn=w.turn_state['number'], cards=[])
    if len(state['cards']) < 2:
        state['cards'].append(name)


def moshi_start(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('turn') != w.turn_state['number'] or not state.get('cards'):
        return
    w.players[owner].character.skill_state[sid] = {'queue': list(state['cards']),
                                                   'turn': state['turn']}
    _moshi_advance(w, ctx, sid, owner)


def _moshi_advance(w, ctx, sid, owner):
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict) or 'queue' not in state:
        return
    if not w.players[owner].alive or w.match_state['ended']:
        w.players[owner].character.skill_state.pop(sid, None)
        return
    from .agent_api import target_sets
    while state['queue']:
        name = state['queue'].pop(0)
        groups = list(target_sets(w, owner, name, []))
        if not groups:
            continue
        options = [{'name': name, 'targets': group} for group in groups]
        options.append({'name': None})
        answer = choose(w, ctx, sid, 'choose_mode', options=options)
        answered = answer.get('name') if isinstance(answer, dict) else None
        if answered is None:
            break
        if answered != name:
            raise RuleError('默识 requires the recorded card name')
        targets = answer.get('targets') or []
        _skill_virtual_use(w, owner, sid, name, targets,
                           category='锦囊牌' if name not in ('杀', '火杀', '雷杀', '桃', '酒', '闪')
                           else '基本牌', distance=True)
        return
    w.players[owner].character.skill_state.pop(sid, None)


def moshi_flush(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict) or 'queue' not in state:
        return
    _moshi_advance(w, ctx, sid, owner)


# --- SP赵云 -----------------------------------------------------------------

def chongzhen(rt, w, ctx, sid, effect):
    """冲阵：发动龙胆使用或打出一张手牌后，获得对方一张手牌。"""
    owner = ctx['owner']
    event = ctx['event']
    target = None
    if event.event_type == 'CARD_USE':
        targets = event.payload.get('targets') or []
        target = targets[0] if targets else None
    else:
        window_id = event.payload.get('window_id')
        window = next((x for x in w.response_windows if x.window_id == window_id), None)
        source = next((e for e in w.events if window and e.event_id == window.source_event), None)
        if source is not None:
            target = source.source
    if target in (None, owner) or target not in w.players or not w.players[target].alive:
        return
    hand = list(w.cards_in(target, '手牌'))
    if not hand:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=owner,
                 target=target, candidates=hand)
    if uid not in hand:
        raise RuleError('冲阵 must gain one of the opponent hand cards')
    w.move_cards([uid], 'HAND', owner, reason='chongzhen', actor=owner, source_skill=sid)


# --- SP马超 -----------------------------------------------------------------

def shichou_return(rt, w, ctx, sid, effect):
    """誓仇：使用的杀结算结束后未造成伤害，则获得此杀。"""
    owner = ctx['owner']
    event = ctx['event']
    if (event.payload.get('card_view') or {}).get('name') not in SLASH:
        return
    damaged = any(e.event_type == 'DAMAGE' and not e.cancelled
                  and e.payload.get('final_amount', 0) > 0
                  and e.payload.get('card_use') == event.event_id for e in w.events)
    if damaged:
        return
    cards = [uid for uid in (event.payload.get('subcards') or [])
             if w.locate(uid)[0] in ('PROCESSING', 'DISCARD_PILE', 'TABLE')]
    if cards:
        w.move_cards(cards, 'HAND', owner, reason='shichou', actor=owner, source_skill=sid)


# --- SP黄月英 ---------------------------------------------------------------

def jiqiao(rt, w, ctx, sid, effect):
    """机巧：弃任意张装备牌，亮出牌堆顶两倍数量的牌，获得其中非装备牌。"""
    owner = ctx['owner']
    cards = list(ctx['args'].get('cards') or [])
    if cards:
        w.move_cards(cards, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    count = 2 * len(cards)
    if count <= 0:
        return
    revealed = w.take_top_cards(count, reason='jiqiao')
    if not revealed:
        return
    event = w._new('CARD_REVEAL', source=owner, skill=sid,
                   payload={'cards': list(revealed), 'visible_to': list(w.players)})
    w._stage(event, 'CARD_REVEALED')
    w._end(event)
    gain = [uid for uid in revealed if w.effective(uid, 'category', owner) != '装备牌']
    rest = [uid for uid in revealed if uid not in gain]
    if gain:
        w.move_cards(gain, 'HAND', owner, reason='jiqiao', actor=owner, source_skill=sid)
    if rest:
        w.move_cards(rest, 'DISCARD_PILE', reason='jiqiao', actor=owner, source_skill=sid)


EFFECTS = {'JIXU': jixu, 'JIXU_FLUSH': jixu_flush,
           'KUNFEN': kunfen, 'FENGLIANG': fengliang,
           'LIANGZHU': liangzhu, 'FANXIANG': fanxiang,
           'JUESI': juesi, 'ZHUHAI': zhuhai, 'JIANYAN': jianyan,
           'WEIKUI': weikui, 'LIZHAN': lizhan,
           'CHENQING': chenqing, 'MOSHI_RECORD': moshi_record,
           'MOSHI_START': moshi_start, 'MOSHI_FLUSH': moshi_flush,
           'CHONGZHEN': chongzhen, 'SHICHOU_RETURN': shichou_return,
           'JIQIAO': jiqiao}
EXPRESSIONS = {'LIANGZHU_WOUNDED_TARGET': _liangzhu_wounded_target,
               'DAMAGE_DEALT_THIS_TURN': lambda w, ctx, args: _dealt_damage_this_turn(w, args[0])}


def choice_values(error, ref):
    request = error.request
    if request['type'] == 'jixu_guess':
        return [True, False]
    return None
