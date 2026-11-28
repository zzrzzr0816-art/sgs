"""W07 粒子材质化。

粒子本身只保存隐藏区的牌 ID 分配，不保存世界副本。材质化时：
1. 克隆根世界的当前状态（保留命令与事件，便于回放）。
2. 写入粒子的隐藏区分配。
3. 校验牌库守恒。
4. 把生成的隐藏世界缓存在粒子上，供同一决策内的多次评估复用。

粒子只能用于采样时的同一 Observation；观察已经变化时必须重新采样。
"""
from __future__ import annotations

from ..core.errors import EngineError, ErrorCode
from .particle_sampler import apply_hidden_zones, validate_conservation


def _particle_observation_hash(observation: dict) -> str:
    value = observation.get('observationHash')
    if not isinstance(value, str) or not value:
        raise EngineError(ErrorCode.INVALID_PARTICLE,
                          'observation requires observationHash',
                          path='materialize.observation')
    return value


def materialize(adapter, world, observation: dict, particle: dict):
    """返回该粒子对应的隐藏世界（并缓存到粒子上）。"""
    if not isinstance(particle, dict):
        raise EngineError(ErrorCode.INVALID_PARTICLE,
                          f'particle must be an object, got {type(particle).__name__}')
    if 'hiddenZones' not in particle:
        raise EngineError(ErrorCode.INVALID_PARTICLE,
                          'particle requires hiddenZones',
                          details={'particleId': particle.get('particleId')})
    expected = _particle_observation_hash(observation)
    if particle.get('observationHash') != expected:
        raise EngineError(ErrorCode.INVALID_PARTICLE,
                          'particle belongs to a different observation',
                          path='materialize.observationHash',
                          details={'particleId': particle.get('particleId'),
                                   'particleObservation': particle.get('observationHash'),
                                   'currentObservation': expected})
    cached = particle.get('hiddenWorldHandle')
    if cached is not None and particle.get('revision') == (
            observation.get('publicState') or {}).get('revision'):
        return cached

    handle = adapter.clone_world(world)
    apply_hidden_zones(handle, particle['hiddenZones'])
    validate_conservation(handle)
    particle['hiddenWorldHandle'] = handle
    particle['revision'] = (observation.get('publicState') or {}).get('revision')
    return handle


def materialize_all(adapter, world, observation: dict, belief) -> list:
    return [materialize(adapter, world, observation, particle)
            for particle in belief.particles]
