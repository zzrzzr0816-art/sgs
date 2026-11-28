"""W17 兜底策略：严格按规范 15.4 的优先级返回**已验证合法**的动作。

优先级（从上到下取第一个可验证的动作）：

1. `IMMEDIATE_WIN`：确认立即获胜动作（W13 `kill_lines` 的强制胜利线）；
2. `FORCED_RESCUE`：强制救援动作（本次合法动作全是救援）；
3. `AVOID_IMMEDIATE_LOSS`：避免立即失败（自己濒死时的自救动作）；
4. `SEARCH_BEST`：搜索已验证的最高价值动作（由调用方作为 baseline 传入）；
5. `POLICY_BASELINE`：原系统基线策略 `choose_action`；
6. `SAFE_FIRST_LEGAL`：当前阶段合法的安全动作（优先结束出牌，否则第一个）。

任何一步得到的动作都必须能在规则引擎给出的合法动作集合中命中；
不满足就继续往下一级，最终一级永远使用规则引擎给出的原始合法动作。
"""
from __future__ import annotations

from 决策引擎.play_policy import choose_action

IMMEDIATE_WIN = 'IMMEDIATE_WIN'
FORCED_RESCUE = 'FORCED_RESCUE'
AVOID_IMMEDIATE_LOSS = 'AVOID_IMMEDIATE_LOSS'
SEARCH_BEST = 'SEARCH_BEST'
POLICY_BASELINE = 'POLICY_BASELINE'
SAFE_FIRST_LEGAL = 'SAFE_FIRST_LEGAL'
NO_ACTION = 'NONE'

# 兜底里的斩杀检测必须有界，不能让兜底本身成为新的超时来源。
KILL_CHECK_MAX_MS = 50.0
SELF_RESCUE_KINDS = frozenset({'RESCUE'})
SELF_RESCUE_CARDS = frozenset({'桃'})


def _same(left, right) -> bool:
    if left is None or right is None:
        return False
    if left.get('action_id') and right.get('action_id'):
        return (left['action_id'] == right['action_id']
                and left.get('type') == right.get('type'))
    return left == right


def _legal(actions: list, candidate) -> bool:
    return candidate is not None and any(_same(candidate, action)
                                         for action in actions)


def _immediate_win(ctx, adapter):
    """确认立即获胜：W13 斩杀查询里根动作直接终局且根队伍获胜。"""
    from ..tactical import TacticalSolver, kill_lines

    config = ctx.config
    if not config:
        return None
    bounded = dict(config)
    tactical = dict(config['tactical'])
    tactical['maxMs'] = min(float(tactical['maxMs']), KILL_CHECK_MAX_MS)
    bounded['tactical'] = tactical
    try:
        result = kill_lines(TacticalSolver(adapter, bounded), ctx)
    except Exception:
        return None
    forced = result.diagnostics.get('forcedWins') or []
    if not forced:
        return None
    semantic = ctx.semantic(forced[0])
    if semantic is None:
        return None
    return ctx.resolve(semantic)


def _forced_rescue(ctx):
    semantics = ctx.legal_semantics()
    if not semantics:
        return None
    kinds = {semantic.kind for semantic in semantics}
    if kinds != SELF_RESCUE_KINDS:
        return None
    for semantic in semantics:
        action = ctx.resolve(semantic)
        if action is not None:
            return action
    return None


def _avoid_immediate_loss(ctx, actions):
    """自己濒死时，取一个能救自己的合法动作（桃/救援）。"""
    world = ctx.world
    me = getattr(world, 'players', {}).get(ctx.actor)
    if me is None or getattr(me, 'hp', 1) > 0:
        return None
    for semantic in ctx.legal_semantics():
        if semantic.kind not in SELF_RESCUE_KINDS | {'USE_CARD'}:
            continue
        if semantic.kind == 'USE_CARD':
            names = [ctx.name_of(uid) for uid in semantic.cardIds]
            if not any(name in SELF_RESCUE_CARDS for name in names):
                continue
        action = ctx.resolve(semantic)
        if action is not None and _legal(actions, action):
            return action
    return None


def choose_fallback(world, actor: str, adapter, ctx=None,
                    baseline: dict | None = None) -> tuple[dict | None, dict]:
    """按优先级返回兜底动作；返回值第二项是日志用的来源与错误信息。"""
    actions = adapter.raw_actions(world, actor)
    if not actions:
        return None, {'source': NO_ACTION, 'error': 'no legal actions',
                      'policy': None, 'priority': 0}
    if ctx is not None:
        candidates = (
            (IMMEDIATE_WIN, lambda: _immediate_win(ctx, adapter)),
            (FORCED_RESCUE, lambda: _forced_rescue(ctx)),
            (AVOID_IMMEDIATE_LOSS, lambda: _avoid_immediate_loss(ctx, actions)),
            (SEARCH_BEST, lambda: baseline),
        )
        for source, build in candidates:
            try:
                candidate = build()
            except Exception:
                candidate = None
            if _legal(actions, candidate):
                return candidate, {'source': source, 'error': None,
                                   'policy': None,
                                   'priority': [IMMEDIATE_WIN, FORCED_RESCUE,
                                                AVOID_IMMEDIATE_LOSS,
                                                SEARCH_BEST].index(source) + 1}

    error = None
    try:
        chosen, packet = choose_action(adapter.raw_observation(world, actor), actions)
    except Exception as exc:  # 回退必须可用；错误写入日志而不是吞掉
        chosen = None
        packet = {}
        error = f'{type(exc).__name__}: {exc}'
    if _legal(actions, chosen):
        return chosen, {'source': POLICY_BASELINE, 'error': error,
                        'policy': packet.get('policy'), 'priority': 5}

    safe = next((action for action in actions
                 if action['type'] == 'END_PLAY_PHASE'), actions[0])
    return safe, {'source': SAFE_FIRST_LEGAL, 'error': error,
                  'policy': None, 'priority': 6}
