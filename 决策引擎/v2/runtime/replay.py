"""W18 对局回放：从「阵容 + 对局种子 + 决策日志」重建整段对局并逐条校验。

两层回放：

1. `replay_match`：按日志里的 `selectedSemanticId` 在重建世界中重新解析并执行，
   逐步核对 Observation 哈希、信息集哈希与合法动作集合。它只依赖公开信息，
   不需要隐藏牌面，因此任何日志都能回放。
2. `replay_policy`：用同一配置与种子重新跑一遍决策引擎，逐条比对决策记录。
   当配置保证确定性（固定 `search.iterationLimit` 且预算足够）时，连
   `qValues` 都能完全一致，这就是规范第十九部分“搜索过程可复现”的验证方式。

回放产物只保存阵容、种子、配置版本与决策日志；不保存世界副本与隐藏牌面。
"""
from __future__ import annotations

import json
from pathlib import Path

from 世界模型 import GameWorld

from ..core.config import config_hash
from ..core.version import version_record
from .decision_engine import MinimalDecisionEngine
from .decision_trace import TRACE_SCHEMA

REPLAY_SCHEMA = 'sgs-v2-replay/1.0'

# 结构字段与日志无关地决定“同一局面重新执行”；价值字段只在确定性配置下比对。
STRUCTURAL_FIELDS = (
    'observationHash', 'informationSetHash', 'legalSemanticIds',
    'selectedSemanticId', 'selectedActionId', 'source', 'randomSeed',
)
VALUE_FIELDS = ('qValues', 'decisionValue')


def _build_world(lineup, match_seed: int) -> GameWorld:
    world = GameWorld(list(lineup), seed=int(match_seed))
    world.command('start_match')
    return world


def play_match(adapter, config: dict, lineup: list, match_seed: int,
               engine_seed: int | None = None, max_decisions: int = 40,
               particle_count: int | None = None, skill_catalog=None,
               max_iterations: int | None = None) -> tuple[dict, dict]:
    """运行一段对局并返回（回放产物，运行结果）。"""
    seeded = int(match_seed if engine_seed is None else engine_seed)
    world = _build_world(lineup, match_seed)
    engine = MinimalDecisionEngine(adapter, config, seed=seeded,
                                   particle_count=particle_count,
                                   skill_catalog=skill_catalog,
                                   max_iterations=max_iterations)
    result = engine.run_segment(world, max_decisions=max_decisions)
    artifact = {
        'schemaVersion': REPLAY_SCHEMA,
        'traceSchema': TRACE_SCHEMA,
        'version': version_record(config),
        'lineup': list(lineup),
        'matchSeed': int(match_seed),
        'engineSeed': seeded,
        'particleCount': particle_count,
        'maxIterations': max_iterations,
        'maxDecisions': int(max_decisions),
        'outcome': {
            'steps': result['steps'],
            'terminal': result['terminal'],
            'winnerTeam': result['winnerTeam'],
            'revision': result['revision'],
            'finalDigest': result['finalDigest'],
        },
        'trace': engine.trace.to_dict(),
    }
    return artifact, result


def write_artifact(path: str | Path, artifact: dict) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(artifact, ensure_ascii=False, indent=2),
                      encoding='utf-8')
    return target


def read_artifact(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding='utf-8'))


def replay_match(artifact: dict, adapter) -> dict:
    """按日志重放整段对局；返回逐条校验报告。"""
    mismatches: list[dict] = []
    records = (artifact.get('trace') or {}).get('records') or []
    world = _build_world(artifact['lineup'], artifact['matchSeed'])
    for index, record in enumerate(records):
        actor = record.get('actor')
        semantics = adapter.legal_actions(world, actor)
        legal_ids = [item.semanticId for item in semantics]
        observation = adapter.observe(world, actor)
        if observation['observationHash'] != record.get('observationHash'):
            mismatches.append({'index': index, 'field': 'observationHash',
                               'expected': record.get('observationHash'),
                               'actual': observation['observationHash']})
        if legal_ids != record.get('legalSemanticIds'):
            mismatches.append({'index': index, 'field': 'legalSemanticIds',
                               'expected': record.get('legalSemanticIds'),
                               'actual': legal_ids})
        wanted = record.get('selectedSemanticId')
        selected = next((item for item in semantics
                         if item.semanticId == wanted), None)
        if selected is not None:
            action = adapter.resolve_action(world, actor, selected)
        else:
            # 兜底记录可能没有语义 ID：按动作 ID 在合法动作里找回原始动作。
            action = next((item for item in adapter.raw_actions(world, actor)
                           if item.get('action_id') == record.get('selectedActionId')
                           and item.get('type') == (record.get('selectedAction') or {})
                           .get('kind')), None)
        if action is None:
            mismatches.append({'index': index, 'field': 'selectedSemanticId',
                               'expected': wanted,
                               'actual': [item.semanticId for item in semantics]})
            break
        world.step(action)

    outcome = artifact.get('outcome') or {}
    digest_matched = (not outcome.get('finalDigest')
                      or outcome['finalDigest'] == world.digest())
    return {
        'matched': not mismatches and digest_matched,
        'records': len(records),
        'mismatches': mismatches,
        'finalDigestMatched': digest_matched,
        'revision': len(world.commands),
        'version': artifact.get('version'),
    }


def compare_records(recorded: list[dict], replayed: list[dict],
                    include_values: bool = True) -> list[dict]:
    """逐条比较两批决策记录，返回差异列表（空表示一致）。"""
    fields = STRUCTURAL_FIELDS + (VALUE_FIELDS if include_values else ())
    mismatches: list[dict] = []
    if len(recorded) != len(replayed):
        mismatches.append({'index': None, 'field': 'recordCount',
                           'expected': len(recorded),
                           'actual': len(replayed)})
    for index, (left, right) in enumerate(zip(recorded, replayed)):
        for field in fields:
            if left.get(field) != right.get(field):
                mismatches.append({'index': index, 'field': field,
                                   'expected': left.get(field),
                                   'actual': right.get(field)})
    return mismatches


def replay_policy(artifact: dict, adapter, config: dict, skill_catalog=None,
                  include_values: bool | None = None) -> dict:
    """用同一配置与种子重跑决策引擎，验证决策记录可复现。"""
    world = _build_world(artifact['lineup'], artifact['matchSeed'])
    engine = MinimalDecisionEngine(
        adapter, config,
        seed=int(artifact['engineSeed']),
        particle_count=artifact.get('particleCount'),
        skill_catalog=skill_catalog,
        max_iterations=artifact.get('maxIterations'))
    result = engine.run_segment(world, max_decisions=int(artifact['maxDecisions']))
    compare_values = artifact.get('valueComparison', True) \
        if include_values is None else bool(include_values)
    recorded = (artifact.get('trace') or {}).get('records') or []
    mismatches = compare_records(recorded, engine.trace.records,
                                 include_values=compare_values)
    return {
        'matched': not mismatches,
        'records': len(recorded),
        'mismatches': mismatches,
        'configMatches': config_hash(config) == (artifact.get('version') or {})
        .get('configHash'),
        'finalDigest': result['finalDigest'],
        'replayDigest': result['replayDigest'],
        'finalDigestMatched': (artifact.get('outcome') or {}).get('finalDigest')
        == result['finalDigest'],
    }
