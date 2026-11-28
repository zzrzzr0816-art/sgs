"""W12 HTN 十一个任务：T01 选将 … T11 弃牌与结束。

每个任务独立实现，包含：前置条件、分解步骤、终止条件、失败条件、预算控制、
合法动作校验。任务之间禁止共享“类似任务”的省略实现；公共计算放在
`scoring.py`，但每个任务的取舍规则各自独立。

所有计划都是单步意图（`ActionIntent`）；执行后由 W16 重新读取局面并再次规划，
因此不预提交连招。
"""
from __future__ import annotations

import json

from ..adapter.action_adapter import to_semantic
from ..evaluation.base_utility import EQUIPMENT_ROLE_VALUE, REFERENCE_CARD_VALUE
from ..evaluation.resource_marginal import action_resources
from . import scoring
from .core import (
    ActionIntent,
    HTNTask,
    TaskContext,
    TaskResult,
    TaskStatus,
)

# 延迟锦囊：不立即拆牌，而是让目标跳过一个阶段。
DELAYED_TRICKS = frozenset({'乐不思蜀', '兵粮寸断', '闪电'})
# 判定牌为这些花色时目标逃脱（规则定义，不是策略权重）。
JUDGE_ESCAPE_SUITS = {
    '乐不思蜀': ('heart',),
    '兵粮寸断': ('club',),
}
# 结构性常量（不是可调策略权重）。
EQUIPMENT_REPLACE_RATIO = 0.5
EQUIPMENT_SKILL_LINK_BONUS = 0.02
SPENT_CARD_COST = scoring.SPENT_CARD_COST
DRAW_AMOUNTS = {'无中生有': 2, '五谷丰登': 1}
DRAW_AMOUNT_DEFAULT = 1
# 无目标、对所有敌人结算的攻击牌；合法动作中 `targets` 为空。
AOE_ATTACK_CARDS = frozenset({'南蛮入侵', '万箭齐发'})
# 主动回复的体力门槛：再挨 1 点伤害就进入濒死（体力 ≤ 2）时才值得花掉桃；
# 更健康时桃作为救援牌的期权价值高于 1 点体力。
HEAL_DANGER_HP = 2
CONTROL_MIN_GAIN = 0.0
SKILL_TEMPORAL_COST = 0.05
T01_SIMULATION_TOP = 3
# 模拟器固定座次分队：P1/P4 为 0 队，P2/P3 为 1 队。
DEFAULT_TEAM_BY_SEAT = {'P1': 0, 'P2': 1, 'P3': 1, 'P4': 0}


def _intent(semantic, reason: str, value: float | None = None) -> ActionIntent:
    return ActionIntent.from_semantic(semantic, reason=reason, value=value)


def _own_card_map(ctx: TaskContext) -> dict:
    return {card['uid']: card for card in ctx.own_hand() if card.get('uid')}


def _card_names(ctx: TaskContext, semantic) -> list[str]:
    names = []
    for uid in semantic.cardIds:
        name = ctx.name_of(uid)
        if name:
            names.append(name)
    return names


def _semantics_of_cards(ctx: TaskContext, names: set[str], kinds=None) -> list:
    result = []
    for semantic in ctx.legal_semantics():
        if kinds is not None and semantic.kind not in kinds:
            continue
        if any(name in names for name in _card_names(ctx, semantic)):
            result.append(semantic)
    return result


def _evaluate_and_pick(ctx: TaskContext, semantics: list, cap: int):
    """逐动作一阶粒子估值；预算耗尽时返回当前最优。"""
    values: dict[str, list[float | None]] = {}
    best = None
    best_value = None
    truncated = False
    for semantic in semantics[:cap]:
        if not ctx.consume():
            truncated = True
            break
        sample = ctx.semantic_values(semantic)
        values[semantic.semanticId] = sample
        present = [value for value in sample if value is not None]
        if not present:
            continue
        mean = sum(present) / len(present)
        if best_value is None or mean > best_value:
            best, best_value = semantic, mean
    return best, best_value, values, truncated


class _SingleStepTask(HTNTask):
    """阶段推进类任务的公共骨架：单步、可重规划、预算截断保留最优。"""

    allowEmptyPlan = False

    def _stage(self, ctx: TaskContext, result: TaskResult, name: str,
               **detail) -> None:
        result.steps.append(name)
        if detail:
            result.diagnostics.setdefault(name, {}).update(detail)


class SelectTeamTask(HTNTask):
    taskId = 'T01'
    taskName = '选将'
    priority = 100
    budgetNodes = 20000
    budgetMs = 60000.0
    allowEmptyPlan = True

    def precondition(self, ctx: TaskContext) -> bool:
        return ctx.world is None and bool(ctx.roster)

    def _simulate(self, ctx: TaskContext, lineup: list[str], seed: int) -> float | None:
        from 决策引擎.play_policy import choose_action
        from 世界模型 import GameWorld

        try:
            world = GameWorld(list(lineup), seed=seed)
            world.command('start_match')
        except Exception:
            return None
        limit = ctx.config['htn']['simulationMaxSteps']
        for _ in range(limit):
            if world.match_state['ended']:
                break
            acted = False
            for pid in world.players:
                actions = world.legal_actions(pid)
                if not actions:
                    continue
                if len(actions) == 1:
                    action = actions[0]
                else:
                    action = choose_action(world.observe(pid), actions)[0]
                world.step(action)
                acted = True
                break
            if not acted:
                break
        if not world.match_state['ended']:
            return None
        winner = world.match_state.get('winner')
        if winner is None:
            return 0.5
        return 1.0 if int(winner) == 0 else 0.0

    def _lineup(self, team_seat: str, pick: str, teammate: str | None,
                enemy_pool: list[str], seat_order: list[str],
                team_by_seat: dict, used: set[str]) -> list[str] | None:
        my_team = team_by_seat.get(team_seat, 0)
        ally_seat = next((seat for seat in seat_order
                          if seat != team_seat and team_by_seat.get(seat) == my_team),
                         None)
        if ally_seat is None or not teammate:
            return None
        enemies = [tid for tid in enemy_pool if tid not in used]
        if len(enemies) < 2:
            return None
        lineup = [''] * 4
        lineup[seat_order.index(team_seat)] = pick
        lineup[seat_order.index(ally_seat)] = teammate
        remaining = [index for index, value in enumerate(lineup) if not value]
        lineup[remaining[0]] = enemies[0]
        lineup[remaining[1]] = enemies[1]
        return lineup

    def decompose(self, ctx: TaskContext) -> TaskResult:
        result = TaskResult(status=TaskStatus.SUCCESS)
        draft = ctx.draft or {}
        seat = draft.get('seat') or ctx.seat_order()[0]
        seat_order = ctx.seat_order()
        team_by_seat = dict(DEFAULT_TEAM_BY_SEAT)
        team_by_seat.update(draft.get('teamBySeat') or {})
        teammate_id = draft.get('teammatePick')
        enemy_pool = [tid for tid in (draft.get('enemyPool') or [])
                      if ctx.character(tid) is not None]
        candidates = [tid for tid in ctx.roster if ctx.character(tid) is not None]
        excluded = [tid for tid in ctx.roster if tid not in candidates]
        result.steps.append('filter_executable')
        result.diagnostics['excluded'] = excluded
        if not candidates:
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='NO_EXECUTABLE_CANDIDATE',
                              steps=result.steps)
        teammate = scoring.character_profile(ctx.skill_catalog, teammate_id) \
            if teammate_id else None
        if teammate_id and teammate is None:
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='TEAMMATE_NOT_EXECUTABLE',
                              steps=result.steps,
                              diagnostics={'teammatePick': teammate_id})

        profiles = {tid: scoring.character_profile(ctx.skill_catalog, tid)
                    for tid in candidates}
        seat_values = {tid: scoring.draft_score(profile, teammate, seat,
                                                seat_order, ctx.config)
                       for tid, profile in profiles.items()}
        result.steps.append('score_strength_synergy_seat')
        ranked = sorted(seat_values.items(), key=lambda item: (-item[1], item[0]))
        top = ranked[:max(1, min(T01_SIMULATION_TOP, len(ranked)))]
        result.diagnostics['analytic'] = {tid: round(value, 6)
                                          for tid, value in seat_values.items()}

        simulations = 0
        wins = 0.0
        if enemy_pool:
            budget_ms = ctx.config['draft']['budgetMs']
            for tid, _score in top:
                lineup = self._lineup(seat, tid, teammate_id, enemy_pool,
                                      seat_order, team_by_seat, set())
                if lineup is None:
                    continue
                for index in range(ctx.config['draft']['kStrength']):
                    if ctx.elapsed_ms > budget_ms:
                        break
                    outcome = self._simulate(ctx, lineup,
                                             seed=ctx.seed * 1000 + index + 1)
                    if outcome is None:
                        continue
                    simulations += 1
                    wins += outcome
                if ctx.elapsed_ms > budget_ms:
                    break
        counter = (wins / simulations) if simulations else 0.5
        result.steps.append('simulate_strength')
        result.diagnostics['simulations'] = simulations
        result.diagnostics['winRate'] = round(counter, 4)

        final = {tid: scoring.draft_score(profiles[tid], teammate, seat,
                                          seat_order, ctx.config, counter=counter)
                 for tid in candidates}
        order = sorted(final.items(), key=lambda item: (-item[1], item[0]))
        best_id, best_score = order[0]
        result.estimatedValue = best_score
        result.steps.append('select_top3')
        result.diagnostics['ranking'] = [{'templateId': tid,
                                          'score': round(value, 6)}
                                         for tid, value in order[:3]]
        result.diagnostics['lineup'] = best_id
        return result

    def validate_plan(self, ctx: TaskContext, result: TaskResult) -> bool:
        if result.status is not TaskStatus.SUCCESS:
            return False
        picked = result.diagnostics.get('lineup')
        return bool(picked) and ctx.character(picked) is not None


class OpeningMulliganTask(HTNTask):
    taskId = 'T02'
    taskName = '起手三选一'
    priority = 98
    budgetNodes = 5000
    budgetMs = 5000.0
    allowEmptyPlan = False

    _OPENING_OPERATIONS = frozenset({'choose_opening', 'mulligan', 'opening_choice'})

    def _opening_actions(self, ctx: TaskContext) -> list:
        actions = []
        for semantic in ctx.legal_semantics():
            if semantic.kind not in ('CHOOSE', 'SELECT_CARD'):
                continue
            if semantic.operation in self._OPENING_OPERATIONS:
                actions.append(semantic)
            elif 'opening' in (semantic.optionId or ''):
                actions.append(semantic)
        return actions

    def precondition(self, ctx: TaskContext) -> bool:
        return ctx.world is not None and bool(self._opening_actions(ctx))

    def decompose(self, ctx: TaskContext) -> TaskResult:
        steps = ['detect_window']
        private = (ctx.observation or {}).get('ownPrivateState') or {}
        groups = private.get('openingChoices') or private.get('openingHands')
        if not groups:
            return TaskResult(status=TaskStatus.BLOCKED,
                              blockedReason='OPENING_CANDIDATES_MISSING',
                              steps=steps)
        character = ctx.character(ctx.public_player(ctx.actor).get('template_id'))
        scored = []
        for index, group in enumerate(groups):
            normalized = []
            for card in group:
                if isinstance(card, dict):
                    normalized.append(card)
                elif isinstance(card, str):
                    normalized.append({'uid': card, 'name': ctx.name_of(card)})
            score = scoring.opening_score(normalized, character, ctx.config)
            scored.append((index, normalized, score))
        steps.append('score_openness')
        steps.append('score_need_match')
        steps.append('score_curve')
        scored.sort(key=lambda item: (-item[2]['score'], item[0]))
        best_index, best_group, best_score = scored[0]
        chosen = None
        for semantic in self._opening_actions(ctx):
            if str(best_index) in (semantic.optionId or ''):
                chosen = semantic
                break
        if chosen is None and self._opening_actions(ctx):
            chosen = self._opening_actions(ctx)[best_index % len(self._opening_actions(ctx))]
        steps.append('select')
        diagnostics = {
            'scores': [{'index': index, 'score': round(score['score'], 6),
                        'openness': round(score['openness'], 6),
                        'needMatch': round(score['needMatch'], 6),
                        'curve': round(score['curve'], 6)}
                       for index, _group, score in scored],
            'handSize': len(best_group),
        }
        if chosen is None:
            return TaskResult(status=TaskStatus.BLOCKED,
                              blockedReason='OPENING_ACTION_UNMAPPED',
                              steps=steps, diagnostics=diagnostics)
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(chosen, 'opening_selection', best_score['score'])],
                          estimatedValue=best_score['score'],
                          steps=steps, diagnostics=diagnostics)


class TurnStartTask(_SingleStepTask):
    taskId = 'T03'
    taskName = '回合开启'
    priority = 90
    budgetNodes = 2000
    budgetMs = 2000.0

    def precondition(self, ctx: TaskContext) -> bool:
        if ctx.phase in ('PREPARE', 'JUDGE'):
            return True
        if ctx.phase in (None, 'NONE'):
            semantics = ctx.legal_semantics()
            return (len(semantics) == 1
                    and semantics[0].kind in ('ADVANCE_PHASE', 'START_TURN',
                                              'START_MATCH'))
        return False

    def decompose(self, ctx: TaskContext) -> TaskResult:
        result = TaskResult(status=TaskStatus.SUCCESS)
        semantics = ctx.legal_semantics()
        result.steps.append('read_phase_window')
        if not semantics:
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='NO_LEGAL_ACTION',
                              steps=result.steps)
        if len(semantics) == 1:
            semantic = semantics[0]
            result.steps.append('forced_action')
            return TaskResult(status=TaskStatus.SUCCESS,
                              plan=[_intent(semantic, 'forced_phase_action')],
                              steps=result.steps,
                              diagnostics={'phase': ctx.phase,
                                           'action': semantic.kind})
        cap = ctx.config['htn']['maxCandidates']
        best, best_value, values, truncated = _evaluate_and_pick(ctx, semantics, cap)
        result.steps.append('evaluate_phase_options')
        if best is None:
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='BUDGET_EXHAUSTED',
                              steps=result.steps)
        result.steps.append('replan_after_transition')
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(best, 'phase_transition', best_value)],
                          estimatedValue=best_value or 0.0,
                          steps=result.steps,
                          diagnostics={'phase': ctx.phase,
                                       'truncated': truncated,
                                       'candidates': len(values)})

    def validate_plan(self, ctx: TaskContext, result: TaskResult) -> bool:
        if not super().validate_plan(ctx, result):
            return False
        if not result.plan:
            return True
        semantic = ctx.semantic(result.plan[0].semanticId)
        return semantic is not None and semantic.kind in {
            'CONTINUE', 'ADVANCE_PHASE', 'START_TURN', 'START_MATCH', 'END_TURN',
            'RESPOND', 'PASS', 'ACTIVATE_SKILL', 'USE_CARD', 'SELECT_CARD',
            'PAY_COST', 'REVEAL_CARD', 'CHOOSE',
        }


class DrawPhaseTask(_SingleStepTask):
    taskId = 'T04'
    taskName = '摸牌阶段'
    priority = 88
    budgetNodes = 1000
    budgetMs = 1500.0

    def precondition(self, ctx: TaskContext) -> bool:
        return ctx.phase == 'DRAW'

    def decompose(self, ctx: TaskContext) -> TaskResult:
        result = TaskResult(status=TaskStatus.SUCCESS)
        semantics = ctx.legal_semantics()
        result.steps.append('read_draw_window')
        if not semantics:
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='DRAW_WINDOW_EMPTY',
                              steps=result.steps)
        before = len(ctx.own_hand())
        if len(semantics) == 1:
            chosen = semantics[0]
            result.steps.append('forced_action')
        else:
            chosen, _value, _values, truncated = _evaluate_and_pick(
                ctx, semantics, ctx.config['htn']['maxCandidates'])
            result.steps.append('evaluate_draw_options')
            result.diagnostics['truncated'] = truncated
            if chosen is None:
                return TaskResult(status=TaskStatus.FAILURE,
                                  failureReason='BUDGET_EXHAUSTED',
                                  steps=result.steps)
        clone = ctx.apply_on_clone(chosen)
        after = None
        if clone is not None:
            observation = ctx.adapter.observe(clone, ctx.actor)
            after = len((observation.get('ownPrivateState') or {}).get('hand') or [])
        result.steps.append('verify_hand_accounting')
        if after is not None and after < before:
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='HAND_ACCOUNTING_VIOLATION',
                              steps=result.steps,
                              diagnostics={'handBefore': before, 'handAfter': after})
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(chosen, 'draw_resolution')],
                          steps=result.steps,
                          diagnostics={'handBefore': before, 'handAfter': after})

    def validate_plan(self, ctx: TaskContext, result: TaskResult) -> bool:
        return super().validate_plan(ctx, result)


class EquipmentTask(_SingleStepTask):
    taskId = 'T05'
    taskName = '装备使用'
    priority = 60
    budgetNodes = 800
    budgetMs = 1500.0
    allowEmptyPlan = True

    def precondition(self, ctx: TaskContext) -> bool:
        if ctx.phase != 'PLAY':
            return False
        deck = _own_card_map(ctx)
        for semantic in ctx.legal_semantics():
            if semantic.kind not in ('USE_CARD', 'USE_EQUIPMENT'):
                continue
            for uid in semantic.cardIds:
                if uid in deck and scoring.is_equipment(deck[uid]):
                    return True
        return False

    def _linked(self, ctx: TaskContext, name: str) -> bool:
        for skill in ctx.skills_of(ctx.actor):
            for requirement in skill.get('resourceRequirements') or []:
                selector = requirement.get('selector') or {}
                if name in (selector.get('names') or []):
                    return True
                if name in (requirement.get('outputs') or []):
                    return True
        return False

    def decompose(self, ctx: TaskContext) -> TaskResult:
        steps = ['list_equipment_candidates']
        deck = _own_card_map(ctx)
        candidates = []
        for semantic in ctx.legal_semantics():
            if semantic.kind not in ('USE_CARD', 'USE_EQUIPMENT'):
                continue
            cards = [deck[uid] for uid in semantic.cardIds if uid in deck]
            if any(scoring.is_equipment(card) for card in cards):
                candidates.append((semantic, cards))
        if not candidates:
            return TaskResult(status=TaskStatus.SUCCESS, plan=[], steps=steps,
                              diagnostics={'executed': False,
                                           'reason': 'NO_EQUIPMENT_ACTION'})
        equipment = {pid: (ctx.public_player(pid).get('equipment') or [])
                     for pid in ctx.player_ids()}
        own_equipment = equipment.get(ctx.actor, [])
        # 装备牌唯一的用途就是装备自己（不能当基本牌打出）。把它放进空置装备栏
        # 时牌仍然属于自己，只是从手牌区转到装备区，因此手牌质量的下降不是
        # 真实损失；用与 z_Q 相同的单价抵消这一项，避免“装备永远不如留牌”。
        retained = scoring.retained_value(ctx.config, EQUIPMENT_ROLE_VALUE)
        over_limit = max(0, len(ctx.own_hand()) - ctx.hand_limit(ctx.actor))
        best = None
        best_net = 0.0
        diagnostics = {'candidates': [], 'overHandLimit': over_limit}
        for semantic, cards in candidates[:ctx.config['htn']['maxCandidates']]:
            if not ctx.consume():
                break
            equip = next(card for card in cards if scoring.is_equipment(card))
            name = scoring.card_name(equip)
            slot = scoring.card_category(equip)
            replaced = [card for card in own_equipment
                        if scoring.card_category(card) == slot]
            replacement_loss = sum(max(0.0, scoring.keep_score(ctx, card))
                                   for card in replaced)
            value = ctx.delta(semantic)
            if value is None:
                continue
            gain = value + (EQUIPMENT_SKILL_LINK_BONUS
                            if self._linked(ctx, name) else 0.0)
            net = gain - EQUIPMENT_REPLACE_RATIO * replacement_loss
            if not replaced:
                # 空置装备栏：装备牌没有第二种用法，留在手里不产生任何效果，
                # 还会被拆牌或弃牌阶段丢掉。势能里的负增量来自“手牌质量换
                # 装备”的区域转移，不是真实损失，因此这里只累加保值量。
                net = max(net, 0.0) + retained
            diagnostics['candidates'].append({
                'name': name, 'slot': slot, 'value': round(gain, 6),
                'replacementLoss': round(replacement_loss, 6),
                'net': round(net, 6), 'linked': self._linked(ctx, name)})
            if net > best_net:
                best, best_net = semantic, net
        steps.append('estimate_replacement_loss')
        steps.append('check_skill_linkage')
        if best is None:
            steps.append('equipment_stable')
            return TaskResult(status=TaskStatus.SUCCESS, plan=[],
                              estimatedValue=0.0, steps=steps,
                              diagnostics=diagnostics)
        steps.append('select_equipment')
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(best, 'equipment_upgrade', best_net)],
                          estimatedValue=best_net, steps=steps,
                          diagnostics=diagnostics)


class DrawEngineTask(_SingleStepTask):
    taskId = 'T06'
    taskName = '过牌引擎'
    priority = 70
    budgetNodes = 600
    budgetMs = 1500.0
    allowEmptyPlan = True

    def _draw_semantics(self, ctx: TaskContext) -> list:
        # 只认“把这张牌当作无中生有/五谷丰登使用”；技能以牌为材料时的
        # 牌名不是实际效果，不能据此判定过牌（那属于 T10 技能分支）。
        return _semantics_of_cards(ctx, scoring.DRAW_CARDS, kinds={'USE_CARD'})

    def _heal_semantics(self, ctx: TaskContext) -> list:
        """体力未满时的自我回复（桃对自己使用）。

        2v2 里桃既是最重要的救援牌，也是唯一的主动回复手段。没有这个分支时
        引擎会把桃一直留在手里，即使自己只剩 1 点体力也不会在回合内补回来，
        长期体力差会直接输掉比赛。
        """
        public = ctx.public_player(ctx.actor)
        if not public or public.get('hp', 0) >= public.get('max_hp', 0):
            return []
        if public.get('hp', 0) > HEAL_DANGER_HP:
            return []
        return _semantics_of_cards(ctx, scoring.SELF_HEAL_CARDS, kinds={'USE_CARD'})

    def precondition(self, ctx: TaskContext) -> bool:
        return ctx.phase == 'PLAY' and bool(self._draw_semantics(ctx)
                                            or self._heal_semantics(ctx))

    def decompose(self, ctx: TaskContext) -> TaskResult:
        steps = ['identify_draw_engine']
        counts = scoring.unknown_card_counts(ctx)
        key_names = scoring.required_card_names(ctx) | scoring.UNIVERSAL_SAVE_CARDS
        key_value = scoring.key_card_utility(ctx.config)
        candidates = self._draw_semantics(ctx)
        best = None
        best_net = None
        diagnostics = {'unknownCards': sum(counts.values()),
                       'keyCopies': sum(counts.get(name, 0) for name in key_names),
                       'keyValue': key_value,
                       'candidates': []}
        for semantic in candidates[:ctx.config['htn']['maxCandidates']]:
            if not ctx.consume():
                break
            names = _card_names(ctx, semantic)
            draws = max([DRAW_AMOUNTS.get(name, DRAW_AMOUNT_DEFAULT) for name in names]
                        or [DRAW_AMOUNT_DEFAULT])
            p_hit = scoring.key_hit_probability(counts, key_names, draws)
            deck = _own_card_map(ctx)
            # 与 T07 一致：keepScore 不是效用点，只按系数折算机会成本。
            cost = SPENT_CARD_COST * sum(
                max(0.0, scoring.keep_score(ctx, deck[uid]))
                for uid in semantic.cardIds if uid in deck)
            net = (scoring.draw_utility(ctx.config, draws)
                   + p_hit * key_value - cost)
            diagnostics['candidates'].append({'cards': names, 'draws': draws,
                                              'pHit': round(p_hit, 6),
                                              'cost': round(cost, 6),
                                              'net': round(net, 6)})
            if best_net is None or net > best_net:
                best, best_net = semantic, net
        steps.append('estimate_key_hit_probability')
        steps.append('subtract_draw_cost')
        # 自我回复：桃的收益是即时且可观测的，直接用一步增量估值，
        # 与过牌估计同属效用增量，可以在同一标尺上比较。
        for semantic in self._heal_semantics(ctx)[:ctx.config['htn']['maxCandidates']]:
            if not ctx.consume():
                break
            names = _card_names(ctx, semantic)
            deck = _own_card_map(ctx)
            # 增量估值已经计入“这张牌离开手牌”的数量损失，
            # 这里只再加一层保留价值（桃作为救援牌的期权价值）。
            cost = SPENT_CARD_COST * sum(
                max(0.0, scoring.keep_score(ctx, deck[uid]))
                for uid in semantic.cardIds if uid in deck)
            value = ctx.delta(semantic)
            if value is None:
                continue
            net = value - cost
            diagnostics['candidates'].append({'cards': names, 'draws': 0,
                                              'pHit': 1.0, 'cost': round(cost, 6),
                                              'net': round(net, 6),
                                              'mode': 'recover'})
            if best_net is None or net > best_net:
                best, best_net = semantic, net
        if best is None or best_net is None or best_net <= 0:
            steps.append('draw_engine_not_profitable')
            return TaskResult(status=TaskStatus.SUCCESS, plan=[],
                              estimatedValue=0.0, steps=steps,
                              diagnostics=diagnostics)
        steps.append('select_draw_engine')
        reason = ('self_recover'
                  if any(name in scoring.SELF_HEAL_CARDS
                         for name in _card_names(ctx, best))
                  else 'draw_engine')
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(best, reason, best_net)],
                          estimatedValue=best_net, steps=steps,
                          diagnostics=diagnostics)


class FocusAttackTask(_SingleStepTask):
    taskId = 'T07'
    taskName = '关键打击'
    priority = 85
    budgetNodes = 800
    budgetMs = 2000.0
    allowEmptyPlan = True

    def _attack_semantics(self, ctx: TaskContext) -> list:
        """实际打出的攻击牌；AOE 没有目标字段，单独识别。

        技能把牌当作材料时（`USE_SKILL_CARD` / `ACTIVATE_SKILL`）的牌名
        不是实际效果，归 T10 处理，不能在这里当作攻击。
        """
        enemies = set(ctx.enemies())
        result = []
        for semantic in _semantics_of_cards(
                ctx, scoring.ATTACK_CARDS,
                kinds={'USE_CARD', 'FOLLOWUP_SLASH'}):
            names = _card_names(ctx, semantic)
            if any(name in AOE_ATTACK_CARDS for name in names):
                result.append(semantic)
                continue
            if semantic.targetIds and set(semantic.targetIds) & enemies:
                result.append(semantic)
        return result

    def precondition(self, ctx: TaskContext) -> bool:
        return ctx.phase == 'PLAY' and bool(self._attack_semantics(ctx))

    def decompose(self, ctx: TaskContext) -> TaskResult:
        steps = ['list_attack_candidates']
        enemies = set(ctx.enemies())
        deck = _own_card_map(ctx)
        best = None
        best_net = None
        diagnostics = {'candidates': []}
        for semantic in self._attack_semantics(ctx)[:ctx.config['htn']['maxCandidates']]:
            names = _card_names(ctx, semantic)
            aoe = any(name in AOE_ATTACK_CARDS for name in names)
            if aoe:
                targets = [pid for pid in ctx.enemies() if pid in enemies]
            else:
                targets = [target for target in semantic.targetIds if target in enemies]
            if not targets:
                continue
            if not ctx.consume():
                break
            # 命中率与伤害必须扣除目标公开防具：八卦阵的判定闪、仁王盾挡黑杀、
            # 藤甲挡普通杀与南蛮/万箭、白银狮子限制伤害、青釭剑无视防具。
            # 只看手牌数的命中率会让引擎一直把杀打进藤甲/仁王盾，整局零伤害。
            attributes = scoring.attack_attributes(ctx, semantic, deck)
            total = 0.0
            detail = []
            for target in targets:
                factor = scoring.armor_mitigation(ctx, target, attributes)
                if factor <= 0:
                    detail.append({'target': target, 'blocked': True,
                                   'p_hit': 0.0})
                    continue
                p_hit = (1.0 - scoring.response_probability(ctx, target)) * factor
                amount = scoring.attack_damage(ctx, target, attributes)
                utility = scoring.damage_utility(ctx, target, amount)
                total += p_hit * utility
                detail.append({'target': target, 'pHit': round(p_hit, 6),
                               'armorFactor': round(factor, 6),
                               'damage': amount,
                               'damageValue': round(utility, 6)})
                if not aoe:
                    break
            cost = sum(scoring.spend_cost(ctx.config, deck[uid])
                       for uid in semantic.cardIds if uid in deck)
            net = total - cost
            diagnostics['candidates'].append({
                'cards': names, 'targets': semantic.targetIds,
                'perTarget': detail, 'cost': round(cost, 6),
                'net': round(net, 6)})
            if best_net is None or net > best_net:
                best, best_net = semantic, net
        steps.append('estimate_response_probability')
        steps.append('estimate_damage_and_kill')
        threshold = ctx.config['htn']['tauAttack']
        if best is None or best_net is None or best_net < threshold:
            steps.append('no_profitable_attack')
            return TaskResult(status=TaskStatus.SUCCESS, plan=[],
                              estimatedValue=0.0, steps=steps,
                              diagnostics=diagnostics)
        steps.append('select_single_attack')
        steps.append('replan_after_attack')
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(best, 'focus_attack', best_net)],
                          estimatedValue=best_net, steps=steps,
                          diagnostics=diagnostics)

    def validate_plan(self, ctx: TaskContext, result: TaskResult) -> bool:
        if not super().validate_plan(ctx, result):
            return False
        if not result.plan:
            return True
        if len(result.plan) != 1:
            return False
        names = _card_names(ctx, ctx.semantic(result.plan[0].semanticId))
        if any(name in AOE_ATTACK_CARDS for name in names):
            return True
        enemies = set(ctx.enemies())
        return bool(set(result.plan[0].targetIds) & enemies)


class ControlTask(_SingleStepTask):
    taskId = 'T08'
    taskName = '控制与封锁'
    priority = 65
    budgetNodes = 600
    budgetMs = 1500.0
    allowEmptyPlan = True

    def _control_semantics(self, ctx: TaskContext) -> list:
        # 同 T06：只认实际打出的控制牌，技能以牌为材料时归 T10。
        return _semantics_of_cards(ctx, scoring.CONTROL_CARDS, kinds={'USE_CARD'})

    def _delayed_value(self, ctx: TaskContext, names: list[str]) -> float:
        """延迟锦囊跳过阶段的收益（含判定逃脱概率）。

        - 乐不思蜀：跳过出牌阶段 ≈ 目标这一轮不再能造成伤害，收益按“己方
          最脆弱成员的 1 点伤害”折算；
        - 兵粮寸断：跳过摸牌阶段 ≈ 少摸 2 张牌；
        - 判定为指定花色即逃脱（乐不思蜀为红桃，兵粮寸断为梅花）。
        """
        name = next((item for item in names if item in DELAYED_TRICKS), '')
        escape_suits = JUDGE_ESCAPE_SUITS.get(name, ())
        escape = ctx.suit_probability(*escape_suits) if escape_suits else 1.0
        keep = max(0.0, 1.0 - escape)
        if name == '乐不思蜀':
            allies = [pid for pid in ctx.player_ids()
                      if ctx.team_of(pid) == ctx.team_of(ctx.actor)
                      and ctx.public_player(pid).get('alive', True)]
            if not allies:
                return 0.0
            victim = min(allies, key=lambda pid: int(
                ctx.public_player(pid).get('hp', 0)))
            return -scoring.damage_utility(ctx, victim, 1) * keep
        if name == '兵粮寸断':
            return scoring.draw_utility(ctx.config, 2) * keep
        return 0.0

    def precondition(self, ctx: TaskContext) -> bool:
        return ctx.phase == 'PLAY' and bool(self._control_semantics(ctx))

    def decompose(self, ctx: TaskContext) -> TaskResult:
        steps = ['list_control_candidates']
        enemies = set(ctx.enemies())
        allies = set(ctx.allies())
        deck = _own_card_map(ctx)
        best = None
        best_net = None
        diagnostics = {'candidates': [], 'friendlyFireRejected': 0}
        for semantic in self._control_semantics(ctx)[:ctx.config['htn']['maxCandidates']]:
            if not ctx.consume():
                break
            names = _card_names(ctx, semantic)
            targets = list(semantic.targetIds)
            if any(target in allies for target in targets):
                diagnostics['friendlyFireRejected'] += 1
                continue
            denied = 0.0
            # 被拆/弃的牌按与 z_Q 相同的用途宽度计价：控制收益必须与
            # “造成 1 点伤害”处在同一标尺，否则固定点数会让控制任务
            # 长期压过攻击任务，表现为整局只拆牌、不出杀。
            deny_equipment = scoring.card_utility(ctx.config, EQUIPMENT_ROLE_VALUE)
            deny_hand = scoring.card_utility(ctx.config, REFERENCE_CARD_VALUE)
            delayed = any(name in DELAYED_TRICKS for name in names)
            for target in targets:
                if target not in enemies:
                    continue
                if delayed:
                    # 延迟锦囊不是拆牌，而是让目标跳过一个阶段，价值取决于
                    # 被跳过的阶段本身：出牌阶段等于目标这一轮能造成的伤害，
                    # 摸牌阶段等于两张牌。判定牌逃脱的概率按剩余牌堆花色算。
                    denied += self._delayed_value(ctx, names)
                    continue
                public = ctx.public_player(target)
                equipment = public.get('equipment') or []
                # 过河拆桥/顺手牵羊只处理一张牌：取其较高者，
                # 不能把“可能有 2 张”当成 2 份收益；被偷到的牌与打出的
                # 牌在数量上相互抵消，因此不再额外计入获得收益。
                denied += max(deny_hand if ctx.hand_count(target) else 0.0,
                              deny_equipment if equipment else 0.0)
            cost = SPENT_CARD_COST * sum(
                max(0.0, scoring.keep_score(ctx, deck[uid]))
                for uid in semantic.cardIds if uid in deck)
            net = denied - cost
            diagnostics['candidates'].append({'cards': names, 'targets': targets,
                                              'denied': round(denied, 6),
                                              'cost': round(cost, 6),
                                              'net': round(net, 6)})
            if best_net is None or net > best_net:
                best, best_net = semantic, net
        steps.append('estimate_denied_value')
        steps.append('reject_teammate_targets')
        if best is None or best_net is None or best_net <= CONTROL_MIN_GAIN:
            steps.append('no_profitable_control')
            return TaskResult(status=TaskStatus.SUCCESS, plan=[],
                              estimatedValue=0.0, steps=steps,
                              diagnostics=diagnostics)
        steps.append('select_control')
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(best, 'control_lock', best_net)],
                          estimatedValue=best_net, steps=steps,
                          diagnostics=diagnostics)

    def validate_plan(self, ctx: TaskContext, result: TaskResult) -> bool:
        if not super().validate_plan(ctx, result):
            return False
        # 空计划表示本任务放弃出手（allowEmptyPlan），没有目标可校验。
        if not result.plan:
            return True
        allies = set(ctx.allies())
        return not (set(result.plan[0].targetIds) & allies)


class DefenseRescueTask(_SingleStepTask):
    taskId = 'T09'
    taskName = '防御与救援'
    priority = 95
    budgetNodes = 800
    budgetMs = 1500.0

    def _window_semantics(self, ctx: TaskContext) -> list:
        semantics = ctx.legal_semantics()
        if not any(semantic.kind == 'PASS' for semantic in semantics):
            return [semantic for semantic in semantics
                    if semantic.kind in ('RESPOND', 'RESCUE')]
        # 响应窗口除了基础牌响应，还可能提供不消耗手牌的八卦阵判定
        # （`respond_equipment`）。只看 RESPOND 会把“免费多一次闪”当成
        # 只能过，等于白送防御；其余动作仍按原样处理。
        return [semantic for semantic in semantics
                if semantic.kind in ('RESPOND', 'RESCUE', 'PASS')
                or (semantic.kind == 'USE_EQUIPMENT'
                    and semantic.operation == 'respond_equipment')]

    def precondition(self, ctx: TaskContext) -> bool:
        return ctx.world is not None and bool(self._window_semantics(ctx))

    def _is_self_rescue_liquor(self, ctx: TaskContext, semantic) -> bool:
        names = _card_names(ctx, semantic)
        return '酒' in names

    def decompose(self, ctx: TaskContext) -> TaskResult:
        steps = ['detect_response_window']
        semantics = self._window_semantics(ctx)
        if not semantics:
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='NO_RESPONSE_WINDOW',
                              steps=steps)
        pass_semantic = next((item for item in semantics if item.kind == 'PASS'), None)
        candidates = []
        rejected = []
        for semantic in semantics:
            if semantic.kind == 'PASS':
                continue
            if self._is_self_rescue_liquor(ctx, semantic):
                targets = set(semantic.targetIds)
                if targets and ctx.actor not in targets:
                    rejected.append({'semanticId': semantic.semanticId,
                                     'reason': 'LIQUOR_SELF_ONLY'})
                    continue
            candidates.append(semantic)
        steps.append('filter_illegal_rescue_resources')

        target_id = ctx.actor
        for semantic in candidates:
            if semantic.targetIds:
                target_id = semantic.targetIds[0]
                break
        incoming = scoring.damage_utility(ctx, target_id, 1)
        avoided = -incoming if incoming < 0 else 0.0
        red_probability = ctx.red_card_probability()
        deck = _own_card_map(ctx)
        best = None
        best_net = 0.0
        diagnostics = {'avoidedDamage': round(avoided, 6),
                       'redProbability': round(red_probability, 4),
                       'rejected': rejected, 'evaluated': []}
        for semantic in candidates[:ctx.config['htn']['maxCandidates']]:
            if not ctx.consume():
                break
            cost = SPENT_CARD_COST * sum(
                max(0.0, scoring.keep_score(ctx, deck[uid]))
                for uid in semantic.cardIds if uid in deck)
            if semantic.operation == 'respond_equipment':
                # 八卦阵判定：不消耗手牌，判定为红色才相当于打出闪。
                net = avoided * red_probability
            else:
                net = avoided - cost
            diagnostics['evaluated'].append({'semanticId': semantic.semanticId,
                                             'kind': semantic.kind,
                                             'cost': round(cost, 6),
                                             'net': round(net, 6)})
            if net > best_net:
                best, best_net = semantic, net
        steps.append('estimate_damage_and_death')
        steps.append('compare_rescue_cost')
        if best is None:
            steps.append('pass_window')
            if pass_semantic is None:
                if len(semantics) == 1:
                    return TaskResult(status=TaskStatus.SUCCESS,
                                      plan=[_intent(semantics[0], 'forced_response')],
                                      steps=steps, diagnostics=diagnostics)
                return TaskResult(status=TaskStatus.FAILURE,
                                  failureReason='NO_PASS_OPTION',
                                  steps=steps, diagnostics=diagnostics)
            return TaskResult(status=TaskStatus.SUCCESS,
                              plan=[_intent(pass_semantic, 'decline_response', 0.0)],
                              steps=steps, diagnostics=diagnostics)
        steps.append('select_response')
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(best, 'defend_or_rescue', best_net)],
                          estimatedValue=best_net, steps=steps,
                          diagnostics=diagnostics)

    def validate_plan(self, ctx: TaskContext, result: TaskResult) -> bool:
        if not super().validate_plan(ctx, result):
            return False
        intent = result.plan[0]
        if intent.kind == 'PASS':
            return True
        if '酒' not in [ctx.name_of(uid) for uid in intent.cardIds]:
            return True
        return not intent.targetIds or ctx.actor in intent.targetIds


SKILL_IR_DAMAGE_OPS = frozenset({'DAMAGE', 'LOSE_HP'})
# 只有“目标真的失去一张牌”的效果才算控制收益；`USE_CARD`/`TRANSFORM_CARD`
# 等只是把牌换了个用法，`ANNOTATE_CARD` 是记账，都不能当成拆掉对手一张牌。
# `MOVE_CARDS` 是极系列“收牌/夺牌”类技能（如虎魄）的唯一效果声明，按目标
# 失去一张牌计价。
SKILL_IR_DENY_OPS = frozenset({'DISCARD', 'MOVE_CARDS'})
# 自己获得牌/摸牌：与 `draw_utility` 同尺度。
SKILL_IR_GAIN_OPS = frozenset({'FIND_GAIN', 'DRAW'})
# 回复体力：等价于少挨一次伤害。
SKILL_IR_HEAL_OPS = frozenset({'RECOVER', 'RECOVER_TO'})
# 技能授予的一次“额外使用某张牌”（如尊北的万箭齐发、翊汉的额外出牌）。
SKILL_IR_CARD_USE_OPS = frozenset({'USE_CARD'})
# 抵消/防止一次事件（如武卫抵消伤害牌）：等价于避免一次伤害。
SKILL_IR_AVOID_OPS = frozenset({'NULLIFY_CARD_EFFECT', 'PREVENT_EVENT'})
SKILL_IR_TEMPORAL_CATEGORY = 'TEMPORAL'

_IR_PATH_TOKEN = None
_IR_BRANCH_TOKEN = None


def _effect_group(path: str) -> str:
    """同一个 IF/CASE 的互斥分支归到同一组，避免 then/otherwise 被重复计价。

    `B00.effects[3]/then[0]` 与 `B00.effects[3]/otherwise[0]` 是同一个 IF 的
    两个互斥分支，必须合成一组后取较大者；同一分支内顺序结算的多条效果路径
    不同（`.../then[0]/effects[0]` 与 `[1]`），仍各自独立求和。`cases/XXX`
    同理。此前只处理 `/cases/`，煮酒这类 `IF 同色 → 回复 / 否则 → 伤害` 的
    技能会把两个分支的收益相加（0.33），在任务比较里压过出杀（0.11）。
    """
    global _IR_BRANCH_TOKEN
    if _IR_BRANCH_TOKEN is None:
        import re
        _IR_BRANCH_TOKEN = re.compile(r'/(?:then|otherwise|cases)\[[^\]]*\]')
    return _IR_BRANCH_TOKEN.sub('/{}', str(path or ''))


def _effect_node(record: dict, path: str) -> dict | None:
    """把 IR 效果路径（如 `B00.effects[1]/then[0]/child`）解析回原始效果节点。

    `irreversibleEffects` 只保留 op/分类/路径，判断“谁使用这张牌、目标是谁”
    必须回到原始 JSON；路径由 `skill_ir_adapter._classify_effects` 生成，
    根节点是该 branch 本身。
    """
    global _IR_PATH_TOKEN
    if _IR_PATH_TOKEN is None:
        import re
        _IR_PATH_TOKEN = re.compile(r'([A-Za-z_]+)(?:\[(\d+)\])?')
    head, _, rest = str(path or '').partition('.')
    branch = next((item for item in record.get('branches') or []
                   if item.get('branchId') == head), None)
    if branch is None:
        return None
    node = branch
    for token in rest.split('/'):
        if not token:
            continue
        match = _IR_PATH_TOKEN.fullmatch(token)
        if match is None:
            return None
        key, index = match.group(1), match.group(2)
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
        if index is not None:
            position = int(index)
            if not isinstance(node, list) or position >= len(node):
                return None
            node = node[position]
        if node is None:
            return None
    return node if isinstance(node, dict) else None


def _declared_draw_count(node: dict | None) -> int:
    """效果声明了数值张数时按声明计数，表达式（如 COUNT/DISTINCT）按 1 张。"""
    count = (node or {}).get('count')
    if isinstance(count, int) and not isinstance(count, bool):
        return max(1, count)
    return 1


def _card_use_value(ctx, node: dict | None) -> float:
    """技能授予的额外出牌折算成收益。

    只对“技能拥有者自己使用、且牌面属于攻击类”的出牌计收益。由其他人使用
    （如争擂胜者、被抵消效果后反击的来源）不计正收益，避免把对手的出牌
    当成自己的收益；目标集合为空表示对所有其他角色结算（AOE）。
    """
    if not isinstance(node, dict):
        return 0.0
    name = node.get('name')
    # `name` 也可能是指向选择结果的引用（如极太史慈的“使用装备区的牌”），
    # 不是固定牌名：无法判断牌面收益时不计正收益。
    if not isinstance(name, str) or name not in scoring.ATTACK_CARDS:
        return 0.0
    player = node.get('player') or {}
    if player.get('ref') != 'owner':
        return 0.0
    enemies = set(ctx.enemies())
    targets = [item for item in (node.get('targets') or [])
               if isinstance(item, str) and item in enemies]
    aoe = name in AOE_ATTACK_CARDS
    if not targets:
        # 目标在后续窗口选择：AOE 对所有其他角色结算，单目标牌只按一个
        # 敌人平均估计，不能把一次出牌算成同时命中所有敌人。
        targets = list(enemies)
        average = not aoe
    else:
        average = False
    if not targets:
        return 0.0
    total = 0.0
    for target in targets:
        p_hit = 1.0 - scoring.response_probability(ctx, target)
        total += p_hit * scoring.damage_utility(ctx, target, 1)
        if not aoe and not average:
            break
    return total / len(targets) if average else total


def _avoid_value(ctx, node: dict | None) -> float:
    """抵消一次伤害牌/事件：收益等于被保护角色少挨的那一点伤害。"""
    target = (node or {}).get('target') or {}
    ref = target.get('ref') if isinstance(target, dict) else None
    victim = ctx.actor
    if isinstance(ref, str) and ref in ctx.player_ids():
        victim = ref
    incoming = scoring.damage_utility(ctx, victim, 1)
    return -incoming if incoming < 0 else 0.0


SKILL_IR_EFFECT_CATEGORIES = (
    (SKILL_IR_DAMAGE_OPS, 'DAMAGE'),
    (SKILL_IR_DENY_OPS, 'DENY'),
    (SKILL_IR_GAIN_OPS, 'GAIN'),
    (SKILL_IR_HEAL_OPS, 'HEAL'),
    (SKILL_IR_CARD_USE_OPS, 'CARD_USE'),
    (SKILL_IR_AVOID_OPS, 'AVOID'),
)


def _skill_effect_category(op) -> str | None:
    for ops, category in SKILL_IR_EFFECT_CATEGORIES:
        if op in ops:
            return category
    return None


def _damage_values(ctx, semantic, count: int) -> list[float]:
    """多段伤害各自的目标价值：按实际目标分摊，目标未定义时取存活敌人平均。

    实际目标必须包含队友：煮酒这类“与目标交换一张牌，不同色则对其造成
    1 点伤害”的技能允许把队友当目标，对队友的伤害是负收益，不能因为
    “目标里没有敌人”就退化成按敌人平均计正收益。
    """
    if count <= 0:
        return []
    players = set(ctx.player_ids())
    explicit = [pid for pid in semantic.targetIds if pid in players]
    if explicit:
        return [scoring.damage_utility(ctx, explicit[index % len(explicit)], 1)
                for index in range(count)]
    living = list(ctx.enemies())
    if not living:
        return [0.0] * count
    average = sum(scoring.damage_utility(ctx, pid, 1) for pid in living) / len(living)
    return [average] * count


def _deny_targets_owner(record: dict, node: dict | None) -> bool:
    """被弃/被移动的牌是否来自技能拥有者自己。

    武威这类“自己弃 n 张、目标也弃 n 张”的技能，IR 里两条 DISCARD 的
    actor 都是 owner，只有 `cards` 指向的选择能区分归属：指向 owner 自己的
    选择是成本（材料已按卡牌单价扣除），指向目标的选择才是控制收益。
    此前两条都按“拆掉对手一张牌”计价，武威因此虚高 0.0475。
    """
    if not isinstance(node, dict):
        return False
    cards = node.get('cards')
    ref = cards.get('ref') if isinstance(cards, dict) else None
    if not isinstance(ref, str) or not ref.startswith('choice.'):
        return False
    choice_id = ref.split('.', 1)[1]
    for branch in record.get('branches') or []:
        for choice in branch.get('choices') or []:
            if choice.get('id') != choice_id:
                continue
            owner = (choice.get('selector') or {}).get('owner') or {}
            return owner.get('ref') == 'owner'
    return False


def _skill_effect_value(ctx, category: str, effect: dict, record: dict) -> float:
    """单个 IR 效果折算成与叶值同一标尺的收益。"""
    if category == 'DENY':
        node = _effect_node(record, effect.get('path'))
        if _deny_targets_owner(record, node):
            return 0.0
        return scoring.card_utility(ctx.config, REFERENCE_CARD_VALUE)
    if category == 'GAIN':
        node = _effect_node(record, effect.get('path'))
        return scoring.draw_utility(ctx.config, _declared_draw_count(node))
    if category == 'HEAL':
        allies = [pid for pid in ctx.player_ids()
                  if ctx.team_of(pid) == ctx.team_of(ctx.actor)
                  and ctx.public_player(pid).get('alive', True)]
        if not allies:
            return 0.0
        weakest = min(allies, key=lambda pid: int(
            ctx.public_player(pid).get('hp', 0)))
        return -scoring.damage_utility(ctx, weakest, 1)
    if category == 'CARD_USE':
        return _card_use_value(ctx, _effect_node(record, effect.get('path')))
    if category == 'AVOID':
        return _avoid_value(ctx, _effect_node(record, effect.get('path')))
    return 0.0


def _skill_ir_value(ctx, record: dict, semantic) -> float | None:
    """按技能 IR 的不可逆效果估计收益（只在命中敌方目标时计入）。

    需要其他角色做选择的技能（如焚离：目标各弃一张，再对其中两名造成
    伤害）在一步增量里停在对方的 CHOOSE 窗口，`resolved_delta` 只能看到
    0 收益。若因此把所有主动技能都判成 0，引擎会整局不发动技能。这里
    用 IR 中已声明的效果做保守估计：伤害按 `damage_utility`，拆牌/夺牌按
    卡牌优势单价，摸牌按声明张数，回复按“少挨一次伤害”，额外出牌按
    攻击牌的命中收益，抵消事件按被避免的伤害。

    **互斥分支取平均**：同一 IF 的 then/otherwise、同一 CASE 的各分支不可能
    同时结算，按效果类别分开累加会把“回复 1 或造成 1 点伤害”算成两者之和，
    主动技能因此在任务比较中恒压过攻击牌（煮酒 0.33 压过雷杀 0.11）。分支
    条件（同色、判定花色等）由不可见信息决定，按等概率取平均：既不再重复
    计价，也不会假设“总走对自己最有利的分支”（对队友造成伤害的分支是真实
    的负收益，取最大会把“拿队友赌 50%”估成正收益）。
    """
    effects = record.get('irreversibleEffects') or []
    groups: dict[str, list[tuple[str, dict]]] = {}
    for effect in effects:
        category = _skill_effect_category(effect.get('op'))
        path = _effect_group(effect.get('path'))
        if category is None or not path:
            continue
        bucket = groups.setdefault(path, [])
        if any(item[0] == category for item in bucket):
            continue
        bucket.append((category, effect))
    if not groups:
        return None
    damage_groups = [path for path, bucket in groups.items()
                     if any(category == 'DAMAGE' for category, _ in bucket)]
    damage_values = _damage_values(ctx, semantic, len(damage_groups))
    total = 0.0
    for path in sorted(groups):
        alternatives = []
        for category, effect in groups[path]:
            if category == 'DAMAGE':
                alternatives.append(damage_values[damage_groups.index(path)])
            else:
                alternatives.append(_skill_effect_value(ctx, category, effect,
                                                       record))
        if not alternatives:
            continue
        value = sum(alternatives) / len(alternatives)
        # 只有 then 分支、没有对应的 otherwise 分支：效果是否发生取决于一个
        # 未声明的条件（如武威的“我方点数不大于对方”），按一半概率折算，
        # 不能把条件成立的收益当成必然发生。
        conditional = len(alternatives) == 1 and any(
            '/then[' in str(effect.get('path') or '')
            for _category, effect in groups[path])
        if conditional:
            value *= 0.5
        total += value
    return total


class SkillBurstTask(_SingleStepTask):
    taskId = 'T10'
    taskName = '技能爆发'
    priority = 92
    budgetNodes = 1200
    budgetMs = 2500.0
    allowEmptyPlan = True

    def _skill_semantics(self, ctx: TaskContext) -> list:
        return ctx.semantics_by_kind('ACTIVATE_SKILL')

    def _resolution_semantics(self, ctx: TaskContext) -> list:
        """技能/牌结算窗口中的材料或分支选择。"""
        result = []
        for semantic in ctx.legal_semantics():
            if semantic.kind not in ('CHOOSE', 'SELECT_CARD', 'PAY_COST',
                                     'REVEAL_CARD', 'CONTINUE'):
                continue
            if semantic.kind in ('SELECT_CARD', 'PAY_COST', 'REVEAL_CARD') \
                    and semantic.cardIds:
                result.append(semantic)
                continue
            option = semantic.optionId or ''
            if semantic.kind == 'CONTINUE' and semantic.operation.startswith('resume'):
                result.append(semantic)
                continue
            if semantic.kind == 'CHOOSE' and option.startswith('answer:'):
                # PLAY 阶段的 CHOOSE 只出现在结算窗口：答案可以是牌实例 ID、
                # 隐藏手牌位置引用、分支标签或序号。窗口内都必须给出合法选择。
                result.append(semantic)
        return result

    def precondition(self, ctx: TaskContext) -> bool:
        if ctx.phase == 'PLAY':
            return bool(self._skill_semantics(ctx) or self._resolution_semantics(ctx))
        # 触发式可选技能在任意阶段开窗（伤害结算、成为目标后、回合开始等），
        # 阶段不是 PLAY 时只处理已有结算窗口，不主动发动出牌阶段技能。
        return bool(self._resolution_semantics(ctx))

    def _skill_record(self, ctx: TaskContext, skill_id: str) -> dict | None:
        for skill in ctx.skills_of(ctx.actor):
            if skill.get('skillId') == skill_id:
                return skill
        return None

    def _resolve_window(self, ctx: TaskContext, semantics: list) -> TaskResult:
        """结算窗口的材料选择：按 KeepScore 取占用最小的合法选项。

        结算窗口处于挂起技能/牌的处理区（PROCESSING），粒子副本会替换处理区
        内容而破坏挂起不变量，因此这里不做粒子反事实，只做公开信息上的
        确定性选择：优先交出保留价值最低的牌。

        例外是“触发式可选技能”窗口（`activate_or_pass`）：两个选项都不交牌，
        只按弃牌成本比较会让 activate 与 pass 恒为 0，结果完全取决于动作
        枚举顺序（实测 V2 在全部触发窗口都选 PASS）。这类窗口必须比较
        “发动/放弃”的真实收益差，用后续结算的势能增量与 IR 效果估值补足。
        """
        steps = ['detect_resolution_window']
        deck = _own_card_map(ctx)
        trigger_record = self._trigger_skill_record(ctx, semantics)
        chosen = None
        chosen_cost = None
        chosen_value = 0.0
        diagnostics = {'candidates': len(semantics), 'trigger': trigger_record
                       is not None, 'evaluated': []}
        for semantic in semantics[:ctx.config['htn']['maxCandidates']]:
            if not ctx.consume():
                break
            cost = 0.0
            value = 0.0
            for uid in semantic.cardIds:
                card = deck.get(uid) or {'uid': uid, 'name': ctx.name_of(uid)}
                if card.get('name'):
                    cost += max(0.0, scoring.keep_score(ctx, card))
            option = semantic.optionId or ''
            if not semantic.cardIds and option.startswith('answer:'):
                try:
                    answer = json.loads(option[len('answer:'):])
                except json.JSONDecodeError:
                    answer = None
                if isinstance(answer, str):
                    if ctx.world is not None and answer in getattr(ctx.world, 'cards', {}):
                        card = deck.get(answer) or {'uid': answer,
                                                    'name': ctx.name_of(answer)}
                        if card.get('name'):
                            cost += max(0.0, scoring.keep_score(ctx, card))
                    else:
                        cost += scoring.option_cost(ctx, answer)
                elif isinstance(answer, dict) and 'hidden_hand' in answer:
                    # 隐藏手牌位置引用：牌面对行动者不可见，不做牌名推断。
                    cost += 0.0
                elif trigger_record is not None:
                    value = self._trigger_value(ctx, semantic, answer,
                                                trigger_record)
            if chosen_cost is None or (value - cost) > (chosen_value - chosen_cost):
                chosen, chosen_cost = semantic, cost
                chosen_value = value
            diagnostics['evaluated'].append({
                'semanticId': semantic.semanticId,
                'option': option[:80],
                'cost': round(cost, 6), 'value': round(value, 6)})
        steps.append('rank_by_keep_cost')
        steps.append('compare_trigger_gain')
        if chosen is None:
            chosen = semantics[0]
            chosen_cost = 0.0
        steps.append('select_resolution_choice')
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(chosen, 'skill_resolution_choice',
                                        chosen_value - chosen_cost)],
                          estimatedValue=chosen_value - chosen_cost,
                          steps=steps,
                          diagnostics=diagnostics)

    def _trigger_skill_record(self, ctx: TaskContext,
                              semantics: list) -> dict | None:
        """识别 `activate_or_pass` 触发窗口，返回当前挂起的技能记录。"""
        if not any(semantic.kind == 'PASS' for semantic in semantics):
            return None
        activates = False
        for semantic in semantics:
            if semantic.kind != 'CHOOSE':
                continue
            option = semantic.optionId or ''
            if not option.startswith('answer:'):
                continue
            try:
                answer = json.loads(option[len('answer:'):])
            except json.JSONDecodeError:
                continue
            if (isinstance(answer, bool) and answer) or (
                    isinstance(answer, dict) and answer.get('activate')):
                activates = True
                break
        if not activates:
            return None
        pending = getattr(ctx.world, '_agent_pending', None)
        if not isinstance(pending, dict):
            return None
        skill_id = pending.get('skill')
        owner = pending.get('skill_owner') or pending.get('owner')
        if not skill_id or owner != ctx.actor:
            return None
        return self._skill_record(ctx, skill_id)

    def _trigger_value(self, ctx: TaskContext, semantic, answer,
                       record: dict) -> float:
        """发动触发式技能的收益：后续结算势能增量与 IR 效果估值取较大者。

        放弃（pass）收益为 0；发动收益来自同一行动者的后续窗口结算，
        结算走不完（需要其他角色选择）时用 IR 声明效果补足。
        """
        if answer is False or (isinstance(answer, dict)
                               and not answer.get('activate')):
            return 0.0
        value = ctx.resolved_delta(semantic)
        if value is None:
            value = ctx.delta(semantic)
        value = value or 0.0
        ir_value = _skill_ir_value(ctx, record, semantic)
        if ir_value is not None:
            value = max(value, ir_value)
        return value

    def decompose(self, ctx: TaskContext) -> TaskResult:
        semantics = ctx.legal_semantics()
        # 触发式可选技能窗口同时提供“发动”和“放弃（PASS）”：必须把两者放在
        # 一起比较，按弃牌成本排序会把整组当成只能发动或只能放弃。
        if self._trigger_skill_record(ctx, semantics) is not None:
            return self._resolve_window(ctx, semantics)
        resolution = self._resolution_semantics(ctx)
        if resolution and not self._skill_semantics(ctx):
            return self._resolve_window(ctx, resolution)
        steps = ['list_skill_branches']
        semantics = self._skill_semantics(ctx)
        known = []
        blocked = []
        for semantic in semantics:
            record = self._skill_record(ctx, semantic.skillId)
            if record is None:
                blocked.append({'skillId': semantic.skillId,
                                'reason': 'SKILL_NOT_IN_CATALOG'})
            else:
                known.append((semantic, record))
        diagnostics = {'blockedSkills': blocked, 'candidates': [],
                       # 诊断快照：发动前的手牌；发动后的实际手牌由评测日志
                       # 在世界步进后读取，这里不预演、不改变任何取值。
                       'handBefore': [scoring.card_name(card)
                                      for card in ctx.own_hand()]}
        if not known:
            steps.append('report_blocked_skills')
            return TaskResult(status=TaskStatus.BLOCKED,
                              blockedReason='BLOCKED_SKILL_IR',
                              steps=steps, diagnostics=diagnostics)
        best = None
        best_net = None
        deck = _own_card_map(ctx)
        for semantic, record in known[:ctx.config['htn']['maxCandidates']]:
            if not ctx.consume():
                break
            irreversible = record.get('irreversibleEffects') or []
            # 只有“改变后续阶段顺序”的效果才收风险成本；伤害/拆牌等效果
            # 本身就是收益，已在 value 中计价，不能再按条数重复扣费。
            cost = SKILL_TEMPORAL_COST * sum(
                1 for effect in irreversible
                if effect.get('category') == SKILL_IR_TEMPORAL_CATEGORY)
            # 技能材料（手牌/装备）必须按与其他任务相同的单价扣除机会成本。
            # 此前只扣“风险成本”，材料被当成免费：极关羽会把【杀】【火杀】
            # 【闪】甚至【桃】当材料反复发动技能，整局既不还手也不闪避。
            materials = sum(
                scoring.spend_cost(ctx.config, deck[uid])
                for uid in semantic.cardIds if uid in deck)
            # 技能收益常在后续 CHOOSE 窗口结算，必须把窗口走完再比较；
            # 走不完时用 IR 效果估计补足，避免所有主动技能都被判成 0。
            value = ctx.resolved_delta(semantic)
            ir_value = _skill_ir_value(ctx, record, semantic)
            # IR 估值是效果毛收益，必须扣掉材料后才能与 resolved_delta
            # 的净增量比较，否则毛收益恒压过净收益。
            ir_net = None if ir_value is None else ir_value - materials
            if value is None:
                value = ir_net
            elif ir_net is not None:
                value = max(value, ir_net)
            if value is None:
                continue
            net = value - cost
            diagnostics['candidates'].append({
                'skillId': semantic.skillId, 'name': record.get('name'),
                'value': round(value, 6), 'irreversibleCost': round(cost, 6),
                'materialCost': round(materials, 6),
                'materials': [scoring.card_name(deck[uid])
                              for uid in semantic.cardIds if uid in deck],
                'net': round(net, 6),
                'resources': action_resources(semantic, ctx.skill_catalog)})
            if best_net is None or net > best_net:
                best, best_net = semantic, net
        steps.append('estimate_irreversible_cost')
        steps.append('estimate_branch_value')
        threshold = ctx.config['htn']['tauSkill']
        # 空转循环已在世界模型层消除：无实际选项的收牌控制不再生成合法
        # 动作。这里保持规范门槛（净收益 ≥ τ），因为需要后续选择窗口的
        # 技能在一步增量里可能正好为 0。
        if best is None or best_net is None or best_net < threshold:
            steps.append('hold_skill')
            return TaskResult(status=TaskStatus.SUCCESS, plan=[],
                              estimatedValue=0.0, steps=steps,
                              diagnostics=diagnostics)
        steps.append('select_branch')
        steps.append('replan_after_skill')
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(best, 'skill_branch', best_net)],
                          estimatedValue=best_net, steps=steps,
                          diagnostics=diagnostics)

    def validate_plan(self, ctx: TaskContext, result: TaskResult) -> bool:
        if not super().validate_plan(ctx, result):
            return False
        if not result.plan:
            return True
        intent = result.plan[0]
        if intent.kind == 'PASS':
            return True
        if intent.kind in ('CHOOSE', 'SELECT_CARD', 'PAY_COST', 'REVEAL_CARD',
                           'CONTINUE'):
            return intent.semanticId in {semantic.semanticId
                                         for semantic in self._resolution_semantics(ctx)}
        return (intent.skillId is not None
                and self._skill_record(ctx, intent.skillId) is not None)


class DiscardEndTask(_SingleStepTask):
    taskId = 'T11'
    taskName = '弃牌与结束'
    priority = 55
    budgetNodes = 400
    budgetMs = 800.0

    def _end_actions(self, ctx: TaskContext) -> list:
        return [semantic for semantic in ctx.legal_semantics()
                if semantic.kind in ('END_PLAY_PHASE', 'END_TURN')]

    def precondition(self, ctx: TaskContext) -> bool:
        if ctx.phase in ('DISCARD', 'FINISH'):
            return True
        if ctx.phase == 'PLAY' and self._end_actions(ctx):
            return True
        if ctx.phase in (None, 'NONE'):
            semantics = ctx.legal_semantics()
            return len(semantics) == 1 and semantics[0].kind == 'END_TURN'
        return False

    def decompose(self, ctx: TaskContext) -> TaskResult:
        steps = ['determine_phase']
        if ctx.phase in ('FINISH', None, 'NONE'):
            ends = [semantic for semantic in ctx.legal_semantics()
                    if semantic.kind in ('END_TURN', 'ADVANCE_PHASE', 'CONTINUE')]
            if not ends:
                return TaskResult(status=TaskStatus.FAILURE,
                                  failureReason='END_TURN_ACTION_MISSING',
                                  steps=steps)
            steps.append('close_turn')
            return TaskResult(status=TaskStatus.SUCCESS,
                              plan=[_intent(ends[0], 'end_turn')],
                              steps=steps, diagnostics={'phase': ctx.phase})
        if ctx.phase == 'PLAY':
            ends = self._end_actions(ctx)
            if not ends:
                return TaskResult(status=TaskStatus.FAILURE,
                                  failureReason='END_ACTION_MISSING',
                                  steps=steps)
            steps.append('end_play_phase')
            return TaskResult(status=TaskStatus.SUCCESS,
                              plan=[_intent(ends[0], 'end_play_phase')],
                              steps=steps,
                              diagnostics={'phase': 'PLAY'})
        rules = ctx.public_player(ctx.actor).get('rules') or {}
        hand_limit = (int(rules['hand_limit']) if 'hand_limit' in rules
                      else ctx.hand_limit(ctx.actor))
        hand = ctx.own_hand()
        excess = max(0, len(hand) - hand_limit)
        steps.append(f'compute_excess={excess}')
        if excess <= 0:
            ends = [semantic for semantic in ctx.legal_semantics()
                    if semantic.kind in ('END_TURN', 'ADVANCE_PHASE', 'CONTINUE')]
            if not ends:
                return TaskResult(status=TaskStatus.FAILURE,
                                  failureReason='END_TURN_ACTION_MISSING',
                                  steps=steps)
            return TaskResult(status=TaskStatus.SUCCESS,
                              plan=[_intent(ends[0], 'end_turn')],
                              steps=steps,
                              diagnostics={'excess': 0, 'handLimit': hand_limit})
        scores = scoring.keep_scores(ctx)
        discards = [semantic for semantic in ctx.legal_semantics()
                    if semantic.kind == 'DISCARD']
        if not discards:
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='DISCARD_ACTION_MISSING',
                              steps=steps, diagnostics={'excess': excess})
        best = None
        best_total = None
        for semantic in discards:
            if len(semantic.cardIds) != excess:
                continue
            total = sum(scores.get(uid, 0.0) for uid in semantic.cardIds)
            if best_total is None or total < best_total:
                best, best_total = semantic, total
        steps.append('score_keep_value')
        if best is None:
            best = min(discards, key=lambda item: sum(scores.get(uid, 0.0)
                                                      for uid in item.cardIds))
            best_total = sum(scores.get(uid, 0.0) for uid in best.cardIds)
        kept = {uid: scores[uid] for uid in scores
                if uid not in set(best.cardIds)}
        threshold = ctx.config['htn']['tauKeep']
        conflicts = [uid for uid in best.cardIds if scores.get(uid, 0.0) > threshold]
        steps.append('check_key_card_conflict')
        return TaskResult(status=TaskStatus.SUCCESS,
                          plan=[_intent(best, 'discard_excess', best_total)],
                          estimatedValue=best_total or 0.0,
                          steps=steps,
                          diagnostics={'excess': excess, 'handLimit': hand_limit,
                                       'discarded': list(best.cardIds),
                                       'discardScore': round(best_total or 0.0, 6),
                                       'keyCardConflicts': conflicts,
                                       'keptMinScore': round(min(kept.values()), 6)
                                       if kept else None})

    def validate_plan(self, ctx: TaskContext, result: TaskResult) -> bool:
        if not super().validate_plan(ctx, result):
            return False
        intent = result.plan[0]
        if intent.kind != 'DISCARD':
            return True
        excess = result.diagnostics.get('excess')
        if excess is None or len(intent.cardIds) != excess:
            return False
        own = {card['uid'] for card in ctx.own_hand()}
        return set(intent.cardIds) <= own


def default_registry():
    from .core import TaskRegistry
    return TaskRegistry([
        SelectTeamTask(),
        OpeningMulliganTask(),
        TurnStartTask(),
        DrawPhaseTask(),
        EquipmentTask(),
        DrawEngineTask(),
        FocusAttackTask(),
        ControlTask(),
        DefenseRescueTask(),
        SkillBurstTask(),
        DiscardEndTask(),
    ])
