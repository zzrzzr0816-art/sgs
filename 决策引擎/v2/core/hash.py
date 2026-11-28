"""W03 状态哈希：Observation / Information Set / Belief / Configuration。

所有哈希都是规范化 JSON 的 SHA-256，保证稳定、可复现、与键顺序无关。
Observation 与 Information Set 哈希会拒绝敌方私有手牌，防止隐藏信息进入策略输入。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .config import config_hash as _config_hash
from .errors import EngineError, ErrorCode, observation_leak

OBSERVATION_SCHEMA = 'observable/1.0'


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def hash_value(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()


def _require_observation(observation: Any) -> dict:
    if not isinstance(observation, dict):
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          f'observation must be an object, got {type(observation).__name__}',
                          path='observation')
    if observation.get('schema_version') != OBSERVATION_SCHEMA:
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          f'unsupported observation schema {observation.get("schema_version")!r}',
                          path='observation.schema_version')
    if 'viewer' not in observation or not isinstance(observation.get('players'), dict):
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          'observation requires viewer and players',
                          path='observation')
    return observation


def viewer_team(observation: dict) -> Any:
    identity = observation.get('identity') or {}
    if 'team_id' in identity:
        return identity['team_id']
    viewer = observation['viewer']
    return observation['players'][viewer]['team']


def assert_no_enemy_private_cards(observation: dict) -> None:
    """观察中不得出现敌方手牌实体；仅允许手牌数量。"""
    team = viewer_team(observation)
    for pid, player in observation['players'].items():
        if player.get('team') == team:
            continue
        if 'hand' in player:
            raise observation_leak(
                'enemy private hand is present in observation',
                field=f'players.{pid}.hand',
                details={'viewer': observation.get('viewer'), 'enemy': pid})


def observation_hash(observation: dict) -> str:
    obs = _require_observation(observation)
    assert_no_enemy_private_cards(obs)
    return hash_value(obs)


def information_set_hash(observation: dict) -> str:
    """策略可见信息集哈希；剔除观察自身的缓存哈希字段，语义与观察一致。"""
    obs = _require_observation(observation)
    assert_no_enemy_private_cards(obs)
    payload = {key: value for key, value in obs.items() if key != 'observationHash'}
    return hash_value(payload)


def belief_hash(belief: dict) -> str:
    """信念哈希：只包含公开语义字段，忽略隐藏世界句柄与粒子顺序。"""
    if not isinstance(belief, dict):
        raise EngineError(ErrorCode.INVALID_PARTICLE,
                          f'belief must be an object, got {type(belief).__name__}',
                          path='belief')
    particles = belief.get('particles')
    if not isinstance(particles, list) or not particles:
        raise EngineError(ErrorCode.INVALID_PARTICLE, 'belief requires particles',
                          path='belief.particles')
    rows = []
    seen = set()
    for index, particle in enumerate(particles):
        if not isinstance(particle, dict):
            raise EngineError(ErrorCode.INVALID_PARTICLE,
                              f'particle must be an object, got {type(particle).__name__}',
                              path=f'belief.particles[{index}]')
        particle_id = particle.get('particleId')
        if not particle_id:
            raise EngineError(ErrorCode.INVALID_PARTICLE, 'particleId is required',
                              path=f'belief.particles[{index}].particleId')
        if particle_id in seen:
            raise EngineError(ErrorCode.INVALID_PARTICLE,
                              f'duplicate particleId {particle_id!r}',
                              path=f'belief.particles[{index}].particleId')
        seen.add(particle_id)
        weight = particle.get('weight')
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            raise EngineError(ErrorCode.INVALID_PARTICLE, 'particle weight must be numeric',
                              path=f'belief.particles[{index}].weight')
        rows.append({
            'particleId': particle_id,
            'weight': weight,
            'seed': particle.get('seed'),
            'generation': particle.get('generation'),
        })
    payload = {
        'observationHash': belief.get('observationHash'),
        'beliefVersion': belief.get('beliefVersion'),
        'ess': belief.get('ess'),
        'normalized': belief.get('normalized'),
        'particles': sorted(rows, key=lambda row: str(row['particleId'])),
    }
    return hash_value(payload)


def configuration_hash(config: dict) -> str:
    return _config_hash(config)
