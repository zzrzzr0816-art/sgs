"""多分支主动技能的通用原语：分支声明、合法组合、受控执行与“本局已用”记录。

程序只声明 `mode_choice`（有哪些分支、每个分支允许几个目标）和
`mode_effects`（分支对应的受控效果序列）。模块不包含任何武将身份判断，
也不直接改体力、手牌或装备区以外的状态。
"""
import itertools

from .core import RuleError

EQUIPMENT_SLOTS = {'武器': 'weapon', '防具': 'armor',
                   '坐骑（-1）': 'offensive_mount', '坐骑（+1）': 'defensive_mount'}


def _state(w, owner, sid):
    return w.players[owner].character.skill_state.setdefault(sid, {})


def _choice(w, owner, sid):
    data = w.standard_runtime.installed.get((owner, sid)) or {}
    return (data.get('program') or {}).get('mode_choice')


def _used(w, owner, sid, choice):
    return set(_state(w, owner, sid).get(choice.get('state_key', 'used_modes'), []))


def _living(w):
    return [pid for pid in w.seat_order if w.players[pid].alive]


def _equipment_uids(w):
    for pid in w.seat_order:
        for uid in w.players[pid].equipment_slots.values():
            if uid:
                yield uid


def equipment_slot(w, uid):
    return EQUIPMENT_SLOTS.get(w.cards[uid].category)


def options(w, owner, sid, program):
    """Every legal branch/selection pair, or None when the skill has no modes."""
    choice = (program or {}).get('mode_choice')
    if not choice:
        return None
    used = _used(w, owner, sid, choice)
    result = []
    for spec in choice['modes']:
        if spec['mode'] in used:
            continue
        if spec.get('equipment_move'):
            for uid in _equipment_uids(w):
                zone, current, _ = w.locate(uid)
                if zone != 'EQUIPMENT' or equipment_slot(w, uid) is None:
                    continue
                for dest in _living(w):
                    if dest == current:
                        continue
                    result.append({'cards': [], 'target': [],
                                   'reward': {'mode': spec['mode'], 'equipment': uid,
                                              'destination': dest}})
            continue
        low, high = spec['targets']['min'], spec['targets']['max']
        for count in range(low, high + 1):
            for targets in itertools.permutations(_living(w), count):
                result.append({'cards': [], 'target': list(targets),
                               'reward': {'mode': spec['mode']}})
    return result


def _args(ctx):
    """Unify the active-call shape and the trigger-answer shape."""
    args = ctx['args']
    reward = args.get('reward') if isinstance(args.get('reward'), dict) else {}
    if 'mode' not in args and 'mode' in reward:
        args['mode'] = reward['mode']
    if not isinstance(args.get('targets'), list):
        args['targets'] = args.get('target') if isinstance(args.get('target'), list) else []
    for key in ('equipment', 'destination'):
        if key not in args and key in reward:
            args[key] = reward[key]
    return args


def execute_mode(runtime, w, ctx, sid, node):
    program = runtime.installed[(ctx['owner'], sid)]['program']
    choice = program.get('mode_choice') or {}
    args = _args(ctx)
    mode = args.get('mode')
    specs = {spec['mode']: spec for spec in choice.get('modes', [])}
    if mode not in specs:
        raise RuleError('Declared mode is not part of this skill')
    if mode in _used(w, ctx['owner'], sid, choice):
        raise RuleError('Mode already executed in this match')
    spec = specs[mode]
    targets = args['targets']
    if len(set(targets)) != len(targets):
        raise RuleError('Mode targets must be distinct')
    for pid in targets:
        if pid not in w.players or not w.players[pid].alive:
            raise RuleError('Mode target must be living')
    if not spec['targets']['min'] <= len(targets) <= spec['targets']['max']:
        raise RuleError('Mode target count is out of range')
    if spec.get('equipment_move'):
        uid = args.get('equipment')
        dest = args.get('destination')
        if uid not in w.cards or w.locate(uid)[0] != 'EQUIPMENT':
            raise RuleError('Mode requires an equipment card on the field')
        if dest not in w.players or not w.players[dest].alive:
            raise RuleError('Mode requires a living destination')
        if dest == w.locate(uid)[1]:
            raise RuleError('Equipment must move to another character')
    runtime.effects(w, program['mode_effects'][mode], ctx, sid)
    key = choice.get('state_key', 'used_modes')
    used = _state(w, ctx['owner'], sid).setdefault(key, [])
    if mode not in used:
        used.append(mode)
    if ctx.get('event') is not None:
        ctx['event'].payload['executed_mode'] = mode


def chain_targets(runtime, w, ctx, sid, node):
    targets = runtime.eval(node['targets'], ctx) or []
    for pid in targets:
        if pid not in w.players or not w.players[pid].alive:
            raise RuleError('Chain target must be living')
        if not w.players[pid].chained:
            w.set_chained(pid, True)


def move_equipment(runtime, w, ctx, sid, node):
    uid = runtime.eval(node['equipment'], ctx)
    dest = runtime.eval(node['destination'], ctx)
    if uid not in w.cards:
        raise RuleError('Equipment move requires an existing card')
    zone, current, _ = w.locate(uid)
    if zone != 'EQUIPMENT' or current is None:
        raise RuleError('Equipment card must be on the field')
    if dest not in w.players or not w.players[dest].alive:
        raise RuleError('Equipment destination must be living')
    slot = equipment_slot(w, uid)
    if slot is None:
        raise RuleError('Unknown equipment slot')
    e = w._new('EQUIP', target=dest, card=uid,
               payload={'slot': slot, 'moved_from': current, 'placed_by_skill': sid,
                        'source': ctx['owner']}, skill=sid)
    w._stage(e, 'BEFORE_EQUIP')
    if not e.cancelled:
        w.players[current].equipment_slots.pop(slot, None)
        old = w.players[dest].equipment_slots.get(slot)
        if old and old != uid:
            w.players[dest].equipment_slots.pop(slot, None)
            w.move_cards([old], 'DISCARD_PILE', reason='equipment_replace')
        w.move_cards([uid], 'EQUIPMENT', dest, reason='skill_move_equipment',
                     actor=ctx['owner'], source_skill=sid)
        w.players[dest].equipment_slots[slot] = uid
        w._stage(e, 'AFTER_EQUIP')
    w._end(e)


def fenyin_color_draw(runtime, w, ctx, sid, node):
    """奋音：本回合使用的牌与上一张颜色不同时摸一张。"""
    owner = ctx['owner']
    event = ctx['event']
    if w.turn_state.get('actor') != owner:
        return
    used = list(event.payload.get('subcards') or event.payload.get('cards') or [])
    uid = next((c for c in used if isinstance(c, str) and c in w.cards), None)
    if uid is None:
        return
    color = w.effective(uid, 'color', owner)
    key = (owner, '#fenyin', 'last_color')
    previous = w.turn_marks.get(key)
    w.turn_marks[key] = color
    if previous and color and previous != color:
        w.draw(owner, 1, reason='fenyin')


def jintao_count(runtime, w, ctx, sid, node):
    """进讨：出牌阶段统计本回合第几张杀。"""
    owner = ctx['owner']
    if w.phase_state.get('phase') != 'PLAY':
        return
    count = w.turn_marks.get((owner, '#jintao', 'n'), 0) + 1
    w.turn_marks[(owner, '#jintao', 'n')] = count
    ctx['event'].payload['jintao_index'] = count


def jintao_strike(runtime, w, ctx, sid, node):
    """进讨：第一张杀不可响应，第二张杀伤害+1。"""
    from .jie_liegong_mechanisms import _use_event
    owner, event = ctx['owner'], ctx['event']
    if event.source != owner or event.target == owner:
        return
    use = _use_event(w, event)
    if use is None:
        return
    index = use.payload.get('jintao_index')
    if index == 1:
        event.payload['no_dodge'] = True
    elif index == 2:
        use.payload['liegong_bonus'] = use.payload.get('liegong_bonus', 0) + 1


EFFECTS = {'EXECUTE_DECLARED_MODE': execute_mode,
           'CHAIN_TARGETS': chain_targets,
           'MOVE_EQUIPMENT': move_equipment,
           'FENYIN_COLOR_DRAW': fenyin_color_draw,
           'JINTAO_COUNT': jintao_count,
           'JINTAO_STRIKE': jintao_strike}


def _target_at(w, ctx, args):
    targets = ctx['args'].get('targets') or ctx['args'].get('target') or []
    index = args[0] if args else 0
    if not isinstance(index, int) or not 0 <= index < len(targets):
        return None
    return targets[index]


def _mode_unused(w, ctx, args):
    choice = _choice(w, ctx['owner'], ctx['skill_id']) or {}
    mode = args[0] if args else None
    return mode is not None and mode not in _used(w, ctx['owner'], ctx['skill_id'], choice)


def _mode_unused_exists(w, ctx, args):
    data = w.standard_runtime.installed.get((ctx['owner'], ctx['skill_id'])) or {}
    return bool(options(w, ctx['owner'], ctx['skill_id'], data.get('program')))


def _phase_status(w, ctx, args):
    return w.phase_status(args[0]) if args else None


def _phase_present(w, ctx, args):
    return bool(args) and w.phase_present(args[0])


EXPRESSIONS = {'TARGET_AT': _target_at, 'MODE_UNUSED': _mode_unused,
               'MODE_UNUSED_EXISTS': _mode_unused_exists,
               'PHASE_STATUS': _phase_status, 'PHASE_PRESENT': _phase_present}


def active_options(w, owner, sid, program):
    return options(w, owner, sid, program)


def choice_values(error, ref):
    """Branch answers for an optional mode-choice trigger."""
    request = error.request
    if request.get('type') != 'activate_or_pass':
        return None
    world = error.decision_world
    sid = error.skill
    owner = request.get('skill_owner', error.owner)
    data = world.standard_runtime.installed.get((owner, sid))
    if not data:
        return None
    program = data['program']
    if not program.get('mode_choice'):
        return None
    hooks = ([program] if program.get('stage') else []) + list(program.get('listeners', []))
    if not any(hook.get('stage') == error.event.stage for hook in hooks):
        return None
    answers = [False]
    for option in options(world, owner, sid, program) or []:
        reward = option['reward']
        answer = {'activate': True, 'mode': reward['mode'], 'targets': list(option['target'])}
        if 'equipment' in reward:
            answer['equipment'] = reward['equipment']
            answer['destination'] = reward['destination']
        answers.append(answer)
    return answers
