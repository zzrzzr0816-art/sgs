"""W13 精确战术查询。

每个查询只负责“挑出属于该战术子局的动作”，价值与路线全部交给
`TacticalSolver` 精确求解：

- `kill_lines`：终局检测。只枚举当前能造成伤害/失去体力的动作，
  只有当某个动作在所有粒子上都能立即终局且根队伍获胜时才标 `lethal`。
- `response_chain`：响应链精确枚举（含队友协同与敌方最坏响应）。
- `analyze_pindian`：拼点候选牌期望价值，按粒子汇总胜/负/平分布。
- `analyze_rescue`：救援。价值差直接来自精确求解（已经包含手牌减少的
  资源损失），`opportunity` 只作为透明信息展示，不重复扣减。
- `analyze_skill_branches`：技能分支的局部精确价值与不可逆代价。
"""
from __future__ import annotations

import json

from ..evaluation.base_utility import evaluate_world
from ..htn.scoring import ATTACK_CARDS, keep_score
from .core import SolveStatus, TacticalResult, TacticalSolver

WINDOW_KINDS = frozenset({'RESPOND', 'PASS', 'RESCUE', 'CHOOSE', 'CONTINUE',
                          'SELECT_CARD', 'REVEAL_CARD', 'PAY_COST'})
PINDIAN_PREFIX = 'answer:'
DAMAGE_OPS = frozenset({'DAMAGE', 'LOSE_HP'})


def _no_line(reason: str, objective: str) -> TacticalResult:
    return TacticalResult(
        status=SolveStatus.NO_LINE,
        objective=objective,
        value=0.0,
        proof=reason,
        diagnostics={'reason': reason},
    )


def _skill_record(ctx, skill_id):
    if not skill_id:
        return None
    for record in ctx.skills_of(ctx.actor):
        if record.get('skillId') == skill_id:
            return record
    return None


def _damaging_skill(record) -> bool:
    """技能是否会直接造成伤害/失去体力（而不是回复或其它 HP 类效果）。"""
    for effect in (record or {}).get('irreversibleEffects') or []:
        if effect.get('category') == 'HP' and effect.get('op') in DAMAGE_OPS:
            return True
    return False


def kill_candidates(ctx) -> list:
    """可能立即造成伤害的合法动作：攻击牌、决斗/火攻类、伤害技能。

    `USE_SKILL_CARD` / 装备牌 / 桃等即使被技能当材料，也不属于武器伤害，
    不进入斩杀候选。
    """
    result = []
    seen = set()
    for semantic in ctx.legal_semantics():
        if semantic.semanticId in seen:
            continue
        take = False
        if semantic.kind in ('USE_CARD', 'FOLLOWUP_SLASH'):
            take = any(ctx.name_of(uid) in ATTACK_CARDS for uid in semantic.cardIds)
        elif semantic.kind == 'ACTIVATE_SKILL':
            take = _damaging_skill(_skill_record(ctx, semantic.skillId))
        if take:
            seen.add(semantic.semanticId)
            result.append(semantic)
    # 群体攻击在前（一次覆盖全部敌人），单目标在后，技能最后。
    def order(semantic):
        names = [ctx.name_of(uid) for uid in semantic.cardIds]
        if semantic.kind == 'ACTIVATE_SKILL':
            return 2
        if any(name in ('南蛮入侵', '万箭齐发') for name in names):
            return 0
        return 1
    return sorted(result, key=order)


def kill_lines(solver: TacticalSolver, ctx) -> TacticalResult:
    """只枚举能造成伤害的动作，求“现在能否直接结束对局”。"""
    candidates = kill_candidates(ctx)
    if not candidates:
        return _no_line('NO_ATTACK_ACTION', 'WIN_NOW')
    result = solver.solve(ctx, candidates,
                          depth=int(solver.settings['killDepth']),
                          objective='WIN_NOW', early_win=True)
    epsilon = float(solver.settings['tieEpsilon'])
    forced = [entry['semanticId'] for entry in result.perAction
              if entry['terminal'] and entry['value'] >= 1.0 - epsilon]
    result.diagnostics['forcedWins'] = forced
    result.diagnostics['lethal'] = bool(forced)
    result.diagnostics['killCandidates'] = len(candidates)
    return result


def response_chain(solver: TacticalSolver, ctx) -> TacticalResult:
    """对当前响应窗口做精确枚举；返回每个合法响应及其期望价值。"""
    candidates = [semantic for semantic in ctx.legal_semantics()
                  if semantic.kind in WINDOW_KINDS]
    if not candidates:
        return _no_line('NO_RESPONSE_WINDOW', 'RESPOND')
    result = solver.solve(ctx, candidates,
                          depth=int(solver.settings['responseDepth']),
                          objective='RESPOND')
    pass_entry = next((entry for entry in result.perAction
                       if entry['kind'] == 'PASS'), None)
    result.diagnostics['passValue'] = pass_entry['value'] if pass_entry else None
    result.diagnostics['optionValues'] = [
        {'semanticId': entry['semanticId'], 'kind': entry['kind'],
         'value': entry['value']} for entry in result.perAction]
    return result


def _pindian_answers(ctx) -> list:
    own = {card['uid'] for card in ctx.own_hand()}
    result = []
    for semantic in ctx.legal_semantics():
        if semantic.kind != 'CHOOSE':
            continue
        option = semantic.optionId or ''
        if not option.startswith(PINDIAN_PREFIX):
            continue
        try:
            answer = json.loads(option[len(PINDIAN_PREFIX):])
        except json.JSONDecodeError:
            continue
        # 拼点提交的是自己的一张手牌；其它 CHOOSE（标签、序号、隐藏手牌）不在此列。
        if isinstance(answer, str) and answer in own:
            result.append(semantic)
    return result


def analyze_pindian(solver: TacticalSolver, ctx) -> TacticalResult:
    """拼点：对每张可提交手牌计算精确价值，并汇总胜/负/平分布。

    对手的提交用最坏响应（最小化根价值），因此分布是保守下界。
    """
    candidates = _pindian_answers(ctx)
    if not candidates:
        return _no_line('NO_PINDIAN_WINDOW', 'PINDIAN')
    result = solver.solve(ctx, candidates,
                          depth=int(solver.settings['responseDepth']),
                          objective='PINDIAN')
    if result.rootAction is None:
        return result
    chosen = next((entry for entry in result.perAction
                   if entry['semanticId'] == result.rootAction['semanticId']), None)
    counts = {'WIN': 0, 'LOSE': 0, 'TIE': 0, 'UNKNOWN': 0}
    if chosen is not None:
        for particle in chosen['particles']:
            pindian = particle.get('pindian') or {}
            outcome = pindian.get('result')
            if outcome not in ('WIN', 'LOSE', 'TIE'):
                counts['UNKNOWN'] += 1
            else:
                counts[outcome] += 1
    result.diagnostics['outcomes'] = counts
    result.diagnostics['candidates'] = [
        {'semanticId': entry['semanticId'], 'value': entry['value'],
         'pindian': entry['particles'][0].get('pindian')
         if entry['particles'] else None}
        for entry in result.perAction]
    return result


def analyze_rescue(solver: TacticalSolver, ctx) -> TacticalResult:
    """救援：比较救人/不救的精确价值。

    `improvement = saveValue - passValue` 已包含“少一张牌”的全部资源损失
    （叶值由 `BaseUtility` 计算），因此判定只看 `improvement > tieEpsilon`。
    `opportunity` 用 `keep_score` 估值给出，只用于向 HTN 解释这张牌原本值多少。
    """
    candidates = [semantic for semantic in ctx.legal_semantics()
                  if semantic.kind in ('RESCUE', 'RESPOND', 'PASS')]
    rescue = [semantic for semantic in candidates if semantic.kind == 'RESCUE']
    if not rescue:
        return _no_line('NO_RESCUE_OPTION', 'RESCUE')
    result = solver.solve(ctx, candidates,
                          depth=int(solver.settings['rescueDepth']),
                          objective='RESCUE')
    pass_entry = next((entry for entry in result.perAction
                       if entry['kind'] == 'PASS'), None)
    save_entries = [entry for entry in result.perAction if entry['kind'] == 'RESCUE']
    if not save_entries:
        result.diagnostics['canSave'] = False
        result.diagnostics['reason'] = 'RESCUE_NOT_EVALUABLE'
        return result
    best_save = max(save_entries, key=lambda entry: entry['value'])
    pass_value = pass_entry['value'] if pass_entry else -1.0
    improvement = best_save['value'] - pass_value
    cards = {card['uid']: card for card in ctx.own_hand()}
    opportunity = sum(max(0.0, keep_score(ctx, cards[uid]))
                      for uid in rescue[0].cardIds if uid in cards)
    epsilon = float(solver.settings['tieEpsilon'])
    result.diagnostics.update({
        'target': rescue[0].targetIds[0] if rescue[0].targetIds else None,
        'passValue': pass_value,
        'saveValue': best_save['value'],
        'improvement': improvement,
        'opportunity': opportunity,
        'canSave': improvement > epsilon,
    })
    return result


def analyze_skill_branches(solver: TacticalSolver, ctx) -> dict:
    """枚举技能分支的局部价值；不可逆效果按配置计入代价。"""
    candidates = [semantic for semantic in ctx.legal_semantics()
                  if semantic.kind == 'ACTIVATE_SKILL']
    if not candidates:
        return {'branches': [], 'best': None, 'reason': 'NO_SKILL_BRANCH'}
    views = ctx.particle_views()
    total = sum(weight for _, weight in views) or 1.0
    baseline = sum(weight * evaluate_world(world, ctx.team_ref, solver.config)
                   for world, weight in views) / total
    branches = []
    for semantic in candidates:
        result = solver.solve(ctx, [semantic],
                              depth=int(solver.settings['branchDepth']),
                              objective='SKILL')
        record = _skill_record(ctx, semantic.skillId)
        irreversible = len((record or {}).get('irreversibleEffects') or [])
        cost = irreversible * float(solver.settings['irreversibleCost'])
        delta = result.value - baseline
        branches.append({
            'semanticId': semantic.semanticId,
            'skillId': semantic.skillId,
            'value': result.value,
            'delta': delta,
            'irreversible': irreversible,
            'cost': cost,
            'net': delta - cost,
            'status': result.status.value,
            'terminal': result.terminal,
        })
    best = max(branches, key=lambda entry: entry['net'])
    return {'baseline': baseline, 'branches': branches, 'best': best}
