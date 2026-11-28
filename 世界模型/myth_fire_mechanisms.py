"""Executable mechanisms for the 神话再临·火 package.

Rule parameters (which card names, how many cards, which branch) live in the
reviewed program body; this module only answers shared world questions and
performs the shared operations those programs ask for.
"""
from .core import RuleError
from .advanced_mechanisms import choose

SLASH = ['杀', '火杀', '雷杀']
PERSONAL_ZONES = ['HAND', 'EQUIPMENT', 'JUDGE']


def _state(w, owner, sid):
    return w.players[owner].character.skill_state.setdefault(sid, {})


# ---------------------------------------------------------------- 天义

def contest_result(ctx):
    """The contest record produced earlier in this activation."""
    return ctx['args'].get('contest') or {}


def tianyi_won(w, ctx, args):
    """True while the play phase in which 天义 was won is still running.

    The bonus lasts "until this phase ends", so the recorded phase instance is
    compared instead of clearing a flag at a timing point.
    """
    if w.phase_state.get('phase') != 'PLAY':
        return False
    state = _state(w, ctx['owner'], ctx['skill_id'])
    return state.get('won_phase') == w.phase_state['number']


def tianyi_result(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    result = contest_result(ctx)
    if result.get('winner') == owner:
        _state(w, owner, sid)['won_phase'] = w.phase_state['number']
        return
    # "If you did not win" covers a lost contest and a tied highest rank. It
    # restricts active use only: responding with a slash is still allowed.
    w.add_modifier(property='card_name_prohibited', operation='SET',
                   value={'names': list(SLASH), 'operations': ['USE'], 'active_only': True},
                   player=owner, expires='TURN_END', source_skill=sid)


# ---------------------------------------------------------------- 驱虎

def quhu_result(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    opponents = [p for p in ctx['args'].get('target') or [] if p in w.players]
    if not opponents:
        return
    opponent = opponents[0]
    if not w.players[opponent].alive:
        return
    if contest_result(ctx).get('winner') == owner:
        candidates = [p for p, entity in w.players.items()
                      if entity.alive and w.distance(opponent, p) <= w.attack_range(opponent)]
        if not candidates:
            return
        target = choose(w, ctx, sid, 'quhu_damage_target', candidates=candidates,
                        public_context={'source': opponent})
        if target not in candidates:
            raise RuleError('驱虎伤害目标必须在拼点角色的攻击范围内')
        w.damage(opponent, target, amount=1, skill=sid)
        return
    w.damage(opponent, owner, amount=1, skill=sid)


# ---------------------------------------------------------------- 节命

def jieming_draw_to(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    target = ctx['args'].get('target')
    if target not in w.players or not w.players[target].alive:
        raise RuleError('节命需要一名存活角色')
    limit = min(effect['maximum'], w.players[target].max_hp)
    missing = limit - len(w.cards_in(target, '手牌'))
    if missing > 0:
        w.draw(target, missing, reason='skill_draw')


# ---------------------------------------------------------------- 连环

def chained_draw_bonus(w, ctx, args):
    """Extra phase-draw cards for 连环, capped by the program parameter."""
    return min(args[0], sum(1 for entity in w.players.values() if entity.alive and entity.chained))


# ---------------------------------------------------------------- 涅槃

def nirvana_fired(w, ctx, args):
    return bool(_state(w, ctx['owner'], ctx['skill_id']).get('fired'))


def nirvana_resolve(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = w.cards_in_zones(owner, PERSONAL_ZONES)
    if cards:
        w.move_cards(cards, 'DISCARD_PILE', reason='discard', actor=owner, source_skill=sid)
    w.draw(owner, effect['draw'], reason='skill_draw')
    missing = effect['recover_to'] - w.players[owner].hp
    if missing > 0:
        w.recover(owner, missing, source=owner)
    _state(w, owner, sid)['fired'] = True


# ---------------------------------------------------------------- 双雄

def shuangxiong_pick(w, ctx, args):
    """Colour recorded by 双雄 in this turn, or ``None`` when not armed."""
    state = _state(w, ctx['owner'], ctx['skill_id'])
    if state.get('color_turn') != w.turn_state['number']:
        return None
    return state.get('color')


def shuangxiong_replace(rt, w, ctx, sid, effect):
    owner = ctx['owner']
    cards = w.take_top_cards(effect['reveal'], reason='skill_reveal')
    if not cards:
        return
    reveal = w._new('CARD_REVEAL', source=owner,
                    payload={'cards': cards, 'visible_to': list(w.players)}, skill=sid)
    w._stage(reveal, 'CARD_REVEALED')
    w._end(reveal)
    picked = choose(w, ctx, sid, 'shuangxiong_pick', candidates=list(cards),
                    public_context={'cards': list(cards)})
    if picked not in cards:
        raise RuleError('双雄必须获得其中一张展示牌')
    w.move_cards([picked], 'HAND', owner, reason='skill_gain', actor=owner, source_skill=sid)
    rest = [uid for uid in cards if uid != picked and w.locate(uid)[0] == 'PROCESSING']
    if rest:
        # The revealed card that was not gained goes back on top of the deck.
        w.move_cards(rest, 'DRAW_PILE', top=True, reason='skill_return', actor=owner, source_skill=sid)
    state = _state(w, owner, sid)
    state['color'] = w.effective(picked, 'color', owner)
    state['color_turn'] = w.turn_state['number']
    # 改为: the normal phase draw is replaced, not added to.
    ctx['event'].cancelled = True
    w._stage(ctx['event'], 'PHASE_SKIPPED')


def prepare_conversion(rt, w, owner, sid, program, cards, name):
    """Arming gate for a conversion whose material colour is decided in play."""
    rule = program.get('dynamic_conversion')
    if not rule or rule.get('kind') != 'DIFFERENT_COLOR_FROM_RECORDED':
        return False
    recorded = shuangxiong_pick(w, {'owner': owner, 'skill_id': sid}, None)
    if recorded is None:
        raise RuleError('双雄尚未在本回合摸牌阶段展示并获得牌')
    if w.effective(cards[0], 'color', owner) == recorded:
        raise RuleError('双雄材料必须与展示获得的牌颜色不同')
    return True


EXPRESSIONS = {
    'TIANYI_WON': tianyi_won,
    'QUHU_OPPONENT': lambda w, ctx, args: (ctx['args'].get('target') or [None])[0],
    'CHAINED_DRAW_BONUS': chained_draw_bonus,
    'NIRVANA_FIRED': nirvana_fired,
    'SHUANGXIONG_COLOR': lambda w, ctx, args: shuangxiong_pick(w, ctx, args),
}

EFFECTS = {
    'TIANYI_RESULT': tianyi_result,
    'QUHU_RESULT': quhu_result,
    'JIEMING_DRAW_TO': jieming_draw_to,
    'NIRVANA_RESOLVE': nirvana_resolve,
    'SHUANGXIONG_REPLACE': shuangxiong_replace,
}


def choice_values(error, ref):
    request = error.request
    kind = request['type']
    if kind == 'shuangxiong_pick':
        return [ref(uid) for uid in request['candidates']]
    if kind == 'quhu_damage_target':
        return list(request['candidates'])
    return None
