"""W15 ISMCTS 完整搜索（规范 10.5 - 10.9）。

流程（规范 10.6）：
1. 读取根玩家观察与合法动作语义集合；
2. 用 W11 信念采样得到粒子，并物化为隐藏世界；
3. 建立根信息集节点，登记**全部**合法动作（先验只排序、不删除）；
4. 反复采样粒子、克隆世界、在树上选择动作、执行、反向传播，直到预算耗尽；
5. 终局返回 ±1；未终局返回 BaseUtility；到达视野边界用启发式 Rollout 补足；
6. 按风险调整价值（均值与 CVaR 的加权）选择根动作，并解析为真实世界的具体动作。

信息集一致（规范 11.2）：
- 动作边的 semanticId 属于该节点行动者自己的信息集，不同粒子共享同一节点时
  动作集合必然一致；
- 根动作由根玩家的观察定义，执行前逐粒子用该粒子自己的合法动作映射；
  映射失败说明粒子与该动作不兼容，本次迭代作废，不写入统计量。

非根节点使用渐进扩展 K(N)=max(2, ceil(k·N^α))；根节点始终全部展开。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from time import perf_counter

from ..adapter.action_adapter import ActionSemantic
from ..belief.particle_materializer import materialize_all
from ..belief.particle_sampler import sample_belief
from ..core.errors import EngineError, ErrorCode
from ..evaluation.base_utility import evaluate_world
from ..runtime.budget import SearchBudget
from ..runtime.execution import execute_concrete
from ..runtime.fallback_policy import choose_fallback
from .backup import backup
from .infoset import information_set_key, team_name
from .nodes import ISMCTSActionEdge, ISMCTSNode
from .priors import prior_scores, prior_weights
from .seeding import iteration_rng
from .selection import select_edge
from .tree import InformationSetTree

DEFAULT_MAX_ITERATIONS = 4000
DEFAULT_MODE = 'PUCT'
STATUS_SEARCHED = 'SEARCHED'
STATUS_FORCED = 'FORCED'
STATUS_PRIOR = 'PRIOR'
STATUS_FALLBACK = 'FALLBACK'
STATUS_NO_ACTION = 'NO_ACTION'


@dataclass
class RootActionStat:
    semantic: ActionSemantic
    visits: int = 0
    totalValue: float = 0.0
    samples: list[float] = field(default_factory=list)

    @property
    def meanValue(self) -> float:
        return self.totalValue / self.visits if self.visits else 0.0

    def robust_value(self, risk_weight: float, cvar_alpha: float) -> float:
        """风险调整价值 = (1-ρ)·均值 + ρ·CVaR_α（最差 α 比例的均值）。"""
        if not self.samples:
            return 0.0
        ordered = sorted(self.samples)
        count = max(1, int(math.ceil(cvar_alpha * len(ordered))))
        cvar = sum(ordered[:count]) / count
        return (1.0 - risk_weight) * self.meanValue + risk_weight * cvar

    def to_dict(self, risk_weight: float, cvar_alpha: float) -> dict:
        return {
            'semanticId': self.semantic.semanticId,
            'kind': self.semantic.kind,
            'visits': self.visits,
            'meanValue': self.meanValue,
            'robustValue': self.robust_value(risk_weight, cvar_alpha),
        }


@dataclass
class SearchResult:
    status: str
    semantic: ActionSemantic | None = None
    action: dict | None = None
    value: float = 0.0
    iterations: int = 0
    nodes: int = 0
    elapsedMs: float = 0.0
    fallbackUsed: bool = False
    rootActions: list[dict] = field(default_factory=list)
    diagnostics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            'status': self.status,
            'semanticId': None if self.semantic is None else self.semantic.semanticId,
            'value': self.value,
            'iterations': self.iterations,
            'nodes': self.nodes,
            'elapsedMs': self.elapsedMs,
            'fallbackUsed': self.fallbackUsed,
            'rootActions': list(self.rootActions),
            'diagnostics': dict(self.diagnostics),
        }


def _unique_semantics(semantics) -> list:
    seen = {}
    for semantic in semantics:
        seen.setdefault(semantic.semanticId, semantic)
    return list(seen.values())


def _unique_pairs(pairs) -> list:
    seen = {}
    for semantic, concrete in pairs:
        seen.setdefault(semantic.semanticId, (semantic, concrete))
    return list(seen.values())


class ISMCTSSearch:
    """信息集蒙特卡洛树搜索。不修改输入世界，所有推演在副本上进行。"""

    def __init__(self, adapter, config: dict, seed: int = 0,
                 mode: str = DEFAULT_MODE):
        self.adapter = adapter
        self.config = config
        self.seed = int(seed)
        self.mode = mode
        self._rule_errors = 0
        self._invalid = 0
        self._budget: SearchBudget | None = None
        self._max_depth = 0
        self.last_stats: list = []

    # ------------------------------------------------------------------ public
    def decide(self, ctx, semantics=None, max_iterations: int | None = None,
               deadline_ms: float | None = None, belief=None,
               mode: str | None = None) -> SearchResult:
        started = perf_counter()
        if ctx.world is None or ctx.observation is None or ctx.actor is None:
            raise EngineError(ErrorCode.INTERNAL_ERROR,
                              'ISMCTS requires a world, an observation and an actor',
                              path='ismcts.decide')
        if mode is not None:
            self.mode = mode
        root_semantics = _unique_semantics(
            list(semantics) if semantics is not None else ctx.legal_semantics())
        if not root_semantics:
            return SearchResult(status=STATUS_NO_ACTION,
                                elapsedMs=self._elapsed(started))

        if len(root_semantics) == 1:
            return self._forced(ctx, root_semantics[0], started)

        settings = self.config['search']
        risk = self.config['risk']
        budget_ms = (float(deadline_ms) if deadline_ms is not None
                     else float(self.config['runtime']['normalBudgetMs']))
        # Anytime：先建立已验证的合法基线动作，再在剩余预算内不断改进。
        budget = SearchBudget(budget_ms)
        self._budget = budget
        deadline = budget.work_deadline
        iterations_limit = int(max_iterations) if max_iterations is not None \
            else DEFAULT_MAX_ITERATIONS
        self._rule_errors = 0
        self._invalid = 0
        self._max_depth = 0

        belief = belief or sample_belief(ctx.world, ctx.actor, self.config,
                                         seed=self.seed, count=ctx.particleCount)
        handles = materialize_all(self.adapter, ctx.world, ctx.observation, belief)
        weights = [max(float(particle.get('weight', 0.0)), 0.0)
                   for particle in belief.particles]
        if not weights or sum(weights) <= 0:
            weights = [1.0 / len(handles)] * len(handles)

        root_team = team_name(ctx.observation.get('teamId'))
        key = information_set_key(ctx.observation, ctx.actor, root_semantics,
                                  rule_version=self.adapter.rule_version)
        tree = InformationSetTree(key)
        root = tree.create_root(ctx.actor, root_team,
                                ctx.observation.get('observationHash') or '')
        scores = prior_scores(ctx.observation, root_semantics)
        priors = prior_weights(scores)
        ordered = sorted(root_semantics,
                         key=lambda item: (-priors[item.semanticId], item.semanticId))
        root.ensure_actions(ordered, priors)
        # Anytime 基线：先得到一个已通过规则引擎验证的合法动作。
        baseline_semantic, baseline_action = self._baseline(ctx, ordered)

        samples: dict[str, list[float]] = {item.semanticId: []
                                           for item in root_semantics}
        iterations = 0
        while iterations < iterations_limit and budget.can_start_next():
            iteration_started = perf_counter()
            index = self._sample_index(weights,
                                       iteration_rng(self.seed, iterations, 'particle'))
            clone_started = perf_counter()
            world = self.adapter.clone_world(handles[index])
            if self._budget is not None:
                self._budget.tick('clone', clone_started)
            path: list[tuple[ISMCTSNode, ISMCTSActionEdge]] = []
            value, valid = self._simulate(world, tree, root, root_team, path,
                                          deadline)
            iterations += 1
            budget.record_iteration((perf_counter() - iteration_started) * 1000.0)
            self._max_depth = max(self._max_depth, len(path))
            if valid and path:
                backup_started = perf_counter()
                backup(path, value)
                if self._budget is not None:
                    self._budget.tick('backup', backup_started)
                samples[path[0][1].semanticId].append(value)

        stats = [RootActionStat(semantic=item,
                                visits=root.edge(item.semanticId).visits,
                                totalValue=root.edge(item.semanticId).totalValue,
                                samples=samples[item.semanticId])
                 for item in root_semantics]
        self.last_stats = stats
        searched = [stat for stat in stats if stat.visits > 0]
        if not searched:
            return self._prior_pick(ctx, started, iterations, tree, stats,
                                    priors, budget, baseline=(baseline_semantic,
                                                              baseline_action))
        risk_weight = float(risk['riskWeight'])
        cvar_alpha = float(risk['cvarAlpha'])

        searched.sort(key=lambda stat: (-stat.robust_value(risk_weight, cvar_alpha),
                                        -stat.meanValue, -stat.visits,
                                        stat.semantic.semanticId))
        best = searched[0]
        action = self.adapter.resolve_action(ctx.world, ctx.actor, best.semantic)
        if action is None:
            return self._fallback(ctx, started, iterations, tree,
                                  reason='ROOT_ACTION_RULE_INVALID', stats=stats,
                                  baseline=(baseline_semantic, baseline_action))
        root_actions = [stat.to_dict(risk_weight, cvar_alpha) for stat in stats]
        diagnostics = {
            'algorithm': settings.get('algorithm'),
            'selectionMode': self.mode,
            'particleCount': len(belief.particles),
            'ess': getattr(belief, 'ess', 0.0),
            'beliefVersion': getattr(belief, 'beliefVersion', None),
            'undersampled': bool(getattr(belief, 'diagnostics', {}).get('undersampled')),
            'ruleErrors': self._rule_errors,
            'invalidIterations': self._invalid,
            'treeNodes': tree.size(),
            'searchDepth': self._max_depth,
            'rootVisits': root.visitCount,
            'rootActionCount': len(stats),
            'searchedRootActions': len(searched),
            'unvisitedRootActions': sum(1 for stat in stats if stat.visits == 0),
            'riskWeight': risk_weight,
            'cvarAlpha': cvar_alpha,
            'seed': self.seed,
            'iterationLimit': iterations_limit,
            'budgetMs': budget_ms,
            'budget': budget.to_dict(),
            'baselineSemanticId': None if baseline_semantic is None
            else baseline_semantic.semanticId,
            'cutOff': budget.cut_off_reason is not None,
        }
        return SearchResult(status=STATUS_SEARCHED,
                            semantic=best.semantic,
                            action=action,
                            value=best.robust_value(risk_weight, cvar_alpha),
                            iterations=iterations,
                            nodes=tree.size(),
                            elapsedMs=self._elapsed(started),
                            rootActions=root_actions,
                            diagnostics=diagnostics)

    def _baseline(self, ctx, ordered: list) -> tuple:
        """按先验顺序找到第一个能被规则引擎解析（即已验证合法）的动作。"""
        for semantic in ordered:
            action = self.adapter.resolve_action(ctx.world, ctx.actor, semantic)
            if action is not None:
                return semantic, action
        return None, None

    # ------------------------------------------------------------------ simulate
    def _simulate(self, world, tree: InformationSetTree, root: ISMCTSNode,
                  root_team, path: list, deadline: float) -> tuple[float, bool]:
        settings = self.config['search']
        decisions = 0
        forced_run = 0
        while True:
            if self.adapter.is_terminal(world):
                return self.adapter.terminal_result(world, root_team), True
            if perf_counter() >= deadline:
                return self._leaf(world, root_team), True
            transition_started = perf_counter()
            decider, pairs = self._decide(world)
            if self._budget is not None:
                self._budget.tick('decide', transition_started)
            if decider is None or not pairs:
                self._record_transition(transition_started)
                return self._leaf(world, root_team), True
            pairs = _unique_pairs(pairs)
            if not path:
                if decider != root.actorId:
                    self._invalid += 1
                    self._record_transition(transition_started)
                    return self._leaf(world, root_team), False
                node = root
            else:
                observation = self.adapter.observe(world, decider)
                key = information_set_key(observation, decider,
                                          [item[0] for item in pairs],
                                          rule_version=self.adapter.rule_version)
                node = tree.get(key)
                if node is None:
                    node = self._expand(tree, key, observation, decider, pairs)
                else:
                    self._widen(node, observation, pairs)
            edge = select_edge(node, root_team, self.config, self.mode)
            if edge is None:
                self._record_transition(transition_started)
                return self._leaf(world, root_team), True
            concrete = next((action for semantic, action in pairs
                             if semantic.semanticId == edge.semanticId), None)
            if concrete is None:
                self._invalid += 1
                self._record_transition(transition_started)
                return self._leaf(world, root_team), False
            try:
                exec_started = perf_counter()
                execute_concrete(world, concrete)
                if self._budget is not None:
                    self._budget.tick('transition', exec_started)
            except Exception:
                self._rule_errors += 1
                self._record_transition(transition_started)
                return self._leaf(world, root_team), False
            self._record_transition(transition_started)
            path.append((node, edge))
            decisions += 1
            forced_run = forced_run + 1 if len(pairs) == 1 else 0
            if (decisions >= int(settings['maxDecisionDepth'])
                    or forced_run >= int(settings['maxForcedTransitions'])):
                return self._rollout(world, root_team, deadline), True

    def _record_transition(self, started: float) -> None:
        if self._budget is not None:
            self._budget.record_transition((perf_counter() - started) * 1000.0)

    def _rollout(self, world, root_team, deadline: float) -> float:
        started = perf_counter()
        try:
            return self._rollout_inner(world, root_team, deadline)
        finally:
            if self._budget is not None:
                self._budget.tick('rollout', started)

    def _rollout_inner(self, world, root_team, deadline: float) -> float:
        horizon = int(self.config['search']['rolloutHorizon'])
        for _ in range(horizon):
            if self.adapter.is_terminal(world):
                return self.adapter.terminal_result(world, root_team)
            if perf_counter() >= deadline:
                break
            decider, pairs = self._decide(world)
            if decider is None or not pairs:
                break
            action = self._rollout_action(world, decider, pairs)
            try:
                execute_concrete(world, action)
            except Exception:
                self._rule_errors += 1
                break
        if self.adapter.is_terminal(world):
            return self.adapter.terminal_result(world, root_team)
        return self._leaf(world, root_team)

    def _rollout_action(self, world, decider: str, pairs: list) -> dict:
        """快速启发式策略：按同一套动作特征先验贪心出牌，不递归搜索。

        终局仍只返回 ±1；Rollout 内的启发式只用于走到终局或视野边界，
        不叠加到终局奖励上。
        """
        pairs = _unique_pairs(pairs)
        if len(pairs) == 1:
            return pairs[0][1]
        observation = self.adapter.observe(world, decider)
        ordered = self._ordered(observation, pairs)
        if not ordered:
            return pairs[0][1]
        best_id = ordered[0][0].semanticId
        return next(action for semantic, action in pairs
                    if semantic.semanticId == best_id)

    # ------------------------------------------------------------------ nodes
    def _expand(self, tree: InformationSetTree, key: str, observation: dict,
                decider: str, pairs: list) -> ISMCTSNode:
        node = tree.create(key, decider, team_name(observation.get('teamId')),
                           observation.get('observationHash') or '')
        limit = self._expansion_limit(node.visitCount)
        for semantic, prior in self._ordered(observation, pairs):
            if len(node.actions) >= limit:
                break
            node.add_action(semantic, prior)
        return node

    def _widen(self, node: ISMCTSNode, observation: dict, pairs: list) -> None:
        """渐进扩展：只按 K(N) 放开动作，N 增大后才补入低先验动作。"""
        if len(node.actions) >= len(pairs):
            return
        limit = self._expansion_limit(node.visitCount)
        if len(node.actions) >= limit:
            return
        for semantic, prior in self._ordered(observation, pairs):
            if len(node.actions) >= limit:
                break
            if node.edge(semantic.semanticId) is None:
                node.add_action(semantic, prior)

    def _ordered(self, observation: dict, pairs: list) -> list[tuple]:
        semantics = _unique_semantics([item[0] for item in pairs])
        priors = prior_weights(prior_scores(observation, semantics))
        ordered = sorted(semantics,
                         key=lambda item: (-priors[item.semanticId], item.semanticId))
        return [(semantic, priors[semantic.semanticId]) for semantic in ordered]

    def _expansion_limit(self, visits: int) -> int:
        settings = self.config['search']
        k = float(settings['progressiveWideningK'])
        alpha = float(settings['progressiveWideningAlpha'])
        return max(2, int(math.ceil(k * (max(visits, 0) ** alpha))))

    # ------------------------------------------------------------------ helpers
    def _decide(self, world) -> tuple[str | None, list]:
        """按模拟器顺序选决策者：座次中第一个有合法动作的存活玩家。"""
        if self.adapter.is_terminal(world):
            return None, []
        for pid in world.seat_order:
            if not world.players[pid].alive:
                continue
            pairs = self.adapter.legal_pairs(world, pid)
            if pairs:
                return pid, pairs
        return None, []

    def _leaf(self, world, root_team) -> float:
        started = perf_counter()
        try:
            return evaluate_world(world, root_team, self.config)
        finally:
            if self._budget is not None:
                self._budget.tick('leaf', started)

    @staticmethod
    def _sample_index(weights: list[float], rng) -> int:
        roll = rng.random() * sum(weights)
        total = 0.0
        for index, weight in enumerate(weights):
            total += weight
            if roll < total:
                return index
        return len(weights) - 1

    def _forced(self, ctx, semantic: ActionSemantic, started: float) -> SearchResult:
        action = self.adapter.resolve_action(ctx.world, ctx.actor, semantic)
        if action is None:
            return self._fallback(ctx, started, 0, None, reason='FORCED_RULE_INVALID',
                                  stats=[])
        return SearchResult(status=STATUS_FORCED, semantic=semantic, action=action,
                            value=self._leaf(ctx.world, team_name(
                                ctx.observation.get('teamId'))),
                            iterations=0, nodes=0,
                            elapsedMs=self._elapsed(started),
                            rootActions=[], diagnostics={'reason': 'ONLY_ONE_LEGAL_ACTION'})

    def _prior_pick(self, ctx, started: float, iterations: int, tree,
                    stats: list, priors: dict, budget: SearchBudget,
                    baseline: tuple | None = None) -> SearchResult:
        """没有一次有效迭代时的 anytime 结果：取先验最高且当前合法的动作。

        先验与搜索内节点的动作排序使用同一套特征（W15 priors），因此预算只够
        建树时仍然给出与搜索口径一致的动作，而不是规则无关的回退。
        """
        ordered = sorted(stats,
                         key=lambda stat: (-priors.get(stat.semantic.semanticId, 0.0),
                                           stat.semantic.semanticId))
        baseline_semantic, baseline_action = baseline or (None, None)
        for stat in ordered:
            action = self.adapter.resolve_action(ctx.world, ctx.actor, stat.semantic)
            if action is None:
                continue
            return SearchResult(status=STATUS_PRIOR, semantic=stat.semantic,
                                action=action,
                                value=self._leaf(ctx.world, team_name(
                                    ctx.observation.get('teamId'))),
                                iterations=iterations,
                                nodes=tree.size() if tree is not None else 0,
                                elapsedMs=self._elapsed(started),
                                rootActions=[],
                                diagnostics={'reason': 'NO_COMPLETED_ITERATION',
                                             'budgetMs': budget.budget_ms,
                                             'budget': budget.to_dict(),
                                             'baselineSemanticId': None
                                             if baseline_semantic is None
                                             else baseline_semantic.semanticId,
                                             'cutOff': budget.cut_off_reason is not None,
                                             'cutOffReason': budget.cut_off_reason,
                                             'ruleErrors': self._rule_errors,
                                             'invalidIterations': self._invalid,
                                             'rootVisits': 0,
                                             'rootActionCount': len(stats),
                                             'searchedRootActions': 0,
                                             'seed': self.seed})
        if baseline_action is not None:
            return SearchResult(status=STATUS_PRIOR, semantic=baseline_semantic,
                                action=baseline_action,
                                value=self._leaf(ctx.world, team_name(
                                    ctx.observation.get('teamId'))),
                                iterations=iterations,
                                nodes=tree.size() if tree is not None else 0,
                                elapsedMs=self._elapsed(started),
                                rootActions=[],
                                diagnostics={'reason': 'BASELINE_ONLY',
                                             'budgetMs': budget.budget_ms,
                                             'budget': budget.to_dict(),
                                             'baselineSemanticId':
                                                 baseline_semantic.semanticId,
                                             'cutOff': budget.cut_off_reason is not None,
                                             'cutOffReason': budget.cut_off_reason,
                                             'ruleErrors': self._rule_errors,
                                             'invalidIterations': self._invalid,
                                             'rootVisits': 0,
                                             'rootActionCount': len(stats),
                                             'searchedRootActions': 0,
                                             'seed': self.seed})
        return self._fallback(ctx, started, iterations, tree,
                              reason='NO_VALID_ITERATION', stats=stats)

    def _fallback(self, ctx, started: float, iterations: int, tree,
                  reason: str, stats: list,
                  baseline: tuple | None = None) -> SearchResult:
        baseline_action = (baseline or (None, None))[1]
        action, info = choose_fallback(ctx.world, ctx.actor, self.adapter,
                                       ctx=ctx, baseline=baseline_action)
        diagnostics = {
            'reason': reason,
            'fallbackSource': info.get('source'),
            'fallbackError': info.get('error'),
            'ruleErrors': self._rule_errors,
            'invalidIterations': self._invalid,
            'treeNodes': 0 if tree is None else tree.size(),
            'rootActionCount': len(stats),
            'searchedRootActions': 0,
            'budget': None if self._budget is None else self._budget.to_dict(),
            'seed': self.seed,
        }
        return SearchResult(status=STATUS_FALLBACK if action is not None
                            else STATUS_NO_ACTION,
                            semantic=None, action=action,
                            value=self._leaf(ctx.world, team_name(
                                ctx.observation.get('teamId'))),
                            iterations=iterations,
                            nodes=0 if tree is None else tree.size(),
                            elapsedMs=self._elapsed(started),
                            fallbackUsed=action is not None,
                            rootActions=[stat.to_dict(
                                float(self.config['risk']['riskWeight']),
                                float(self.config['risk']['cvarAlpha']))
                                for stat in stats],
                            diagnostics=diagnostics)

    @staticmethod
    def _elapsed(started: float) -> float:
        return round((perf_counter() - started) * 1000.0, 3)
