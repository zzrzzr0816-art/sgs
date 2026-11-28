"""Generic, character-agnostic expressions shared by several packages.

Every helper here answers a rule question about the shared world state. No
character identity, card name table or policy score belongs in this module;
character-specific parameters stay in that character's Skill IR.
"""
from .core import RuleError


def _seat_distance(w, a, b):
    """Distance for a trigger whose participant may already be dead.

    ``GameWorld.distance`` refuses dead participants. A damage trigger can be
    evaluated after the victim entered dying, so the seat ring is used as the
    documented fallback instead of silently reporting "out of range".
    """
    try:
        return w.distance(a, b)
    except RuleError:
        order = w.seat_order
        if a not in order or b not in order:
            return None
        gap = abs(order.index(a) - order.index(b))
        return min(gap, len(order) - gap)


def distance_le(w, ctx, args):
    """True when the seat distance between two players is at most N."""
    value = _seat_distance(w, args[0], args[1])
    if value is None or args[2] is None:
        return False
    return value <= args[2]


def phase_damage_dealt(w, ctx, args):
    """Damage a player has caused since the current turn's given phase began."""
    player, phase = args[0], args[1]
    start = None
    for index in range(len(w.events) - 1, -1, -1):
        event = w.events[index]
        if event.event_type == 'TURN_START':
            return 0
        if event.event_type == 'PHASE_START' and event.payload.get('phase') == phase:
            start = index
            break
    if start is None:
        return 0
    return sum(event.payload.get('final_amount', 0) for event in w.events[start:]
               if event.event_type == 'DAMAGE' and not event.cancelled and event.source == player)


def turn_damage_dealt(w, ctx, args):
    """Damage a player has caused since the current turn started."""
    player = args[0]
    start = 0
    for index in range(len(w.events) - 1, -1, -1):
        if w.events[index].event_type == 'TURN_START':
            start = index
            break
    return sum(event.payload.get('final_amount', 0) for event in w.events[start:]
               if event.event_type == 'DAMAGE' and not event.cancelled and event.source == player)


def draw_to(rt, w, ctx, sid, node):
    """Draw until the player's hand reaches the declared limit.

    This is the shared primitive for "将手牌摸至X张"; it never draws when the
    player is already at or above the limit and never invents a second draw
    implementation.
    """
    player = rt.eval(node['player'], ctx) if 'player' in node else ctx['owner']
    if player not in w.players or not w.players[player].alive:
        raise RuleError('摸至手牌数的目标必须是存活角色')
    limit = rt.eval(node['limit'], ctx)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        raise RuleError('摸至手牌数的上限必须是非负整数')
    missing = limit - len(w.cards_in(player, '手牌'))
    if missing > 0:
        w.draw(player, missing, reason='skill_draw')


def gain_one_from_each_other(rt, w, ctx, sid, node):
    """Gain one card from every other living player's personal areas.

    The owner chooses one card per player; hidden hands are selected by
    position through the agent layer, so no identity is exposed here.
    """
    from .standard_runtime import SkillChoiceRequired
    owner = ctx['owner']
    zones = node.get('zones') or ['HAND', 'EQUIPMENT', 'JUDGE']
    gained = 0
    for pid in w.seat_order:
        if pid == owner or not w.players[pid].alive:
            continue
        candidates = w.cards_in_zones(pid, zones)
        if not candidates:
            continue
        choices = w._skill_choices.get(owner + ':' + sid, [])
        if not choices:
            raise SkillChoiceRequired(owner, sid, ctx['event'],
                {'type': 'select_cards', 'candidates': candidates, 'min': 1, 'max': 1,
                 'skill_owner': owner, 'owner': pid}, world=w)
        answer = choices.pop(0)
        cards = answer.get('cards') if isinstance(answer, dict) else None
        if not isinstance(cards, list) or len(cards) != 1 or cards[0] not in candidates:
            raise RuleError('每名其他角色必须各选择一张其区域内的牌')
        w.move_cards(cards, 'HAND', owner, reason='skill_gain', actor=owner, source_skill=sid)
        gained += 1
    ctx['args']['gained_from_each'] = gained
    if ctx.get('event') is not None:
        ctx['event'].payload['gained_from_each'] = gained


def no_equipment_slot(w, ctx, args):
    """True when the named equipment slot of a player holds no card."""
    player, slot = args[0], args[1]
    if player not in w.players:
        return False
    return slot not in w.players[player].equipment_slots


def lost_hp(w, ctx, args):
    """HP a player is missing right now (never negative)."""
    player = args[0]
    if player not in w.players:
        return 0
    entity = w.players[player]
    return max(0, entity.max_hp - entity.hp)


def item_count(w, ctx, args):
    """Size of a card list produced by another expression."""
    value = args[0]
    return len(value) if isinstance(value, (list, tuple, dict)) else 0


def chained_count(w, ctx, args):
    """Living players currently in the chained state."""
    return sum(1 for entity in w.players.values() if entity.alive and entity.chained)


def capped_chain_draw(w, ctx, args):
    """Chained living players counted for a draw bonus, capped at N."""
    return min(args[0], chained_count(w, ctx, []))


EXPRESSIONS = {
    'DISTANCE_LE': distance_le,
    'PHASE_DAMAGE_DEALT': phase_damage_dealt,
    'TURN_DAMAGE_DEALT': turn_damage_dealt,
    'NO_EQUIPMENT_SLOT': no_equipment_slot,
    'LOST_HP': lost_hp,
    'COUNT': item_count,
    'CHAINED_COUNT': chained_count,
    'CAPPED_CHAINED_COUNT': capped_chain_draw,
}

EFFECTS = {
    'DRAW_TO': draw_to,
    'GAIN_ONE_FROM_EACH_OTHER': gain_one_from_each_other,
}
