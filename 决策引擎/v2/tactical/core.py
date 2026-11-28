"""W13 精确战术求解器。

用于局部、可枚举、有界的战术子局：斩杀路线、响应链、拼点、救援和技能分支。

求解语义
- 终局检测：`match_state['ended']` 直接返回 ±1。
- 战术视野：结算链关闭（没有待处理窗口/技能/用牌/摸牌/濒死）即返回叶值，
  因此求解器不会把自由出牌阶段并进来，符合规范“局部战术子问题”的边界。
- 信息集一致（规范 11.2）：搜索单位是“粒子集合”，而不是单个粒子。
  同一集合内的所有粒子对当前决策者而言信息集完全相同（对其隐藏区不可见），
  因此决策者必须选择一个对所有粒子都合法的共同动作；该动作的价值取集合内
  加权平均。不同隐藏手牌导致决策者不同或动作不通用时，粒子会被拆成独立集合，
  各集合分别按自己的信息集行动。这样不会把“不同粒子里的对手决策”当成
  根玩家已知的条件分支。
- 预算：节点数、墙钟时间、决策深度任一超限即返回 `INCOMPLETE`；根动作始终
  完整可执行，绝不返回半条路线。

信息边界：非根行动者的步骤只保留 `cardCount`，不写 `cardIds`/`optionId`，
隐藏牌面不会通过决策日志泄露。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from ..adapter.action_adapter import ActionSemantic
from ..core.errors import EngineError, ErrorCode
from ..evaluation.base_utility import evaluate_world
from ..runtime.execution import execute_concrete

TEAM_INDEX = {'A': 0, 'B': 1}
INDEX_TEAM = {0: 'A', 1: 'B'}
MAX_LINE_STEPS = 64


class SolveStatus(str, Enum):
    COMPLETE = 'COMPLETE'
    INCOMPLETE = 'INCOMPLETE'
    NO_LINE = 'NO_LINE'
    BLOCKED = 'BLOCKED'


def team_index(team: Any) -> int:
    if isinstance(team, str) and team in TEAM_INDEX:
        return TEAM_INDEX[team]
    if isinstance(team, int) and not isinstance(team, bool) and team in INDEX_TEAM:
        return team
    raise EngineError(ErrorCode.INTERNAL_ERROR,
                      f'unknown team {team!r}', path='tactical.rootTeamId')


def team_ref(index: int) -> str:
    return INDEX_TEAM[index]


@dataclass(frozen=True)
class TacticalStep:
    """路线中的一步；非根行动者的暗牌只保留数量。"""

    actor: str
    kind: str
    semanticId: str
    skillId: str | None = None
    targetIds: tuple = ()
    optionId: str | None = None
    cardIds: tuple = ()
    cardCount: int = 0
    hidden: bool = False

    def to_dict(self) -> dict:
        payload = {
            'actor': self.actor,
            'kind': self.kind,
            'semanticId': self.semanticId,
            'skillId': self.skillId,
            'targetIds': list(self.targetIds),
            'cardIds': list(self.cardIds),
            'cardCount': self.cardCount,
            'hidden': self.hidden,
        }
        if not self.hidden:
            payload['optionId'] = self.optionId
        return payload


@dataclass
class TacticalResult:
    status: SolveStatus
    objective: str
    value: float
    rootAction: dict | None = None
    line: list = field(default_factory=list)
    terminal: bool = False
    proof: str = ''
    nodes: int = 0
    elapsedMs: float = 0.0
    perAction: list = field(default_factory=list)
    diagnostics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            'status': self.status.value,
            'objective': self.objective,
            'value': self.value,
            'rootAction': self.rootAction,
            'line': self.line,
            'terminal': self.terminal,
            'proof': self.proof,
            'nodes': self.nodes,
            'elapsedMs': self.elapsedMs,
            'perAction': self.perAction,
            'diagnostics': self.diagnostics,
        }


@dataclass
class _Ensemble:
    """一组信息集一致的粒子共享同一个决策结果。"""

    weights: list
    values: list
    terminal: list
    pindian: list
    paths: list
    cutoff: bool = False

    def value(self) -> float:
        total = sum(self.weights) or 1.0
        return sum(value * weight
                   for value, weight in zip(self.values, self.weights)) / total


def _step(actor: str, semantic: ActionSemantic, root_actor: str) -> TacticalStep:
    hidden = actor != root_actor
    return TacticalStep(
        actor=actor,
        kind=semantic.kind,
        semanticId=semantic.semanticId,
        skillId=semantic.skillId,
        targetIds=tuple(semantic.targetIds),
        optionId=None if hidden else semantic.optionId,
        cardIds=() if hidden else tuple(semantic.cardIds),
        cardCount=len(semantic.cardIds),
        hidden=hidden,
    )


def _root_action(semantic: ActionSemantic) -> dict:
    return {
        'semanticId': semantic.semanticId,
        'kind': semantic.kind,
        'skillId': semantic.skillId,
        'targetIds': list(semantic.targetIds),
        'optionId': semantic.optionId,
        'cardIds': list(semantic.cardIds),
    }


def pindian_state(world) -> tuple[Any, dict | None]:
    """最新一次已结束的拼点/明争事件（`PINDIAN_END`）。"""
    for event in reversed(getattr(world, 'events', [])):
        if event.event_type != 'PINDIAN' or event.stage != 'PINDIAN_END':
            continue
        return event.event_id, dict(event.payload)
    return None, None


def pindian_outcome(payload: dict | None, actor: str) -> str | None:
    """把拼点事件载荷换算成 `actor` 视角的 WIN/LOSE/TIE；无法判定返回 None。

    兼容两种事件：
    - `world.pindian`：`payload['result'] ∈ {WIN,TIE,LOSE}`，相对 `payload['source']`。
    - `ji_contest`：`payload['winner']` + `result ∈ {UNIQUE_MAX,TIED_MAX_NO_WINNER}`。
    """
    if not isinstance(payload, dict):
        return None
    winner = payload.get('winner')
    if winner is not None:
        return 'WIN' if winner == actor else 'LOSE'
    result = payload.get('result')
    if result == 'TIED_MAX_NO_WINNER':
        return 'TIE'
    if result == 'UNIQUE_MAX':
        return None
    if result not in ('WIN', 'LOSE', 'TIE'):
        return None
    if payload.get('source') != actor:
        return {'WIN': 'LOSE', 'LOSE': 'WIN', 'TIE': 'TIE'}[result]
    return result


_execute_concrete = execute_concrete


class TacticalSolver:
    """局部精确求解器。不修改输入世界，所有枚举在副本上进行。"""

    def __init__(self, adapter, config: dict):
        self.adapter = adapter
        self.config = config
        self.settings = config['tactical']
        self._nodes = 0
        self._cutoff = False
        self._rule_errors = 0
        self._deadline = 0.0
        self._root_actor = ''

    # ------------------------------------------------------------------ public
    def solve(self, ctx, semantics: list[ActionSemantic] | None = None,
              depth: int | None = None, objective: str = 'MAXIMIZE',
              early_win: bool = False) -> TacticalResult:
        started = time.perf_counter()
        self._nodes = 0
        self._cutoff = False
        self._rule_errors = 0
        self._deadline = started + float(self.settings['maxMs']) / 1000.0
        root_actor = ctx.actor
        self._root_actor = root_actor or ''
        root_team = team_index(ctx.team_ref)
        views = ctx.particle_views()
        if not views:
            return self._empty(SolveStatus.BLOCKED, objective, started,
                               reason='NO_PARTICLES')
        decider, root_pairs = self._decide(views[0][0])
        if decider != root_actor:
            return self._empty(SolveStatus.BLOCKED, objective, started,
                               reason='NOT_CURRENT_DECIDER',
                               decider=decider, actor=root_actor)
        concrete_by_id = {semantic.semanticId: concrete
                          for semantic, concrete in root_pairs}
        candidates = list(semantics if semantics is not None else
                          [semantic for semantic, _ in root_pairs])
        if not candidates:
            return self._empty(SolveStatus.NO_LINE, objective, started,
                               reason='NO_LEGAL_ACTION', views=len(views))
        if depth is None:
            depth = int(self.settings['responseDepth'])
        root_candidates = [(semantic, concrete_by_id[semantic.semanticId])
                           for semantic in candidates
                           if semantic.semanticId in concrete_by_id]
        if not root_candidates:
            return self._empty(SolveStatus.BLOCKED, objective, started,
                               reason='ROOT_ACTION_MAPPING_FAILED',
                               views=len(views), candidates=len(candidates))

        scored = []
        for semantic, concrete in root_candidates:
            group = []
            seeds = []
            failed = False
            for handle, weight in views:
                before_id = pindian_state(handle)[0]
                clone = self.adapter.clone_world(handle)
                try:
                    self._apply(clone, concrete)
                except Exception:
                    self._rule_errors += 1
                    failed = True
                    break
                group.append((clone, weight))
                seeds.append(self._pindian_delta(clone, before_id))
            if failed or not group:
                continue
            outcome = self._ensemble(group, depth - 1, root_actor, root_team,
                                     seeds)
            scored.append((semantic, outcome))
            if early_win and outcome.value() >= 1.0 - float(self.settings['tieEpsilon']) \
                    and all(outcome.terminal):
                break

        if not scored:
            return self._empty(SolveStatus.BLOCKED, objective, started,
                               reason='ROOT_ACTION_MAPPING_FAILED',
                               views=len(views), candidates=len(candidates))

        best_index = 0
        for index in range(1, len(scored)):
            if scored[index][1].value() > scored[best_index][1].value():
                best_index = index
        semantic, outcome = scored[best_index]
        epsilon = float(self.settings['tieEpsilon'])
        terminal = bool(all(outcome.terminal))
        value = outcome.value()
        forced_win = objective == 'WIN_NOW' and terminal and value >= 1.0 - epsilon
        proof = ('FORCED_WIN' if forced_win else
                 'FORCED_LOSS' if terminal and value <= -1.0 else
                 'BUDGET_CUTOFF' if self._cutoff or outcome.cutoff else
                 'EXACT_VALUE')
        status = SolveStatus.INCOMPLETE if (self._cutoff or outcome.cutoff) \
            else SolveStatus.COMPLETE
        representative = max(range(len(outcome.weights)),
                             key=lambda index: outcome.weights[index])
        line = [_step(root_actor, semantic, root_actor).to_dict()]
        line.extend(step.to_dict() for step in outcome.paths[representative])
        return TacticalResult(
            status=status,
            objective=objective,
            value=value,
            rootAction=_root_action(semantic),
            line=line,
            terminal=terminal,
            proof=proof,
            nodes=self._nodes,
            elapsedMs=(time.perf_counter() - started) * 1000.0,
            perAction=[{
                'semanticId': item[0].semanticId,
                'kind': item[0].kind,
                'value': item[1].value(),
                'terminal': bool(all(item[1].terminal)),
                'particles': [{'value': value_i, 'terminal': terminal_i,
                               'cutoff': item[1].cutoff,
                               'pindian': pindian_i}
                              for value_i, terminal_i, pindian_i
                              in zip(item[1].values, item[1].terminal, item[1].pindian)],
            } for item in scored],
            diagnostics={
                'rootTeam': team_ref(root_team),
                'particleCount': len(views),
                'candidateCount': len(candidates),
                'evaluatedCount': len(scored),
                'ruleErrors': self._rule_errors,
                'cutoff': self._cutoff or outcome.cutoff,
                'maxStates': self.settings['maxStates'],
                'maxMs': self.settings['maxMs'],
                'depth': depth,
                'pindian': outcome.pindian[representative],
            },
        )

    # ------------------------------------------------------------------ search
    def _budget_exhausted(self) -> bool:
        return (self._nodes > int(self.settings['maxStates'])
                or time.perf_counter() > self._deadline)

    def _ensemble(self, group, depth: int, root_actor: str,
                  root_team: int, seeds=None) -> _Ensemble:
        """对一个粒子集合求解，保证根队伍的信息集一致。

        规范 11.2：根玩家的所有粒子对他来说不可区分，因此根队伍必须选择一个
        对所有粒子都合法的共同动作，价值取粒子加权平均；绝不能把不同粒子里的
        隐藏牌面当成根玩家已知的条件分支。

        非根队伍的行动者（对手、以及不在根队伍中的队友视角）在每个粒子里有
        自己的私有信息（例如拼点提交的是自己手里的哪张牌），这些决策本来就
        依赖该信息，因此逐粒子独立求解，再由上一层汇总期望值。

        `seeds` 是进入本集合之前（父动作）已经产生的拼点结果，用于保留
        “这一手本身就是拼点”的证据。
        """
        self._nodes += 1
        weights = [weight for _, weight in group]
        count = len(group)
        values = [0.0] * count
        terminal = [False] * count
        pindian = list(seeds) if seeds is not None else [None] * count
        paths = [[] for _ in range(count)]
        befores = [pindian_state(world)[0] for world, _ in group]
        cutoff = False
        active = []
        for index, (world, _weight) in enumerate(group):
            if self.adapter.is_terminal(world):
                values[index] = self.adapter.terminal_result(world, root_team)
                terminal[index] = True
            elif self._chain_closed(world):
                values[index] = self._leaf(world, root_team)
            elif self._budget_exhausted():
                self._cutoff = True
                cutoff = True
                values[index] = self._leaf(world, root_team)
            else:
                active.append(index)
        if not active:
            return _Ensemble(weights, values, terminal, pindian, paths, cutoff)

        actor, pairs = self._decide(group[active[0]][0])
        if actor is None or not pairs:
            for index in active:
                values[index] = self._leaf(group[index][0], root_team)
            return _Ensemble(weights, values, terminal, pindian, paths, cutoff)

        state = (values, terminal, pindian, paths, befores, weights)
        if int(group[active[0]][0].players[actor].team) == root_team:
            chosen = self._shared_turn(state, active, group, actor, pairs,
                                       depth, root_actor, root_team, cutoff)
            if chosen is not None:
                return chosen
        return self._split_turn(state, active, group, depth, root_actor,
                                root_team, cutoff)

    def _shared_turn(self, state, active, group, actor, pairs, depth,
                     root_actor, root_team, cutoff):
        """根队伍的共同动作：必须对所有粒子都合法，价值按粒子加权平均。"""
        values, terminal, pindian, paths, befores, weights = state
        strategic = len(pairs) > 1
        next_depth = depth - 1 if strategic else depth
        if next_depth < 0:
            self._cutoff = True
            for index in active:
                values[index] = self._leaf(group[index][0], root_team)
            return _Ensemble(weights, values, terminal, pindian, paths, True)
        best = None
        for semantic, concrete in pairs:
            children = []
            failed = False
            for index in active:
                child = self.adapter.clone_world(group[index][0])
                try:
                    self._apply(child, concrete)
                except Exception:
                    self._rule_errors += 1
                    failed = True
                    break
                children.append((index, child))
            if failed:
                continue
            sub = self._ensemble([(child, weights[index]) for index, child in children],
                                 next_depth, root_actor, root_team)
            candidate_values = list(values)
            candidate_terminal = list(terminal)
            candidate_pindian = list(pindian)
            candidate_paths = [list(path) for path in paths]
            step = _step(actor, semantic, root_actor)
            for position, (index, child) in enumerate(children):
                candidate_values[index] = sub.values[position]
                candidate_terminal[index] = sub.terminal[position]
                candidate_pindian[index] = (self._pindian_delta(child, befores[index])
                                            or sub.pindian[position])
                candidate_paths[index] = [step] + sub.paths[position][:MAX_LINE_STEPS]
            candidate = _Ensemble(weights, candidate_values, candidate_terminal,
                                  candidate_pindian, candidate_paths,
                                  cutoff or sub.cutoff)
            if best is None or candidate.value() > best.value():
                best = candidate
        return best

    def _split_turn(self, state, active, group, depth, root_actor, root_team,
                    cutoff):
        """非根队伍行动者：每个粒子是其自己的信息集，逐粒子独立求解。"""
        values, terminal, pindian, paths, befores, weights = state
        for index in active:
            world = group[index][0]
            actor, pairs = self._decide(world)
            if actor is None or not pairs:
                values[index] = self._leaf(world, root_team)
                continue
            strategic = len(pairs) > 1
            next_depth = depth - 1 if strategic else depth
            if next_depth < 0:
                self._cutoff = True
                cutoff = True
                values[index] = self._leaf(world, root_team)
                continue
            maximize = int(world.players[actor].team) == root_team
            best = None
            for semantic, concrete in pairs:
                child = self.adapter.clone_world(world)
                try:
                    self._apply(child, concrete)
                except Exception:
                    self._rule_errors += 1
                    continue
                sub = self._ensemble([(child, weights[index])], next_depth,
                                     root_actor, root_team)
                step = _step(actor, semantic, root_actor)
                record = (sub.values[0], sub.terminal[0],
                          self._pindian_delta(child, befores[index]) or sub.pindian[0],
                          [step] + sub.paths[0][:MAX_LINE_STEPS],
                          sub.cutoff)
                if best is None:
                    best = record
                elif maximize and record[0] > best[0]:
                    best = record
                elif not maximize and record[0] < best[0]:
                    best = record
            if best is None:
                values[index] = self._leaf(world, root_team)
                continue
            values[index], terminal[index], pindian[index], paths[index], sub_cut \
                = best
            cutoff = cutoff or sub_cut
        return _Ensemble(weights, values, terminal, pindian, paths, cutoff)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _apply(world, concrete: dict) -> None:
        if getattr(world, '_disposable_search_branch', False):
            _execute_concrete(world, concrete)
        else:  # pragma: no cover - 只在直接对真实世界求解时使用
            world.agent_action(concrete)

    def _decide(self, world) -> tuple[str | None, list]:
        """按现有模拟器顺序选决策者：座次中第一个有合法动作的存活玩家。"""
        if world.match_state['ended']:
            return None, []
        for pid in world.seat_order:
            if not world.players[pid].alive:
                continue
            pairs = self.adapter.legal_pairs(world, pid)
            if pairs:
                return pid, pairs
        return None, []

    @staticmethod
    def _chain_closed(world) -> bool:
        """结算链已关闭：不再有任何待处理窗口/技能/用牌/摸牌/濒死。"""
        if getattr(world, '_agent_pending', None) is not None:
            return False
        if world.resolution_stack or world.pending_chains:
            return False
        if world.pending_uses or world.pending_skills or world.pending_draws:
            return False
        return not any(window.result is None for window in world.response_windows)

    def _leaf(self, world, root_team: int) -> float:
        return evaluate_world(world, root_team, self.config)

    def _pindian_delta(self, world, before_id) -> dict | None:
        event_id, payload = pindian_state(world)
        if payload is None or event_id == before_id:
            return None
        return {'result': pindian_outcome(payload, self._root_actor),
                'raw': payload.get('result'),
                'winner': payload.get('winner'),
                'source': payload.get('source')}

    def _empty(self, status: SolveStatus, objective: str, started: float,
               reason: str, **details) -> TacticalResult:
        return TacticalResult(
            status=status,
            objective=objective,
            value=0.0,
            proof=reason,
            nodes=self._nodes,
            elapsedMs=(time.perf_counter() - started) * 1000.0,
            diagnostics=dict(details, reason=reason),
        )
