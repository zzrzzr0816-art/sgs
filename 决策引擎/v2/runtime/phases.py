"""W16 各阶段接入：把 W12 HTN、W13 战术查询与 W15 ISMCTS 组合成统一决策管线。

阶段划分只使用观察与合法动作，不读取任何隐藏信息：

- `DRAFT`：没有世界的选将；T01 给出阵容，其它阶段不参与。
- `MULLIGAN`：起手三选一窗口；T02 按开放度/需求/曲线打分。
- `TURN_START` / `DRAW`：回合开启与摸牌；T03 / T04。
- `PLAY`：出牌阶段；ISMCTS 搜索全部合法动作，少于 2 次完整迭代时退回 HTN。
- `PINDIAN`：拼点提交；`analyze_pindian` 对每张提交牌精确估值。
- `RESPONSE`：响应窗口；`response_chain` 精确枚举响应与放弃。
- `RESCUE`：濒死救援；`analyze_rescue` 比较救人价值与不救价值。
- `DISCARD` / `END`：弃牌与结束；T11。
- `CHOICE`：技能/牌的结算子选择；T10 按保留价值最小的合法选项。

预算来自 `runtime` 段：`PLAY` 且候选多于 2 个时使用 `complexBudgetMs`，
其余阶段使用 `normalBudgetMs`。战术查询的 `tactical.maxMs` 会被压到不超过
当前阶段预算，保证单次决策不会跨阶段累积超时。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from ..evaluation.base_utility import evaluate_world
from ..htn import TaskContext, TaskRegistry, TaskStatus, default_registry
from ..search import ISMCTSSearch
from ..tactical import (
    SolveStatus,
    TacticalSolver,
    analyze_pindian,
    analyze_rescue,
    response_chain,
)
from .fallback_policy import choose_fallback

PHASE_NONE = 'NONE'
PHASE_DRAFT = 'DRAFT'
PHASE_MULLIGAN = 'MULLIGAN'
PHASE_TURN_START = 'TURN_START'
PHASE_DRAW = 'DRAW'
PHASE_PLAY = 'PLAY'
PHASE_PINDIAN = 'PINDIAN'
PHASE_RESPONSE = 'RESPONSE'
PHASE_RESCUE = 'RESCUE'
PHASE_DISCARD = 'DISCARD'
PHASE_END = 'END'
PHASE_CHOICE = 'CHOICE'
PHASE_OTHER = 'OTHER'

METHOD_NONE = 'NO_ACTION'
METHOD_FORCED = 'FORCED'
METHOD_DRAFT = 'DRAFT_SCORE'
METHOD_HTN = 'HTN'
METHOD_SEARCH = 'SEARCH'
METHOD_TACTICAL = 'TACTICAL'
METHOD_FALLBACK = 'FALLBACK'

OPENING_OPERATIONS = frozenset({'choose_opening', 'mulligan', 'opening_choice'})
PINDIAN_CONTEXT = 'pindian'
# 拼点提交的两种来源：极系列 `contest_commit` 窗口与卡牌 `pindian` 选择窗口。
PINDIAN_KINDS = frozenset({'contest_commit', 'pindian_commit', 'pindian_submit'})
PINDIAN_OPERATIONS = frozenset({'PINDIAN_SUBMIT', 'pindian_submit',
                                'contest_commit'})
END_KINDS = frozenset({'END_TURN', 'ADVANCE_PHASE', 'START_TURN', 'START_MATCH'})
# 搜索至少完成 2 次迭代、且至少覆盖 2 个根动作，才认为产生了比较；
# 否则退回 HTN 的净价值排序（唯一样本无法与未访问动作比较）。
MIN_SEARCH_ITERATIONS = 2
# 搜索只有在覆盖了足够多的根动作时才允许覆盖 HTN：2 次迭代只能比较 2 个
# 根动作，出牌阶段通常有 10+ 个合法动作，此时“最优”取决于动作枚举顺序，
# 会让引擎反复装备/发动低价值动作而完全看不到攻击牌。
MIN_SEARCH_ROOT_ACTIONS = 4
# 有敌人进入这个体力区间时，出牌阶段先跑强制胜利线检测。
KILL_LINE_HP = 2


@dataclass
class PhaseDecision:
    phase: str
    method: str
    action: dict | None = None
    semanticId: str | None = None
    value: float = 0.0
    taskId: str | None = None
    pick: str | None = None
    search: dict | None = None
    tactical: dict | None = None
    diagnostics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            'phase': self.phase,
            'method': self.method,
            'semanticId': self.semanticId,
            'value': self.value,
            'taskId': self.taskId,
            'pick': self.pick,
            'search': self.search,
            'tactical': self.tactical,
            'diagnostics': dict(self.diagnostics),
        }


def _pending(world):
    pending = getattr(world, '_agent_pending', None)
    return pending if isinstance(pending, dict) and pending else None


def pending_context(pending: dict) -> dict:
    frames = pending.get('frames') or {}
    frame = frames.get(pending.get('owner')) or {}
    context = frame.get('choice_context')
    return context if isinstance(context, dict) else {}


def classify(ctx: TaskContext, semantics: list) -> str:
    """按观察与合法动作判定阶段。"""
    if ctx.world is None:
        return PHASE_DRAFT
    if _pending(ctx.world) is not None:
        pending = _pending(ctx.world)
        if pending.get('kind') in PINDIAN_KINDS \
                or pending_context(pending).get('context') == PINDIAN_CONTEXT:
            return PHASE_PINDIAN
        return PHASE_CHOICE
    if any(semantic.operation in OPENING_OPERATIONS for semantic in semantics):
        return PHASE_MULLIGAN
    if any(semantic.operation in PINDIAN_OPERATIONS for semantic in semantics):
        return PHASE_PINDIAN
    kinds = {semantic.kind for semantic in semantics}
    if 'RESCUE' in kinds:
        return PHASE_RESCUE
    if 'RESPOND' in kinds:
        return PHASE_RESPONSE
    phase = (ctx.observation or {}).get('phase')
    if phase == 'PLAY':
        return PHASE_PLAY
    if phase in ('PREPARE', 'JUDGE'):
        return PHASE_TURN_START
    if phase == 'DRAW':
        return PHASE_DRAW
    if phase == 'DISCARD' or 'DISCARD' in kinds:
        return PHASE_DISCARD
    if kinds <= END_KINDS:
        return PHASE_END
    return PHASE_OTHER


class PhasePipeline:
    """把阶段判定、战术查询、搜索与 HTN 组合成一次决策。"""

    def __init__(self, adapter, config: dict, seed: int = 0,
                 particle_count: int | None = None, skill_catalog=None,
                 registry: TaskRegistry | None = None,
                 max_iterations: int | None = None):
        self.adapter = adapter
        self.config = config
        self.seed = int(seed)
        self.particle_count = particle_count
        self.skill_catalog = skill_catalog
        self.registry = registry or default_registry()
        self.max_iterations = max_iterations

    # ------------------------------------------------------------------ public
    def decide(self, ctx: TaskContext) -> PhaseDecision:
        if ctx.world is None:
            return self.draft(ctx)
        semantics = ctx.legal_semantics()
        if not semantics:
            return PhaseDecision(phase=PHASE_NONE, method=METHOD_NONE)
        phase = classify(ctx, semantics)
        if len(semantics) == 1:
            semantic = semantics[0]
            action = ctx.resolve(semantic)
            if action is not None:
                return PhaseDecision(phase=phase, method=METHOD_FORCED,
                                     action=action,
                                     semanticId=semantic.semanticId,
                                     value=self._leaf(ctx),
                                     diagnostics={'legalActionCount': 1})
        handler = {
            PHASE_PINDIAN: self._pindian,
            PHASE_RESPONSE: self._response,
            PHASE_RESCUE: self._rescue,
            PHASE_PLAY: self._play,
        }.get(phase)
        if handler is not None:
            decision = handler(ctx, phase, semantics)
            if decision is not None:
                return decision
        decision = self._htn(ctx, phase, semantics)
        if decision is not None:
            return decision
        return self.fallback(ctx, phase)

    def draft(self, ctx: TaskContext) -> PhaseDecision:
        result = self.registry.run('T01', ctx)
        pick = result.diagnostics.get('lineup') \
            if result.status is TaskStatus.SUCCESS else None
        return PhaseDecision(phase=PHASE_DRAFT, method=METHOD_DRAFT,
                             taskId='T01', pick=pick,
                             value=result.estimatedValue,
                             diagnostics={'status': result.status.value,
                                          'failureReason': result.failureReason,
                                          'blockedReason': result.blockedReason,
                                          'ranking': result.diagnostics.get('ranking'),
                                          'winRate': result.diagnostics.get('winRate'),
                                          'simulations': result.diagnostics.get('simulations')})

    # ------------------------------------------------------------------ phases
    def _play(self, ctx: TaskContext, phase: str,
              semantics: list) -> PhaseDecision | None:
        kill = self._kill_line(ctx, phase, semantics)
        if kill is not None:
            return kill
        budget = self._budget(phase, semantics)
        # 迭代上限优先取构造参数（测试/回放固定值），否则取配置的硬上限；
        # deadline 只作安全上限，两者取先到者，保证固定种子结果可复现。
        iteration_limit = self.max_iterations if self.max_iterations is not None \
            else int(self.config['search']['iterationLimit'])
        search = ISMCTSSearch(self.adapter, self.config, seed=ctx.seed)
        result = search.decide(ctx, semantics=semantics, deadline_ms=budget,
                               max_iterations=iteration_limit)
        if result.action is None:
            return None
        visited, root_total = self._search_coverage(result, semantics)
        # 搜索只在真正产生了“动作之间”的比较时才可作为最终依据：
        # 迭代不足或根动作覆盖不足时，唯一的样本无法与未访问动作比较，
        # 直接采纳会把“第一个被展开的动作”当成最优动作。
        if result.iterations < MIN_SEARCH_ITERATIONS \
                or visited < min(MIN_SEARCH_ROOT_ACTIONS, root_total):
            fallback = self._htn(ctx, phase, semantics)
            rejected = {
                'iterations': result.iterations,
                'visitedRootActions': visited,
                'rootActionCount': root_total,
                'requiredIterations': MIN_SEARCH_ITERATIONS,
                'requiredRootActions': min(MIN_SEARCH_ROOT_ACTIONS, root_total),
                'reason': 'INSUFFICIENT_ITERATIONS'
                if result.iterations < MIN_SEARCH_ITERATIONS
                else 'INSUFFICIENT_ROOT_COVERAGE',
            }
            if fallback is not None:
                fallback.search = result.to_dict()
                fallback.diagnostics['searchBelowThreshold'] = result.iterations
                fallback.diagnostics['searchRootCoverage'] = visited
                fallback.diagnostics['searchRejected'] = rejected
                return fallback
            end = next((semantic for semantic in semantics
                        if semantic.kind == 'END_PLAY_PHASE'), None)
            if end is not None and ctx.resolve(end) is not None:
                return PhaseDecision(phase=phase, method=METHOD_HTN,
                                     action=ctx.resolve(end),
                                     semanticId=end.semanticId,
                                     value=self._leaf(ctx), taskId='T11',
                                     search=result.to_dict(),
                                     diagnostics={
                                         'reason': 'NO_PROFITABLE_ACTION',
                                         'searchBelowThreshold': result.iterations,
                                         'searchRootCoverage': visited,
                                         'searchRejected': rejected})
            return None
        samples = {stat.semantic.semanticId: list(stat.samples)
                   for stat in search.last_stats if stat.samples}
        return PhaseDecision(phase=phase, method=METHOD_SEARCH,
                             action=result.action,
                             semanticId=None if result.semantic is None
                             else result.semantic.semanticId,
                             value=result.value, search=result.to_dict(),
                             diagnostics={'budgetMs': budget,
                                          'rootSamples': samples})

    def _kill_line(self, ctx: TaskContext, phase: str,
                   semantics: list) -> PhaseDecision | None:
        """出牌阶段先做终局检测：能直接打死的强制胜利线优先于搜索/HTN。

        搜索在 1 点体力的敌人身上经常因为样本噪声选 END_PLAY_PHASE（把
        “出杀”看成单纯掉一张牌），从而错过已经到手的胜局。
        """
        enemies = ctx.enemies()
        if not any(int(ctx.public_player(pid).get('hp') or 0) <= KILL_LINE_HP
                   for pid in enemies):
            return None
        from ..tactical import TacticalSolver, kill_lines

        solver = TacticalSolver(self.adapter, self.config)
        result = kill_lines(solver, ctx)
        diagnostics = result.diagnostics or {}
        if not diagnostics.get('lethal') or result.rootAction is None:
            return None
        semantic_id = result.rootAction.get('semanticId')
        semantic = next((item for item in semantics
                         if item.semanticId == semantic_id), None)
        if semantic is None:
            return None
        action = ctx.resolve(semantic)
        if action is None:
            return None
        return PhaseDecision(phase=phase, method=METHOD_TACTICAL,
                             action=action, semanticId=semantic.semanticId,
                             value=result.value,
                             diagnostics={'reason': 'FORCED_WIN',
                                          'killLine': diagnostics})

    @staticmethod
    def _search_coverage(result, semantics: list) -> tuple[int, int]:
        """搜索真正给出样本的根动作数与去重后的根动作总数。

        `semantics` 可能含大量同 semanticId 的目标变体，而搜索内部按
        semanticId 去重；用两者的差集会把覆盖数算大，导致 2 次迭代就
        被当成“覆盖过半”而压过 HTN。
        """
        diagnostics = result.diagnostics or {}
        total = int(diagnostics.get('rootActionCount') or len(semantics))
        searched = diagnostics.get('searchedRootActions')
        visited = total if searched is None else int(searched)
        return max(0, min(visited, total)), max(0, total)

    def _pindian(self, ctx: TaskContext, phase: str,
                 semantics: list) -> PhaseDecision | None:
        result = self._tactical(ctx, analyze_pindian)
        return self._from_tactical(ctx, phase, result)

    def _response(self, ctx: TaskContext, phase: str,
                  semantics: list) -> PhaseDecision | None:
        result = self._tactical(ctx, response_chain)
        return self._from_tactical(ctx, phase, result)

    def _rescue(self, ctx: TaskContext, phase: str,
                semantics: list) -> PhaseDecision | None:
        result = self._tactical(ctx, analyze_rescue)
        return self._from_tactical(ctx, phase, result)

    # ------------------------------------------------------------------ helpers
    def _budget(self, phase: str, semantics: list) -> float:
        runtime = self.config['runtime']
        complex_budget = float(runtime['complexBudgetMs'])
        normal_budget = float(runtime['normalBudgetMs'])
        return complex_budget if (phase == PHASE_PLAY and len(semantics) > 2) \
            else normal_budget

    def _tactical(self, ctx: TaskContext, query):
        budget = self._budget(PHASE_RESPONSE, ctx.legal_semantics())
        config = self.config
        if float(config['tactical']['maxMs']) > budget:
            config = copy.deepcopy(config)
            config['tactical'] = dict(config['tactical'], maxMs=budget)
        solver = TacticalSolver(self.adapter, config)
        return query(solver, ctx)

    def _from_tactical(self, ctx: TaskContext, phase: str,
                       result) -> PhaseDecision | None:
        if result.status in (SolveStatus.BLOCKED, SolveStatus.NO_LINE):
            return None
        root = result.rootAction
        if not root:
            return None
        semantic = ctx.semantic(root.get('semanticId'))
        if semantic is None:
            return None
        action = ctx.resolve(semantic)
        if action is None:
            return None
        return PhaseDecision(phase=phase, method=METHOD_TACTICAL,
                             action=action, semanticId=semantic.semanticId,
                             value=result.value, tactical=result.to_dict(),
                             diagnostics={'objective': result.objective,
                                          'proof': result.proof})

    def _htn(self, ctx: TaskContext, phase: str,
             semantics: list) -> PhaseDecision | None:
        task_id = {
            PHASE_MULLIGAN: 'T02',
            PHASE_TURN_START: 'T03',
            PHASE_DRAW: 'T04',
            PHASE_DISCARD: 'T11',
            PHASE_END: 'T11',
            PHASE_CHOICE: 'T10',
            PHASE_RESPONSE: 'T09',
            PHASE_RESCUE: 'T09',
            PHASE_PINDIAN: 'T10',
        }.get(phase)
        if task_id is not None:
            decision = self._run_task(ctx, phase, task_id)
            if decision is not None:
                return decision
        # 出牌阶段可能同时有多个任务适用（技能/攻击/摸牌/控制/装备）。
        # 允许空计划的任务表示“本任务选择不出手”，不能让它的空计划
        # 终止整轮规划；这里按优先级依次规划，取估计价值最高的计划。
        best = None
        best_value = None
        deadline_ms = float(self.config['runtime']['complexBudgetMs'])
        started = ctx.elapsed_ms
        # 诊断：记录本次规划的全部候选（含被判定为不可用的任务）。
        # 这里只收集上面这次遍历已经算出的结果，不重新评分、不改变遍历顺序。
        observed: list[dict] = []
        for task in self.registry.applicable(ctx):
            if best is not None and ctx.elapsed_ms - started > deadline_ms:
                break
            decision = self._run_task(ctx, phase, task.taskId, observed=observed)
            if decision is None:
                continue
            if best_value is None or decision.value > best_value:
                best, best_value = decision, decision.value
        if best is not None and observed:
            best.diagnostics = dict(best.diagnostics or {})
            best.diagnostics['htnCandidates'] = list(observed)
            best.diagnostics['htnRanking'] = [
                {'taskId': row['taskId'], 'value': row['value']}
                for row in sorted(observed,
                                  key=lambda item: -(item['value'] or 0.0))
                if row.get('value') is not None]
        return best

    def _run_task(self, ctx: TaskContext, phase: str, task_id: str,
                  observed: list | None = None) -> PhaseDecision | None:
        result = self.registry.run(task_id, ctx)
        if result.status is not TaskStatus.SUCCESS or not result.plan:
            if observed is not None:
                observed.append({'taskId': task_id,
                                 'status': result.status.value,
                                 'value': None, 'semanticId': None,
                                 'failureReason': result.failureReason})
            return None
        intent = result.plan[0]
        semantic = ctx.semantic(intent.semanticId)
        if semantic is None:
            if observed is not None:
                observed.append({'taskId': task_id, 'status': 'UNRESOLVED',
                                 'value': result.estimatedValue,
                                 'semanticId': intent.semanticId,
                                 'failureReason': 'SEMANTIC_MISSING'})
            return None
        action = ctx.resolve(semantic)
        if action is None:
            if observed is not None:
                observed.append({'taskId': task_id, 'status': 'UNRESOLVED',
                                 'value': result.estimatedValue,
                                 'semanticId': semantic.semanticId,
                                 'failureReason': 'ACTION_MISSING'})
            return None
        if observed is not None:
            observed.append({'taskId': task_id, 'status': result.status.value,
                             'value': result.estimatedValue,
                             'semanticId': semantic.semanticId,
                             'failureReason': None})
        return PhaseDecision(phase=phase, method=METHOD_HTN, action=action,
                             semanticId=semantic.semanticId,
                             value=result.estimatedValue, taskId=task_id,
                             diagnostics={'steps': list(result.steps),
                                          'reason': intent.reason,
                                          'taskDiagnostics': result.diagnostics})

    def fallback(self, ctx: TaskContext, phase: str) -> PhaseDecision:
        action, info = choose_fallback(ctx.world, ctx.actor, self.adapter, ctx=ctx)
        return PhaseDecision(phase=phase, method=METHOD_FALLBACK,
                             action=action, value=self._leaf(ctx),
                             diagnostics={'fallbackSource': info.get('source'),
                                          'fallbackPriority': info.get('priority'),
                                          'fallbackError': info.get('error')})

    @staticmethod
    def _leaf(ctx: TaskContext) -> float:
        return evaluate_world(ctx.world, ctx.team_ref, ctx.config)
