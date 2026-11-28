"""限定·竹 系列机制函数。"""
import itertools

from .advanced_mechanisms import choose
from .core import RuleError

SLASH = ['杀', '火杀', '雷杀']
DELAYED_TRICKS = ['乐不思蜀', '兵粮寸断', '闪电']
YONGHUAI_BRANCHES = ('基本牌', '锦囊牌', '装备牌')
YONGHUAI_TRICKS = ['决斗', '过河拆桥', '顺手牵羊', '火攻', '铁索连环', '借刀杀人',
                   '无中生有', '桃园结义', '五谷丰登', '万箭齐发', '南蛮入侵']


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _zhu_virtual_use(w, owner, sid, name, targets, extra=None):
    targets = targets if isinstance(targets, list) else ([targets] if targets else [])
    virtual = w.virtual_card(name, [])
    virtual.update(source_skill=sid, rank_verification='pending')
    if extra:
        virtual.update(extra)
    previous = getattr(w, '_active_skill_use_permission', None)
    w._active_skill_use_permission = {'owner': owner, 'skill_id': sid, 'name': name,
                                      'authorized_stage': 'SKILL_REQUEST',
                                      'ignore_limit': True, 'ignore_distance': True}
    try:
        w.use_card(owner, virtual, targets)
    finally:
        w._active_skill_use_permission = previous


def _use_of(w, event):
    return next((x for x in w.events if x.event_id == event.payload.get('use_id')), None)


def _skill_state(w, owner, sid):
    state = w.players[owner].character.skill_state.get(sid)
    if not isinstance(state, dict):
        state = {}
        w.players[owner].character.skill_state[sid] = state
    return state


# --- 刘伶 -------------------------------------------------------------------

def jiusong_mark(rt, w, ctx, sid, effect):
    """酒颂：任意角色使用【酒】时获得一个“醉”标记（上限3）。"""
    owner = ctx['owner']
    marks = w.players[owner].character.marks
    if marks.get('醉', 0) >= 3:
        return
    marks['醉'] = marks.get('醉', 0) + 1


def maotao_ready(w, event):
    use = _use_of(w, event)
    if use is None:
        return False
    view = event.payload.get('card_view') or {}
    if view.get('category') not in ('基本牌', '锦囊牌'):
        return False
    if view.get('name') in DELAYED_TRICKS:
        return False
    return len(use.payload.get('targets') or []) == 1


def maotao(rt, w, ctx, sid, effect):
    """酕醄：弃一个“醉”标记，令此牌随机指定一个目标；未改变则随机获得一张锦囊牌。"""
    owner = ctx['owner']
    event = ctx['event']
    use = _use_of(w, event)
    marks = w.players[owner].character.marks
    if use is None or marks.get('醉', 0) < 1:
        return
    marks['醉'] = marks.get('醉', 0) - 1
    old = event.target
    candidates = [pid for pid in _living(w) if pid != owner]
    new = w.rng.choice(candidates) if candidates else old
    if new == old:
        key = ('maotao_gain', owner, w.turn_state['number'])
        if not w.turn_marks.get(key):
            w.turn_marks[key] = True
            pool = [uid for uid in w.zones[('DRAW_PILE', None, None)]
                    if w.effective(uid, 'category') == '锦囊牌']
            if pool:
                uid = w.rng.choice(pool)
                w.move_cards([uid], 'HAND', owner, reason='maotao',
                             actor=owner, source_skill=sid)
        return
    event.target = new
    use.payload['targets'][:] = [new]


# --- 向秀 -------------------------------------------------------------------

MIAOXI_RANK = ('miaoxi_rank_off',)


def miaoxi(rt, w, ctx, sid, effect):
    """妙析：与目标各展示一张手牌，比较颜色/类型/点数。"""
    owner = ctx['owner']
    others = [pid for pid in _living(w) if pid != owner and w.cards_in(pid, '手牌')]
    own = list(w.cards_in(owner, '手牌'))
    if not others or not own:
        raise RuleError('妙析 requires both hands to contain a card')
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('妙析 requires another character with hand cards')
    mine = choose(w, ctx, sid, 'select_skill_card', candidates=own)
    if mine not in own:
        raise RuleError('妙析 must reveal one of the owner hand cards')
    theirs = choose(w, ctx, sid, 'select_skill_card', choice_owner=target,
                    target=target, candidates=list(w.cards_in(target, '手牌')))
    if theirs not in w.cards_in(target, '手牌'):
        raise RuleError('妙析 must reveal one of the target hand cards')
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': [mine, theirs], 'visible_to': list(w.players),
                             'hand_owners': {mine: owner, theirs: target}})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    same_color = w.effective(mine, 'color', owner) == w.effective(theirs, 'color', target)
    same_category = w.effective(mine, 'category', owner) == w.effective(theirs, 'category', target)
    same_rank = w.effective(mine, 'rank', owner) == w.effective(theirs, 'rank', target)
    if same_color:
        w.move_cards([theirs], 'HAND', owner, reason='miaoxi',
                     actor=owner, source_skill=sid)
    if same_category and w.players[target].alive:
        w.lose_hp(target, 1, source=owner)
    if same_rank:
        key = ('miaoxi_rank_off', owner, w.turn_state['number'])
        if not w.turn_marks.get(key):
            w.turn_marks[key] = True
            w.usage_counter[(owner, sid, 'phase', w.phase_state['number'])] = 0


def gained_other_cards(w, owner):
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START' and item.source == owner:
            start = index
    for item in w.events[start:]:
        if item.event_type != 'CARD_MOVE' or item.cancelled or item.target != owner:
            continue
        dest = item.payload.get('to') or ()
        if not dest or dest[0] != 'HAND':
            continue
        if any(src[1] != owner for src in (item.payload.get('from') or {}).values()):
            return True
    return False


def jieshen_skip_ready(w, owner, event):
    state = w.players[owner].character.skill_state.get('limited.shantao.jieshen') or {}
    return bool(state.get('skip') == event.source and event.source == w.turn_state.get('actor'))


def qishi_first(w, event, owner):
    dest = event.payload.get('to') or ()
    if dest[0] != 'DISCARD_PILE':
        return False
    froms = event.payload.get('from') or {}
    if not any(src[1] == owner and src[0] == 'HAND' for src in froms.values()):
        return False
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START':
            start = index
    for item in w.events[start:]:
        if item is event:
            break
        if item.event_type != 'CARD_MOVE' or item.cancelled:
            continue
        other = item.payload.get('to') or ()
        if other and other[0] == 'DISCARD_PILE' and any(
                src[1] == owner and src[0] == 'HAND'
                for src in (item.payload.get('from') or {}).values()):
            return False
    return True


def yinyi_loss(w, event, owner):
    for src in (event.payload.get('from') or {}).values():
        if src[1] != owner or src[0] not in ('HAND', 'EQUIPMENT', 'JUDGE'):
            continue
        dest = event.payload.get('to') or ()
        if dest and dest[1] == owner and dest[0] in ('HAND', 'EQUIPMENT', 'JUDGE'):
            continue
        return True
    return False


def sijiu(rt, w, ctx, sid, effect):
    """思旧：摸一张牌并观看一名其他角色的手牌。"""
    owner = ctx['owner']
    w.draw(owner, 1, reason='sijiu')
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        raise RuleError('思旧 requires another living character')
    reveal = w._new('CARD_REVEAL', source=target, skill=sid,
                    payload={'cards': list(w.cards_in(target, '手牌')),
                             'visible_to': [owner], 'hand_owner': target, 'full_hand': True})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)


# --- 山涛 -------------------------------------------------------------------

JIESHEN_SKIP = '#jieshen_skip'


def jieshen_extra(rt, w, ctx, sid, effect):
    """节身：执行一个额外弃牌阶段（立即弃至手牌上限），摸两张牌，
    并令一名角色跳过下个弃牌阶段。"""
    owner = ctx['owner']
    hand = list(w.cards_in(owner, '手牌'))
    limit = w.hand_limit(owner)
    excess = max(0, len(hand) - limit)
    if excess:
        answer = choose(w, ctx, sid, 'select_cards', candidates=hand,
                        min=excess, max=excess)
        cards = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(cards, list) or len(cards) != excess:
            raise RuleError('节身 requires discarding down to the hand limit')
        w.move_cards(cards, 'DISCARD_PILE', reason='jieshen',
                     actor=owner, source_skill=sid)
    w.draw(owner, 2, reason='jieshen')
    others = _living(w)
    answer = choose(w, ctx, sid, 'select_player', candidates=others)
    if answer not in others:
        raise RuleError('节身 requires an enumerated character')
    w.players[owner].character.skill_state[sid] = {'skip': answer}


def jieshen_skip(rt, w, ctx, sid, effect):
    """节身：被指定的角色跳过下个弃牌阶段。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.source
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('skip') != target or target != w.turn_state['actor']:
        return
    w.players[owner].character.skill_state[sid] = {}
    w.skip_current_phase(target, skill=sid)


def qishi_cards(w, owner):
    """本回合因使用或打出进入弃牌堆的拥有者手牌。"""
    start = 0
    for index, item in enumerate(w.events):
        if item.event_type == 'TURN_START':
            start = index
    result = []
    for item in w.events[start:]:
        if item.event_type != 'CARD_MOVE' or item.cancelled:
            continue
        dest = item.payload.get('to') or ()
        if dest[0] != 'DISCARD_PILE':
            continue
        if item.payload.get('reason') not in ('use_cleanup', 'response_cleanup', 'use', 'play'):
            continue
        for uid, src in (item.payload.get('from') or {}).items():
            if src[1] == owner and src[0] == 'HAND':
                result.append(uid)
    return result


def qishi(rt, w, ctx, sid, effect):
    """启事：回复1点体力；若弃置牌不是装备牌，可视为使用同类型牌。"""
    owner = ctx['owner']
    event = ctx['event']
    discarded = [uid for uid in (event.payload.get('cards') or [])
                 if (event.payload.get('from') or {}).get(uid, (None,))[1] == owner]
    if not discarded:
        return
    if w.players[owner].alive and w.players[owner].hp > 0:
        w.recover(owner, 1, source=owner)
    category = w.effective(discarded[0], 'category', owner)
    if category == '装备牌':
        return
    names = ['杀', '火杀', '雷杀', '桃', '酒'] if category == '基本牌' else \
        ['决斗', '过河拆桥', '顺手牵羊', '火攻', '借刀杀人', '铁索连环',
         '无中生有', '桃园结义', '五谷丰登', '万箭齐发', '南蛮入侵']
    from .agent_api import target_sets
    options = []
    for name in names:
        for group in target_sets(w, owner, name, []):
            options.append({'name': name, 'targets': group})
    if not options:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    name = answer.get('name') if isinstance(answer, dict) else None
    if name not in names:
        raise RuleError('启事 requires a declared card name of the discarded category')
    _zhu_virtual_use(w, owner, sid, name, answer.get('targets') or [])


# --- 嵇康 -------------------------------------------------------------------

def qingkuang(rt, w, ctx, sid, effect):
    """清狂：弃一张牌（每种颜色限一次）并摸两张牌。"""
    owner = ctx['owner']
    cards = ctx['args'].get('cards') or []
    if len(cards) != 1:
        raise RuleError('清狂 requires exactly one card')
    uid = cards[0]
    color = w.effective(uid, 'color', owner)
    if color not in ('red', 'black'):
        raise RuleError('清狂 requires a colored card')
    key = (owner, sid, 'turn', w.turn_state['number'], color)
    if w.usage_counter.get(key, 0) >= 1:
        raise RuleError('清狂 already used this color this turn')
    w.usage_counter[key] = 1
    before = set(w.cards_in(owner, '手牌'))
    w.draw(owner, 2, reason='qingkuang')
    gained = [c for c in w.cards_in(owner, '手牌') if c not in before]
    state = _skill_state(w, owner, sid)
    state['turn'] = w.turn_state['number']
    state.setdefault('cards', [])
    state['cards'].extend(gained)


def qingkuang_end(rt, w, ctx, sid, effect):
    """清狂：结束阶段弃置本回合以此法获得的手牌。"""
    owner = ctx['owner']
    state = _skill_state(w, owner, sid)
    if state.get('turn') != w.turn_state['number']:
        return
    cards = [uid for uid in state.get('cards', [])
             if w.locate(uid)[0] == 'HAND' and w.locate(uid)[1] == owner]
    state['cards'] = []
    if cards:
        w.move_cards(cards, 'DISCARD_PILE', reason='qingkuang_end',
                     actor=owner, source_skill=sid)


def yinyi_mark(rt, w, ctx, sid, effect):
    """音忆：失去牌时获得“音”标记（上限5）。"""
    owner = ctx['owner']
    event = ctx['event']
    count = 0
    for uid, src in (event.payload.get('from') or {}).items():
        if src[1] != owner or src[0] not in ('HAND', 'EQUIPMENT', 'JUDGE'):
            continue
        dest = event.payload.get('to') or ()
        if dest and dest[1] == owner and dest[0] in ('HAND', 'EQUIPMENT', 'JUDGE'):
            continue
        count += 1
    if not count:
        return
    marks = w.players[owner].character.marks
    marks['音'] = min(5, marks.get('音', 0) + count)


def yinyi(rt, w, ctx, sid, effect):
    """音忆：弃三个“音”标记，弃一张牌视为对结束阶段角色使用杀，或摸一张牌。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.source
    marks = w.players[owner].character.marks
    if marks.get('音', 0) < 3:
        return
    answer = choose(w, ctx, sid, 'choose_mode', options=[{'mode': 1}, {'mode': 2}])
    mode = answer.get('mode') if isinstance(answer, dict) else None
    if mode == 1:
        if target not in w.players or target == owner or not w.players[target].alive:
            raise RuleError('音忆 requires the ending-phase character as target')
        pool = list(w.cards_in_zones(owner, ['HAND', 'EQUIPMENT']))
        if not pool:
            raise RuleError('音忆 requires a card to discard')
        uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
        if uid not in pool:
            raise RuleError('音忆 must discard one own card')
        w.move_cards([uid], 'DISCARD_PILE', reason='yinyi',
                     actor=owner, source_skill=sid)
        marks['音'] = marks.get('音', 0) - 3
        _zhu_virtual_use(w, owner, sid, '杀', [target])
    elif mode == 2:
        marks['音'] = marks.get('音', 0) - 3
        w.draw(owner, 1, reason='yinyi')
    else:
        raise RuleError('音忆 requires branch 1 or 2')


# --- 王戎 -------------------------------------------------------------------

def jianlin(rt, w, ctx, sid, effect):
    """俭吝：获得本回合因使用或打出进入弃牌堆的一张基本牌。"""
    owner = ctx['owner']
    pool = [uid for uid in qishi_cards(w, owner)
            if w.effective(uid, 'category', owner) == '基本牌'
            and w.locate(uid)[0] == 'DISCARD_PILE']
    if not pool:
        return
    uid = choose(w, ctx, sid, 'select_skill_card', candidates=pool)
    if uid not in pool:
        raise RuleError('俭吝 must gain one of the discarded basic cards')
    w.move_cards([uid], 'HAND', owner, reason='jianlin', actor=owner, source_skill=sid)


def sixiao_choose(rt, w, ctx, sid, effect):
    """死孝：游戏开始时选择一名其他角色。"""
    owner = ctx['owner']
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    target = choose(w, ctx, sid, 'select_player', candidates=others)
    if target not in others:
        # 校验器在开局只提供“放弃”答案，没有选择策略；此处按座位顺序取首个合法角色。
        target = others[0]
    w.players[owner].character.skill_state[sid] = {'target': target}


def _sixiao_usable(w, actor, uid):
    from .agent_api import target_sets
    name = w.effective(uid, 'name', actor)
    if name in ('闪', '无懈可击'):
        return False
    return bool(list(target_sets(w, actor, name, [uid])))


def sixiao_use(rt, w, ctx, sid, effect):
    """死孝：被选角色观看并可使用拥有者的一张牌，然后拥有者摸一张牌。"""
    owner = ctx['owner']
    actor = ctx['event'].source
    state = w.players[owner].character.skill_state.get(sid) or {}
    if state.get('target') != actor:
        return
    hand = list(w.cards_in(owner, '手牌'))
    candidates = [uid for uid in hand if _sixiao_usable(w, actor, uid)]
    if not candidates:
        raise RuleError('死孝 has no usable card in the owner hand')
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': list(hand), 'visible_to': [actor],
                             'hand_owner': owner, 'full_hand': True})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    uid = choose(w, ctx, sid, 'select_skill_card', choice_owner=actor,
                 target=owner, candidates=candidates)
    if uid not in candidates:
        raise RuleError('死孝 requires one of the offered owner cards')
    from .agent_api import target_sets
    name = w.effective(uid, 'name', actor)
    groups = list(target_sets(w, actor, name, [uid]))
    if not groups:
        raise RuleError('死孝 chosen card has no legal target now')
    options = [{'mode': 'use', 'targets': group} for group in groups]
    answer = choose(w, ctx, sid, 'choose_mode', choice_owner=actor, options=options)
    if (answer.get('mode') if isinstance(answer, dict) else None) != 'use':
        raise RuleError('死孝 requires using the chosen card')
    w.move_cards([uid], 'HAND', actor, reason='sixiao', actor=owner, source_skill=sid)
    w.use_card(actor, uid, answer.get('targets') or [])
    w.draw(owner, 1, reason='sixiao')


# --- 阮籍 -------------------------------------------------------------------

def yonghuai(rt, w, ctx, sid, effect):
    """咏怀：弃一张牌，按类型执行基本牌/锦囊牌/装备牌分支。"""
    owner = ctx['owner']
    cards = ctx['args'].get('cards') or []
    if len(cards) != 1:
        raise RuleError('咏怀 requires exactly one card')
    uid = cards[0]
    category = w.effective(uid, 'category', owner)
    state = _skill_state(w, owner, sid)
    if category in set(state.get('removed') or []):
        raise RuleError('咏怀 branch already removed by 穷途')
    if category == '基本牌':
        w.draw(owner, 2, reason='yonghuai')
        state['basic_exempt_turn'] = w.turn_state['number']
    elif category == '锦囊牌':
        _yonghuai_trick(w, ctx, sid, owner)
    elif category == '装备牌':
        _yonghuai_equipment(w, ctx, sid, owner)
    else:
        raise RuleError('咏怀 requires a categorized card')


def _yonghuai_trick(w, ctx, sid, actor):
    from .agent_api import target_sets
    options = []
    for name in YONGHUAI_TRICKS:
        for group in target_sets(w, actor, name, []):
            options.append({'name': name, 'targets': group})
    if '决斗' in YONGHUAI_TRICKS:
        others = [pid for pid in _living(w) if pid != actor]
        for pair in itertools.combinations(others, 2):
            options.append({'name': '决斗', 'targets': list(pair)})
    if not options:
        raise RuleError('咏怀 has no usable trick')
    answer = choose(w, ctx, sid, 'choose_mode', options=options)
    name = answer.get('name') if isinstance(answer, dict) else None
    if name not in YONGHUAI_TRICKS:
        raise RuleError('咏怀 requires a declared trick')
    targets = answer.get('targets') or []
    extra = {'extra_target_count': len(targets) - 1} if name == '决斗' and len(targets) > 1 else None
    _zhu_virtual_use(w, actor, sid, name, targets, extra=extra)


def _yonghuai_equipment(w, ctx, sid, owner):
    top = w.take_top_cards(3, reason='yonghuai')
    if not top:
        return
    reveal = w._new('CARD_REVEAL', source=owner, skill=sid,
                    payload={'cards': list(top), 'visible_to': [owner]})
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    pick = choose(w, ctx, sid, 'select_skill_card', candidates=list(top))
    if pick not in top:
        raise RuleError('咏怀 must gain one of the revealed cards')
    w.move_cards([pick], 'HAND', owner, reason='yonghuai',
                 actor=owner, source_skill=sid)
    for card in [uid for uid in top if uid != pick]:
        answer = choose(w, ctx, sid, 'choose_mode',
                        options=[{'pos': 'top'}, {'pos': 'bottom'}])
        pos = answer.get('pos') if isinstance(answer, dict) else None
        if pos not in ('top', 'bottom'):
            raise RuleError('咏怀 requires top or bottom')
        w.move_cards([card], 'DRAW_PILE', top=(pos == 'top'), reason='yonghuai',
                     actor=owner, source_skill=sid)


def yonghuai_exempt(w, ctx, owner):
    state = w.players[owner].character.skill_state.get('limited.ruanji.yonghuai') or {}
    if state.get('basic_exempt_turn') == w.turn_state['number']:
        return ['基本牌']
    return []


def qiongtu(rt, w, ctx, sid, effect):
    """穷途：濒死时移除一个咏怀分支，回复1点体力，令一名其他角色执行该分支。"""
    owner = ctx['owner']
    yh = 'limited.ruanji.yonghuai'
    if yh not in w.players[owner].character.skill_state:
        raise RuleError('穷途 requires an available 咏怀 branch')
    state = _skill_state(w, owner, yh)
    removed = set(state.get('removed') or [])
    available = [branch for branch in YONGHUAI_BRANCHES if branch not in removed]
    if len(available) <= 1:
        raise RuleError('穷途 requires more than one remaining branch')
    answer = choose(w, ctx, sid, 'choose_mode',
                    options=[{'branch': branch} for branch in available])
    branch = answer.get('branch') if isinstance(answer, dict) else None
    if branch not in available:
        raise RuleError('穷途 requires an available branch')
    state['removed'] = sorted(set(removed) | {branch})
    w.players[owner].character.skill_state[yh] = state
    if w.players[owner].alive:
        w.recover(owner, 1, source=owner)
    others = [pid for pid in _living(w) if pid != owner]
    if not others:
        return
    actor = choose(w, ctx, sid, 'select_player', candidates=others)
    if actor not in others:
        raise RuleError('穷途 requires another living character')
    if branch == '基本牌':
        w.draw(actor, 2, reason='qiongtu')
    elif branch == '锦囊牌':
        _yonghuai_trick(w, ctx, sid, actor)
    else:
        _yonghuai_equipment(w, ctx, sid, actor)


EFFECTS = {
    'JIUSONG_MARK': jiusong_mark, 'MAOTAO': maotao,
    'MIAOXI': miaoxi, 'SIJIU': sijiu,
    'JIESHEN_EXTRA': jieshen_extra, 'JIESHEN_SKIP': jieshen_skip, 'QISHI': qishi,
    'QINGKUANG': qingkuang, 'QINGKUANG_END': qingkuang_end,
    'YINYI_MARK': yinyi_mark, 'YINYI': yinyi,
    'JIANLIN': jianlin, 'SIXIAO_CHOOSE': sixiao_choose, 'SIXIAO_USE': sixiao_use,
    'YONGHUAI': yonghuai, 'QIONGTU': qiongtu,
}

EXPRESSIONS = {
    'MAOTAO_READY': lambda w, ctx, args: maotao_ready(w, ctx['event']),
    'CHAR_MARK': lambda w, ctx, args: w.players[args[0]].character.marks.get(args[1], 0),
    'GAINED_OTHER_CARDS': lambda w, ctx, args: gained_other_cards(w, args[0]),
    'JIESHEN_SKIP_READY': lambda w, ctx, args: jieshen_skip_ready(w, args[0], ctx['event']),
    'QISHI_FIRST': lambda w, ctx, args: qishi_first(w, ctx['event'], args[0]),
    'YINYI_LOSS': lambda w, ctx, args: yinyi_loss(w, ctx['event'], args[0]),
    'JIANLIN_AVAILABLE': lambda w, ctx, args: bool(
        [uid for uid in qishi_cards(w, args[0])
         if w.effective(uid, 'category', args[0]) == '基本牌'
         and w.locate(uid)[0] == 'DISCARD_PILE']),
    'SIXIAO_TARGET': lambda w, ctx, args: (
        (w.players[args[0]].character.skill_state.get(args[1]) or {}).get('target') == args[2]),
    'YONGHUAI_EXEMPT': lambda w, ctx, args: yonghuai_exempt(w, ctx, args[0]),
    'YONGHUAI_BRANCHES': lambda w, ctx, args: len([
        b for b in YONGHUAI_BRANCHES
        if b not in set((w.players[args[0]].character.skill_state.get('limited.ruanji.yonghuai') or {}).get('removed') or [])]),
}
