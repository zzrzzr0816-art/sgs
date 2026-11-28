"""Small authored positions, executable in GameWorld; no provider dependencies."""
import json
from pathlib import Path
from world_model import GameWorld


ROOT = Path(__file__).resolve().parents[1]


def template(name):
    if '/' in name:
        return name
    index = json.loads((ROOT / '模型/角色索引.json').read_text(encoding='utf8'))
    return next(r['template_id'] for r in index['characters'] if r['template_id'].startswith('标/') and r['name'] == name)


def base(name='张飞', enemies=('赵云', '孙权'), ally='刘备'):
    world = GameWorld([template(name), template(enemies[0]), template(enemies[1]), template(ally)], seed=17)
    world.command('start_match'); world.command('start_turn', player='P1'); world.command('start_phase', phase='PLAY')
    for pid in world.players:
        world.command('move_cards', uids=list(world.cards_in(pid, '手牌')), zone='DRAW_PILE',
                      skill_choices={p + ':' + sid: [False] * 4 for p, sid in world.standard_runtime.installed})
    return world


def give(world, name, pid='P1', suit=None):
    uid = next(uid for uid, c in world.cards.items() if c.printed_name == name and world.locate(uid)[0] == 'DRAW_PILE' and (suit is None or c.printed_suit == suit))
    world.command('move_cards', uids=[uid], zone='HAND', owner=pid)
    return uid


def hp(world, pid, value):
    world.command('lose_hp', target=pid, amount=world.players[pid].hp - value)
    if value == 0:
        world.command('resolve_dying', player=pid, rescue_exhausted=True)
        # Death can draw three cards for a teammate. These fixtures explicitly
        # reset hands after setup, rather than accidentally assuming they are empty.
        for player in world.players:
            world.command('move_cards', uids=list(world.cards_in(player, '手牌')), zone='DRAW_PILE',
                          skill_choices={p + ':' + sid: [False] * 4 for p, sid in world.standard_runtime.installed})


def select(world, actor='P1', kind=None, **params):
    return next(a for a in world.legal_actions(actor) if (kind is None or a['type'] == kind) and all(a['parameters'].get(k) == v for k, v in params.items()))


def pass_nullifications(world):
    for _ in range(40):
        candidates = [a for pid in world.players for a in world.legal_actions(pid)]
        null = next((a for a in candidates if a['type'] == 'PASS' and a['operation'] == 'respond' and
                     any(w.window_id == a['parameters']['window_id'] and w.requested_response == '无懈可击' for w in world.response_windows)), None)
        if null is None:
            return
        world.step(null)
    raise AssertionError('nullification_bound')


def cases():
    rows = []
    def record(name, w, actor='P1', extra=0):
        rows.append({'case_id': name, 'world': w, 'actor': actor, 'extra_actions': extra})

    w = base(); hp(w, 'P3', 0); hp(w, 'P2', 1); give(w, '杀'); give(w, '无中生有')
    record('finish_before_drawing', w)
    w = base(); hp(w, 'P3', 0); hp(w, 'P2', 1); give(w, '决斗'); give(w, '无中生有')
    record('duel_empty_hand_finish', w)
    w = base(); give(w, '南蛮入侵'); give(w, '杀')
    record('assault_includes_ally_cost', w)
    w = base(); hp(w, 'P3', 0); hp(w, 'P2', 1)
    armor = give(w, '仁王盾', 'P2'); w.command('equip', player='P2', uid=armor)
    give(w, '杀', suit='spade'); give(w, '顺手牵羊')
    record('steal_armor_then_black_slash', w, extra=1)
    w = base(); hp(w, 'P3', 0); hp(w, 'P2', 1)
    armor = give(w, '仁王盾', 'P2'); w.command('equip', player='P2', uid=armor)
    mount = give(w, '赤兔', 'P2'); w.command('equip', player='P2', uid=mount)
    give(w, '杀', suit='spade'); trick = give(w, '顺手牵羊')
    w.step(select(w, kind='USE_CARD', uid=trick, targets=['P2'])); pass_nullifications(w)
    record('select_armor_not_mount', w, extra=1)
    w = base(); hp(w, 'P4', 1); hp(w, 'P1', 3); give(w, '桃园结义'); give(w, '杀')
    record('team_recovery_net', w)
    w = base('黄月英'); give(w, '铁索连环')
    record('recast_triggers_trick_draw', w)
    w = base('陆逊'); give(w, '铁索连环')
    record('last_hand_recast_then_draw', w)
    w = base('孙尚香'); weapon = give(w, '诸葛连弩'); w.command('equip', player='P1', uid=weapon); give(w, '丈八蛇矛')
    record('replace_equipment_triggers_draw', w)
    w = base('刘备'); hp(w, 'P1', 2); give(w, '闪'); give(w, '闪')
    record('rende_second_card_virtual_heal', w)
    w = base(); hp(w, 'P3', 0); hp(w, 'P2', 2); give(w, '酒'); give(w, '杀')
    record('wine_then_slash_finish', w, extra=1)
    w = base(); hp(w, 'P3', 0); hp(w, 'P2', 1); hp(w, 'P1', 1); give(w, '杀'); give(w, '火杀')
    w.command('set_chained', player='P1', value=True); w.command('set_chained', player='P2', value=True)
    record('chain_does_not_sacrifice_self', w)
    w = base(); fire = give(w, '火攻'); give(w, '闪', suit='heart'); give(w, '桃', 'P4', suit='heart')
    w.step(select(w, kind='USE_CARD', uid=fire, targets=['P4'])); pass_nullifications(w)
    w.step(select(w, actor='P4', kind='REVEAL_CARD'))
    record('decline_fire_cost_on_ally', w)

    w = base('赵云'); hp(w, 'P3', 0); hp(w, 'P2', 2)
    slash = give(w, '杀'); w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2']))
    w.step(select(w, actor='P2', kind='PASS'))
    give(w, '诸葛连弩'); give(w, '杀'); give(w, '无中生有')
    record('crossbow_unlocks_finish_before_draw', w, extra=1)

    for with_rescue in (False, True):
        w = base(enemies=('夏侯惇', '孙权')); hp(w, 'P1', 1)
        slash = give(w, '杀'); give(w, '桃' if with_rescue else '杀'); give(w, '闪')
        w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2']))
        w.step(select(w, actor='P2', kind='PASS'))
        black = next(uid for uid in w.zones[('DRAW_PILE', None, None)] if w.cards[uid].printed_suit == 'spade')
        w.command('move_cards', uids=[black], zone='DRAW_PILE', top=True)
        w.step(select(w, actor='P2', kind='CHOOSE', answer={'activate': True}))
        record('counter_damage_self_rescue_saves_card' if with_rescue else 'counter_damage_without_rescue_discard_two', w)

    w = base(); hp(w, 'P3', 0); hp(w, 'P2', 1)
    weapon = give(w, '贯石斧'); w.command('equip', player='P1', uid=weapon)
    slash = give(w, '杀'); give(w, '闪'); give(w, '桃'); dodge = give(w, '闪', 'P2')
    w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2'])); w.step(select(w, actor='P2', kind='RESPOND', uid=dodge))
    record('axe_pays_materials_for_finish', w)

    w = base(enemies=('小乔', '孙权')); hp(w, 'P1', 1)
    slash = give(w, '杀'); give(w, '闪', 'P2', suit='heart')
    w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2'])); w.step(select(w, actor='P2', kind='PASS'))
    record('tianxiang_redirect_counterkill', w, actor='P2')

    w = base('郭嘉'); hp(w, 'P1', 3); slash = give(w, '杀', 'P2')
    w.command('end_phase'); w.command('end_turn'); w.command('start_turn', player='P2'); w.command('start_phase', phase='PLAY')
    w.step(select(w, actor='P2', kind='USE_CARD', uid=slash, targets=['P1'])); w.step(select(w, kind='PASS'))
    w.step(select(w, kind='CHOOSE', answer={'activate': True}))
    record('yiji_allocation_keeps_team_resources', w)

    w = base(enemies=('神话/风/张角', '孙权')); hp(w, 'P1', 2)
    give(w, '杀', 'P2', suit='spade'); dodge = give(w, '闪', 'P2'); slash = give(w, '杀')
    w.step(select(w, kind='USE_CARD', uid=slash, targets=['P2']))
    red = next(uid for uid in w.zones[('DRAW_PILE', None, None)] if w.cards[uid].printed_suit == 'heart')
    w.command('move_cards', uids=[red], zone='DRAW_PILE', top=True)
    w.step(select(w, actor='P2', kind='RESPOND', uid=dodge))
    w.step(select(w, actor='P2', kind='CHOOSE', answer={'activate': True, 'target': 'P1'}))
    record('revealed_judgment_guidao_counterkill', w, actor='P2')

    w = base(); hp(w, 'P1', 1)
    trick = give(w, '决斗', 'P2'); give(w, '无懈可击')
    w.command('end_phase'); w.command('end_turn'); w.command('start_turn', player='P2'); w.command('start_phase', phase='PLAY')
    w.step(select(w, actor='P2', kind='USE_CARD', uid=trick, targets=['P1']))
    record('nullify_enemy_duel_survives', w)

    w = base(); trick = give(w, '无中生有'); give(w, '无懈可击'); counter = give(w, '无懈可击', 'P2')
    w.step(select(w, kind='USE_CARD', uid=trick, targets=['P1']))
    w.step(select(w, actor='P2', kind='RESPOND', uid=counter))
    record('counter_nullification_restores_own_draw', w)
    return rows
