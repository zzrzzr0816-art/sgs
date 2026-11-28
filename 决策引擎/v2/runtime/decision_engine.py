"""W16 决策闭环：Observation -> 阶段管线 -> 合法动作 -> 模拟执行 -> 决策日志。

阶段由 `PhasePipeline` 判定并分派：选将/起手用 HTN，出牌用 ISMCTS，
拼点/响应/救援用精确战术查询，结算子选择与弃牌用 HTN。
本引擎只读 V2 Observation 与合法动作，不读取任何隐藏手牌。
"""
from __future__ import annotations

from time import perf_counter

from ..belief.particle_sampler import knowledge_partition
from ..core.errors import EngineError, ErrorCode
from ..core.hash import information_set_hash
from ..core.version import ENGINE_VERSION, POLICY_VERSION
from ..evaluation.base_utility import evaluate_world
from ..evaluation.resource_marginal import (
    compute_marginals,
    dependency_view,
    summarize,
)
from ..htn import TaskContext
from .decision_trace import DecisionTrace
from .phases import METHOD_FALLBACK, PHASE_OTHER, PhasePipeline


def _same_action(left: dict, right: dict) -> bool:
    if left.get('action_id') and right.get('action_id'):
        return (left.get('action_id') == right.get('action_id')
                and left.get('type') == right.get('type'))
    return left == right


class MinimalDecisionEngine:
    def __init__(self, adapter, config: dict, seed: int = 0,
                 particle_count: int | None = None, skill_catalog=None,
                 max_iterations: int | None = None):
        self.adapter = adapter
        self.config = config
        self.seed = seed
        self.particle_count = particle_count
        self.skill_catalog = skill_catalog
        self.max_iterations = max_iterations
        self.trace = DecisionTrace(config, seed=seed)
        self._decision_index = 0

    def _particle_seed(self) -> int:
        self._decision_index += 1
        return self.seed * 100000 + self._decision_index

    @staticmethod
    def _value_table(decision) -> dict[str, list[float]]:
        """把战术/搜索给出的逐粒子价值整理成资源边际所需的表。"""
        table: dict[str, list[float]] = {}
        tactical = decision.tactical or {}
        for entry in tactical.get('perAction') or []:
            samples = [float(item['value']) for item in entry.get('particles') or []
                       if isinstance(item, dict) and item.get('value') is not None]
            if samples:
                table[entry.get('semanticId')] = samples
        for semantic_id, samples in (decision.diagnostics.get('rootSamples') or {}).items():
            if samples:
                table.setdefault(semantic_id, [float(value) for value in samples])
        if not table and decision.action is not None and decision.semanticId:
            table[decision.semanticId] = [float(decision.value)]
        return table

    def decide(self, world, actor: str) -> tuple[dict | None, dict | None]:
        started = perf_counter()
        legal = self.adapter.raw_actions(world, actor)
        if not legal:
            return None, None
        raw_observation = self.adapter.raw_observation(world, actor)
        observation = self.adapter.observe(world, actor)
        seed = self._particle_seed()
        ctx = TaskContext(self.adapter, world, actor, observation, self.config,
                          self.skill_catalog, seed=seed,
                          particle_count=self.particle_count)
        pipeline = PhasePipeline(self.adapter, self.config, seed=seed,
                                 particle_count=self.particle_count,
                                 skill_catalog=self.skill_catalog,
                                 max_iterations=self.max_iterations)
        fallback_enabled = bool(self.config['runtime']['fallbackEnabled'])
        try:
            decision = pipeline.decide(ctx)
        except EngineError:
            # 规范 15.4：搜索/战术异常时不得把错误抛给调用方，必须给已验证动作。
            if not fallback_enabled:
                raise
            decision = pipeline.fallback(ctx, PHASE_OTHER)
        if decision.action is None and fallback_enabled:
            decision = pipeline.fallback(ctx, decision.phase)
        semantics = ctx.legal_semantics()
        record = {
            'actor': actor,
            'teamId': observation['teamId'],
            'phase': observation['phase'],
            'phaseId': decision.phase,
            'method': decision.method,
            'taskId': decision.taskId,
            'revision': observation['publicState']['revision'],
            'observationHash': observation['observationHash'],
            'informationSetHash': information_set_hash(raw_observation),
            'legalActionCount': len(legal),
            'legalSemanticIds': [item.semanticId for item in semantics],
            'selectedSemanticId': decision.semanticId,
            'selectedActionId': legal[0].get('action_id'),
            'source': decision.method,
            'decisionValue': round(float(decision.value), 6),
            'qValues': {},
            'resourceMarginals': [],
            'resourceDependencies': [],
            'particleCount': self.particle_count or 0,
            'ess': 0.0,
            'elapsedMs': 0.0,
            # 规范第十六部分的逐条决策字段
            'decisionId': self.trace.next_decision_id(),
            'algorithmVersion': f'{ENGINE_VERSION}/{POLICY_VERSION}',
            'gitCommit': self.trace.version.get('gitCommit'),
            'configHash': self.trace.version['configHash'],
            'ruleVersion': self.trace.version['ruleVersion'],
            'randomSeed': seed,
            'candidateActions': [item.to_dict() for item in semantics],
            'selectedAction': None,
            'actionValues': [],
            'searchIterations': 0,
            'searchDepth': 0,
            'fallbackUsed': False,
            'fallbackReason': None,
        }
        if decision.search:
            search = dict(decision.search)
            search.pop('rootActions', None)
            record['search'] = search
            record['particleCount'] = search['diagnostics'].get('particleCount') \
                or record['particleCount']
            record['ess'] = search['diagnostics'].get('ess', 0.0)
            record['beliefVersion'] = search['diagnostics'].get('beliefVersion')
            record['undersampled'] = bool(search['diagnostics'].get('undersampled'))
            for row in decision.search.get('rootActions') or []:
                if row.get('visits'):
                    record['qValues'][row['semanticId']] = round(row['meanValue'], 6)
        if decision.tactical:
            record['tactical'] = decision.tactical
            for row in decision.tactical.get('perAction') or []:
                value = row.get('value')
                if value is not None:
                    record['qValues'][row['semanticId']] = round(float(value), 6)
        if decision.diagnostics:
            record['phaseDiagnostics'] = {
                key: value for key, value in decision.diagnostics.items()
                if key != 'rootSamples'}

        selected = next((item for item in semantics
                         if item.semanticId == decision.semanticId), None)
        record['selectedAction'] = None if selected is None else selected.to_dict()
        record['actionValues'] = [
            {'semanticId': semantic_id, 'value': value}
            for semantic_id, value in sorted(record['qValues'].items(),
                                             key=lambda item: (-item[1], item[0]))]
        search_info = decision.search or {}
        record['searchIterations'] = int(search_info.get('iterations') or 0)
        record['searchDepth'] = int((search_info.get('diagnostics') or {})
                                    .get('searchDepth') or 0)
        record['fallbackUsed'] = decision.method == METHOD_FALLBACK
        record['fallbackReason'] = (
            decision.diagnostics.get('fallbackSource')
            if record['fallbackUsed'] else decision.diagnostics.get('reason'))

        table = self._value_table(decision)
        if table:
            # 只有行动者自己能看到的牌才可能作为 CHOOSE 答案成为资源；
            # 传全部实体牌会让敌方暗牌通过答案标签进入日志。
            known_cards = set(knowledge_partition(world, actor)['known'])
            try:
                marginal = compute_marginals(
                    semantics, table,
                    baseline_value=evaluate_world(world, observation['teamId'],
                                                  self.config),
                    skill_catalog=self.skill_catalog,
                    known_cards=known_cards)
            except EngineError as error:
                record['resourceMarginalError'] = error.code
            else:
                record['resourceMarginals'] = summarize(marginal)
                record['resourceDependencies'] = dependency_view(marginal)

        chosen = decision.action
        if chosen is None:
            raise EngineError(ErrorCode.INVALID_ACTION,
                              'phase pipeline produced no action',
                              details={'actor': actor,
                                       'phaseId': decision.phase,
                                       'method': decision.method,
                                       'phase': observation['phase']})
        if not any(_same_action(chosen, action) for action in legal):
            raise EngineError(ErrorCode.INVALID_ACTION,
                              'selected action is not in the legal action set',
                              details={'actor': actor,
                                       'action': chosen,
                                       'phase': observation['phase']})
        if decision.semanticId is None:
            record['selectedSemanticId'] = next(
                (item.semanticId for item in semantics
                 if _same_action(self.adapter.resolve_action(world, actor, item) or {},
                                 chosen)), None)
        record['selectedActionId'] = chosen.get('action_id')
        record['elapsedMs'] = round((perf_counter() - started) * 1000.0, 3)
        self.trace.append(record)
        return chosen, record

    def run_segment(self, world, max_decisions: int = 20) -> dict:
        records = []
        for _ in range(max_decisions):
            if self.adapter.is_terminal(world):
                break
            acted = False
            for pid in list(world.players):
                if not self.adapter.raw_actions(world, pid):
                    continue
                action, record = self.decide(world, pid)
                if action is None:
                    break
                legal = self.adapter.raw_actions(world, pid)
                if not any(_same_action(action, candidate) for candidate in legal):
                    raise EngineError(ErrorCode.INVALID_ACTION,
                                      'step action is not legal', details={'action': action})
                world.step(action)
                records.append(record)
                acted = True
                break
            if not acted:
                break
        replay = world.replay()
        winner = world.match_state.get('winner')
        return {
            'records': records,
            'steps': len(records),
            'illegalActions': 0,
            'terminal': self.adapter.is_terminal(world),
            'winnerTeam': {0: 'A', 1: 'B'}.get(winner),
            'revision': len(world.commands),
            'finalDigest': world.digest(),
            'replayDigest': replay.digest(),
            'replayRevision': len(replay.commands),
            'replayEqual': replay.digest() == world.digest(),
        }
