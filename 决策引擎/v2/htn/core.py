"""W12 HTN 核心：统一任务接口、任务上下文与注册表。

规范 11.1 要求每个任务具备：唯一 ID、前置条件、分解规则、子任务、终止条件、
失败条件、资源预算、优先级、合法动作校验、单元测试与集成测试。

本模块只提供机制，不包含任何具体任务决策；具体任务在 `tasks.py`。

信息边界：
- 任务只能通过 `TaskContext.observation` 与合法动作读取局面。
- 敌方手牌只能读取数量；牌名只能读取公开牌库组成减去已知牌后的多重集合。
- `world` 只用于模拟执行与叶节点评估，不作为隐藏牌面的信息来源。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from time import perf_counter
from typing import Any, Iterable

from ..belief.particle_materializer import materialize
from ..belief.particle_sampler import sample_belief
from ..evaluation.base_utility import evaluate_world, utility_potential
from ..evaluation.resource_marginal import compute_marginals
from ..runtime.execution import execute_concrete

HIDDEN_PLAYER_KEYS = frozenset({'hand', 'private_view', 'choice_context'})


def _continuation_key(action: dict):
    """结算窗口续行的确定性排序键：先少交牌，再按动作 ID 稳定。"""
    parameters = action.get('parameters') or {}
    materials = parameters.get('cards') or parameters.get('uids') or []
    if isinstance(materials, str):
        materials = [materials]
    return (len(materials), str(action.get('action_id') or ''),
            str(action.get('type') or ''))


class TaskStatus(str, Enum):
    SUCCESS = 'SUCCESS'
    FAILURE = 'FAILURE'
    RUNNING = 'RUNNING'
    BLOCKED = 'BLOCKED'


@dataclass(frozen=True)
class ActionIntent:
    """任务计划中的一步；semanticId 必须在当前合法动作集合内。"""

    semanticId: str
    kind: str
    cardIds: tuple[str, ...] = ()
    skillId: str | None = None
    optionId: str | None = None
    targetIds: tuple[str, ...] = ()
    reason: str = ''
    value: float | None = None

    @classmethod
    def from_semantic(cls, semantic, reason: str = '',
                      value: float | None = None) -> 'ActionIntent':
        return cls(semanticId=semantic.semanticId,
                   kind=semantic.kind,
                   cardIds=tuple(semantic.cardIds),
                   skillId=semantic.skillId,
                   optionId=semantic.optionId,
                   targetIds=tuple(semantic.targetIds),
                   reason=reason,
                   value=value)

    def to_dict(self) -> dict:
        return {
            'semanticId': self.semanticId,
            'kind': self.kind,
            'cardIds': list(self.cardIds),
            'skillId': self.skillId,
            'optionId': self.optionId,
            'targetIds': list(self.targetIds),
            'reason': self.reason,
            'value': self.value,
        }


@dataclass
class TaskResult:
    status: TaskStatus
    plan: list[ActionIntent] = field(default_factory=list)
    estimatedValue: float = 0.0
    failureReason: str | None = None
    blockedReason: str | None = None
    steps: list[str] = field(default_factory=list)
    diagnostics: dict = field(default_factory=dict)
    taskId: str | None = None

    def to_dict(self) -> dict:
        return {
            'taskId': self.taskId,
            'status': self.status.value,
            'plan': [intent.to_dict() for intent in self.plan],
            'estimatedValue': self.estimatedValue,
            'failureReason': self.failureReason,
            'blockedReason': self.blockedReason,
            'steps': list(self.steps),
            'diagnostics': dict(self.diagnostics),
        }


class TaskContext:
    """任务运行时视图；同时承担节点/时间预算。"""

    def __init__(self, adapter, world=None, actor: str | None = None,
                 observation: dict | None = None, config: dict | None = None,
                 skill_catalog=None, seed: int = 0,
                 particle_count: int | None = None,
                 roster: list[str] | None = None,
                 draft: dict | None = None):
        self.adapter = adapter
        self.world = world
        self.actor = actor
        self.observation = observation
        self.config = config
        self.skill_catalog = skill_catalog
        self.seed = seed
        self.particleCount = particle_count
        self.roster = list(roster) if roster is not None else None
        self.draft = dict(draft) if draft is not None else None
        self.nodeBudget = 0
        self.timeBudgetMs = 0.0
        self.nodes = 0
        self._started = perf_counter()
        self._semantics = None
        self._raw = None
        self._particle_views = None
        self._particle_tables = None
        self._name_map = None
        self.diagnostics: dict = {}

    # ---- 身份与局面 -------------------------------------------------
    @property
    def phase(self) -> str | None:
        if isinstance(self.observation, dict) and self.observation.get('phase'):
            return self.observation['phase']
        if self.world is not None:
            return self.adapter.current_phase(self.world)
        return None

    @property
    def root_team(self) -> str | None:
        if isinstance(self.observation, dict):
            return self.observation.get('teamId')
        return None

    def public_state(self) -> dict:
        return (self.observation or {}).get('publicState') or {}

    def identity(self) -> dict:
        return self.public_state().get('identity') or {}

    def public_player(self, player_id: str) -> dict:
        return (self.public_state().get('players') or {}).get(player_id) or {}

    def player_ids(self) -> list[str]:
        return sorted((self.public_state().get('players') or {}).keys())

    def team_of(self, player_id: str) -> int | None:
        team = self.public_player(player_id).get('team')
        return team if isinstance(team, int) else None

    @property
    def team_ref(self):
        """估值函数使用的队伍引用（优先 'A'/'B'，否则座位队号）。"""
        if self.root_team in ('A', 'B'):
            return self.root_team
        if self.actor is not None:
            return self.team_of(self.actor) or 0
        return 0

    def allies(self) -> list[str]:
        identity = self.identity()
        for key in ('living_teammates', 'teammates'):
            if key in identity:
                return list(identity[key])
        mine = self.team_of(self.actor) if self.actor else None
        return [pid for pid in self.player_ids()
                if pid != self.actor and self.team_of(pid) == mine]

    def enemies(self) -> list[str]:
        identity = self.identity()
        for key in ('living_enemies', 'enemies'):
            if key in identity:
                return list(identity[key])
        mine = self.team_of(self.actor) if self.actor else None
        return [pid for pid in self.player_ids() if self.team_of(pid) != mine]

    def hand_limit(self, player_id: str) -> int:
        if self.world is not None:
            return max(0, int(self.world.hand_limit(player_id)))
        return max(0, int(self.public_player(player_id).get('hp') or 0))

    def is_ally(self, player_id: str) -> bool:
        if player_id == self.actor:
            return True
        mine = self.team_of(self.actor) if self.actor else None
        return self.team_of(player_id) == mine

    # ---- 手牌与牌名 -------------------------------------------------
    def own_hand(self) -> list[dict]:
        private = (self.observation or {}).get('ownPrivateState') or {}
        return list(private.get('hand') or [])

    def ally_hand(self, player_id: str) -> list[dict] | None:
        private = (self.observation or {}).get('ownPrivateState') or {}
        hands = private.get('teammateHands') or {}
        return list(hands[player_id]) if player_id in hands else None

    def known_hand(self, player_id: str) -> list[dict] | None:
        if player_id == self.actor:
            return self.own_hand()
        if self.is_ally(player_id):
            return self.ally_hand(player_id)
        return None

    def hand_count(self, player_id: str) -> int:
        value = self.public_player(player_id).get('hand_count')
        return int(value) if isinstance(value, int) else 0

    def name_of(self, uid: str) -> str | None:
        """只对行动者已知的牌返回牌名。"""
        if self._name_map is None:
            mapping = {}
            for pid in [self.actor, *self.allies()]:
                for card in self.known_hand(pid) or []:
                    if isinstance(card, dict) and card.get('uid'):
                        mapping[card['uid']] = card.get('name')
            for pid in self.player_ids():
                for zone in ('equipment', 'judge'):
                    for card in self.public_player(pid).get(zone) or []:
                        if isinstance(card, dict) and card.get('uid'):
                            mapping.setdefault(card['uid'], card.get('name'))
            for card in ((self.observation or {}).get('deckConstraints') or {}) \
                    .get('discardPile') or []:
                if isinstance(card, dict) and card.get('uid'):
                    mapping.setdefault(card['uid'], card.get('name'))
            self._name_map = mapping
        return self._name_map.get(uid)

    def own_hand_names(self) -> list[str]:
        return [card.get('name') for card in self.own_hand() if card.get('name')]

    def public_hand_counts(self) -> dict[str, int]:
        return {pid: self.hand_count(pid) for pid in self.player_ids()}

    # ---- 合法动作 ---------------------------------------------------
    def raw_legal(self) -> list[dict]:
        if self._raw is None:
            self._raw = self.adapter.raw_actions(self.world, self.actor)
        return list(self._raw)

    def legal_semantics(self) -> list:
        if self._semantics is None:
            self._semantics = self.adapter.legal_actions(self.world, self.actor)
        return list(self._semantics)

    def semantics_by_kind(self, *kinds: str) -> list:
        wanted = set(kinds)
        return [semantic for semantic in self.legal_semantics()
                if semantic.kind in wanted]

    def suit_probability(self, *suits: str) -> float:
        """牌堆剩余牌中指定花色的比例（判定牌的逃脱/命中概率）。

        牌堆构成是公开的（张数固定、只是顺序未知），这里直接按剩余牌统计，
        不做“50%”之类的假设。
        """
        world = self.world
        pile = getattr(world, 'zones', {}).get(('DRAW_PILE', None, None), [])
        if not pile:
            return 0.0
        wanted = set(suits)
        hits = sum(1 for uid in pile
                   if getattr(world.cards.get(uid), 'printed_suit', None)
                   in wanted)
        return hits / len(pile)

    def red_card_probability(self) -> float:
        """牌堆剩余牌中红色的比例（八卦阵判定为红色即视为打出闪）。"""
        return self.suit_probability('heart', 'diamond')

    def semantic(self, semantic_id: str):
        for semantic in self.legal_semantics():
            if semantic.semanticId == semantic_id:
                return semantic
        return None

    def resolve(self, semantic):
        # 复用本次决策已枚举的合法动作，避免同一局面重复枚举（每个候选都要
        # 在副本上试执行，是当前最大的单点开销）。
        return self.adapter.resolve_action(self.world, self.actor, semantic,
                                           actions=self.raw_legal())

    def invalidate(self) -> None:
        self._semantics = None
        self._raw = None

    # ---- 预算 -------------------------------------------------------
    def consume(self, nodes: int = 1) -> bool:
        """消耗预算；返回 False 表示预算已耗尽（调用方必须返回当前完整评估）。"""
        if self.nodeBudget and self.nodes + nodes > self.nodeBudget:
            return False
        if self.timeBudgetMs and (perf_counter() - self._started) * 1000.0 > self.timeBudgetMs:
            return False
        self.nodes += nodes
        return True

    @property
    def budget_exhausted(self) -> bool:
        if self.nodeBudget and self.nodes >= self.nodeBudget:
            return True
        return bool(self.timeBudgetMs
                    and (perf_counter() - self._started) * 1000.0 > self.timeBudgetMs)

    @property
    def elapsed_ms(self) -> float:
        return (perf_counter() - self._started) * 1000.0

    def seat_order(self) -> list[str]:
        if self.draft and self.draft.get('seatOrder'):
            return list(self.draft['seatOrder'])
        value = self.public_state().get('seat_order')
        if isinstance(value, list) and value:
            return list(value)
        return ['P1', 'P2', 'P3', 'P4']

    # ---- 粒子与估值 -------------------------------------------------
    def particle_views(self) -> list[tuple[Any, float]]:
        if self._particle_views is None:
            if self.world is None or self.actor is None:
                raise RuntimeError('particle views require world and actor')
            belief = sample_belief(self.world, self.actor, self.config,
                                   seed=self.seed, count=self.particleCount)
            views = []
            for particle in belief.particles:
                handle = materialize(self.adapter, self.world, self.observation, particle)
                views.append((handle, float(particle['weight'])))
            self._particle_views = views
        return list(self._particle_views)

    def semantic_values(self, semantic) -> list[float | None]:
        values: list[float | None] = []
        for handle, _weight in self.particle_views():
            clone, action = self._clone_action(handle, semantic)
            if action is None:
                values.append(None)
                continue
            try:
                execute_concrete(clone, action)
            except Exception:
                # 某粒子下规则不可执行：按 MODEL_ERROR 处理，不污染其他粒子。
                self.diagnostics.setdefault('ruleErrors', []).append(semantic.semanticId)
                values.append(None)
                continue
            if self.adapter.is_terminal(clone):
                values.append(self.adapter.terminal_result(clone, self.team_ref))
            else:
                values.append(evaluate_world(clone, self.team_ref, self.config))
        return values

    def _particle_clone(self, handle):
        """同一粒子在一次决策内只枚举一次合法动作。

        逐候选动作重复枚举会让一次决策的枚举次数等于“候选数 × 粒子数”，
        而同一粒子的动作表在一次决策内不变；缓存基准副本与动作表后，
        每个候选只需在副本上试执行。
        """
        key = id(handle)
        if self._particle_tables is None:
            self._particle_tables = {}
        entry = self._particle_tables.get(key)
        if entry is None:
            base = self.adapter.clone_world(handle)
            table = {semantic.semanticId: action
                     for semantic, action in self.adapter.legal_pairs(base, self.actor)}
            entry = (base, table)
            self._particle_tables[key] = entry
        return entry

    def _clone_action(self, handle, semantic):
        base, table = self._particle_clone(handle)
        action = table.get(semantic.semanticId)
        if action is None:
            return None, None
        return self.adapter.clone_world(base), action

    def value(self, semantic) -> float | None:
        present = [value for value in self.semantic_values(semantic)
                   if value is not None]
        if not present:
            return None
        return sum(present) / len(present)

    def baseline_value(self) -> float:
        """行动前的叶节点价值；与 `semantic_values` 使用同一标尺。"""
        if self.world is None:
            return 0.0
        return evaluate_world(self.world, self.team_ref, self.config)

    # ---- 未饱和势能：任务内部的动作取舍 -----------------------------
    def potential_values(self, semantic) -> list[float | None]:
        """与 `semantic_values` 相同的粒子推进，但返回未饱和势能。"""
        values: list[float | None] = []
        for handle, _weight in self.particle_views():
            clone, action = self._clone_action(handle, semantic)
            if action is None:
                values.append(None)
                continue
            try:
                execute_concrete(clone, action)
            except Exception:
                self.diagnostics.setdefault('ruleErrors', []).append(semantic.semanticId)
                values.append(None)
                continue
            values.append(utility_potential(clone, self.team_ref, self.config))
        return values

    def potential_baseline(self) -> float:
        if self.world is None:
            return 0.0
        return utility_potential(self.world, self.team_ref, self.config)

    def delta(self, semantic) -> float | None:
        """执行该动作带来的势能增量（动作后 U0 − 当前 U0）。

        `value()` 返回的是动作后的绝对叶值；直接拿它与 0 比较会把
        “局面本来就好”误当成“动作有收益”，因此凡是按门槛判断得失的
        任务都必须使用增量。

        增量用未饱和的 U0 计算：tanh 叶值在明显偏向一方时会饱和，
        使“再掉 1 点体力”与“什么都不做”的差值趋近 0。
        """
        sample = [value for value in self.potential_values(semantic)
                  if value is not None]
        if not sample:
            return None
        return sum(sample) / len(sample) - self.potential_baseline()

    def resolved_delta(self, semantic, max_steps: int = 3) -> float | None:
        """把同一行动者的结算窗口走完后再计算增量。

        技能/牌的收益常常要在后续 CHOOSE 窗口里才结算：只执行激活动作时
        局面特征完全没有变化（增量恰好为 0），按门槛判断就会永远“保留技能”。
        这里用引擎自己的后续策略（尽量少交牌、同代价按 semanticId 稳定排序）
        把窗口推进到关闭或轮到其他玩家，再评估叶价值。
        """
        if self.world is None or self.actor is None:
            return None
        concrete = self.adapter.resolve_action(self.world, self.actor, semantic,
                                               actions=self.raw_legal())
        if concrete is None:
            return None
        values: list[float] = []
        for handle, _weight in self.particle_views():
            clone = self.adapter.clone_world(handle)
            try:
                execute_concrete(clone, concrete)
            except Exception:
                self.diagnostics.setdefault('ruleErrors', []).append(semantic.semanticId)
                continue
            for _ in range(max(0, int(max_steps))):
                pending = getattr(clone, '_agent_pending', None)
                if not isinstance(pending, dict) or not pending:
                    break
                if pending.get('owner') != self.actor:
                    break
                if self.adapter.is_terminal(clone):
                    break
                try:
                    choices = self.adapter.raw_actions(clone, self.actor)
                except Exception:
                    break
                if not choices:
                    break
                answer = min(choices, key=_continuation_key)
                try:
                    execute_concrete(clone, answer)
                except Exception:
                    break
            values.append(utility_potential(clone, self.team_ref, self.config))
        if not values:
            return None
        return sum(values) / len(values) - self.potential_baseline()

    def values_table(self, semantics: Iterable) -> dict[str, list[float | None]]:
        return {semantic.semanticId: self.semantic_values(semantic)
                for semantic in semantics}

    def marginal(self, semantics: list, values: dict[str, list]) -> dict | None:
        if not values or not self.world or self.actor is None:
            return None
        baseline = evaluate_world(self.world, self.team_ref, self.config)
        return compute_marginals(semantics, values, baseline_value=baseline,
                                 skill_catalog=self.skill_catalog,
                                 known_cards=set(getattr(self.world, 'cards', {})))

    def apply_on_clone(self, semantic):
        clone = self.adapter.clone_world(self.world)
        if self.adapter.resolve_action(clone, self.actor, semantic) is None:
            return None
        self.adapter.apply_action(clone, semantic)
        return clone

    # ---- 技能目录 ---------------------------------------------------
    def character(self, template_id: str) -> dict | None:
        if self.skill_catalog is None:
            return None
        return self.skill_catalog.for_character(template_id)

    def skills_of(self, player_id: str) -> list[dict]:
        character = self.character(self.public_player(player_id).get('template_id'))
        return list((character or {}).get('skills') or [])

    def is_blocked(self, template_id: str) -> bool:
        if self.skill_catalog is None:
            return False
        if self.skill_catalog.for_character(template_id) is not None:
            return False
        return any(entry['templateId'] == template_id
                   for entry in getattr(self.skill_catalog, 'blocked', []))


class HTNTask:
    """任务基类；子类只实现 precondition/decompose（必要时覆盖 validate_plan）。"""

    taskId = ''
    taskName = ''
    priority = 0
    budgetNodes = 0
    budgetMs = 0.0
    allowEmptyPlan = False

    def precondition(self, ctx: TaskContext) -> bool:
        raise NotImplementedError(f'{type(self).__name__}.precondition')

    def decompose(self, ctx: TaskContext) -> TaskResult:
        raise NotImplementedError(f'{type(self).__name__}.decompose')

    def validate_plan(self, ctx: TaskContext, result: TaskResult) -> bool:
        if result.status is not TaskStatus.SUCCESS:
            return False
        if not result.plan:
            return self.allowEmptyPlan
        legal = {semantic.semanticId for semantic in ctx.legal_semantics()}
        for intent in result.plan:
            if intent.semanticId not in legal:
                return False
            semantic = ctx.semantic(intent.semanticId)
            if semantic is None or ctx.resolve(semantic) is None:
                return False
        return True

    def execute(self, ctx: TaskContext) -> TaskResult:
        ctx.nodeBudget = self.budgetNodes
        ctx.timeBudgetMs = self.budgetMs
        ctx.nodes = 0
        ctx._started = perf_counter()
        if not self.precondition(ctx):
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='PRECONDITION_FALSE',
                              steps=['precondition'],
                              taskId=self.taskId)
        result = self.decompose(ctx)
        result.taskId = self.taskId
        result.steps.insert(0, 'precondition')
        if result.status is TaskStatus.SUCCESS and not self.validate_plan(ctx, result):
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='PLAN_INVALID',
                              estimatedValue=result.estimatedValue,
                              steps=result.steps + ['validate_plan'],
                              diagnostics=dict(result.diagnostics),
                              taskId=self.taskId)
        result.steps.append('validate_plan')
        return result

    def to_dict(self) -> dict:
        return {
            'taskId': self.taskId,
            'taskName': self.taskName,
            'priority': self.priority,
            'budgetNodes': self.budgetNodes,
            'budgetMs': self.budgetMs,
            'allowEmptyPlan': self.allowEmptyPlan,
        }


class TaskRegistry:
    """任务注册表：唯一 ID、按优先级选择、显式执行。"""

    def __init__(self, tasks: Iterable[HTNTask] = ()):
        self._tasks: dict[str, HTNTask] = {}
        for task in tasks:
            self.register(task)

    def register(self, task: HTNTask) -> None:
        if not task.taskId:
            raise ValueError('taskId must not be empty')
        if task.taskId in self._tasks:
            raise ValueError(f'duplicate task id {task.taskId}')
        self._tasks[task.taskId] = task

    def get(self, task_id: str) -> HTNTask | None:
        return self._tasks.get(task_id)

    def tasks(self) -> list[HTNTask]:
        return sorted(self._tasks.values(), key=lambda task: (-task.priority, task.taskId))

    def task_ids(self) -> list[str]:
        return [task.taskId for task in self.tasks()]

    def applicable(self, ctx: TaskContext) -> list[HTNTask]:
        return [task for task in self.tasks() if task.precondition(ctx)]

    def select(self, ctx: TaskContext) -> HTNTask | None:
        applicable = self.applicable(ctx)
        return applicable[0] if applicable else None

    def run(self, task_id: str, ctx: TaskContext) -> TaskResult:
        task = self.get(task_id)
        if task is None:
            raise KeyError(f'unknown task {task_id}')
        return task.execute(ctx)

    def plan(self, ctx: TaskContext) -> TaskResult:
        task = self.select(ctx)
        if task is None:
            return TaskResult(status=TaskStatus.FAILURE,
                              failureReason='NO_APPLICABLE_TASK')
        return task.execute(ctx)
