"""W07 粒子生成与牌库守恒。

生成规则（对应规范 6.1）：

1. 以观察者可见区域为“已知牌”：自己与队友手牌、装备区、判定区、弃牌堆、
   处理区以外的公开区、已移出对局的牌。
2. 隐藏区包括：敌方手牌、摸牌堆、特殊区、处理区。它们的内容对观察者未知，
   只公开数量。
3. 未知牌池 = 全部实体牌 - 已知牌，**不读取真实敌方手牌的具体归属**。
4. 每个粒子对未知牌池做一次置换，再按各隐藏区的原始数量切分。
5. 校验每张实体牌恰好出现一次（牌库守恒）。
6. 先验等权；权重更新与重采样由 `belief_update` 负责。

粒子不持有世界副本，只在 materialize 时按需生成，避免每次决策复制大量世界。
"""
from __future__ import annotations

import math

from ..core.errors import EngineError, ErrorCode
from ..core.hash import observation_hash
from ..core.rng import make_rng, particle_seed, zone_sort_key
from .belief_state import Belief

BELIEF_VERSION = 'w07-pool-permutation'
HIDDEN_ZONES = frozenset({'HAND', 'DRAW_PILE', 'SPECIAL_ZONE', 'PROCESSING'})
# 少于该粒子数时报告采样不足（规范 6.2：粒子数不足以代表重要牌型必须报告）。
MIN_REPRESENTATIVE_PARTICLES = 8


def _require_player(world, observer_id: str) -> None:
    if observer_id not in world.players:
        raise EngineError(ErrorCode.INVALID_PARTICLE,
                          f'unknown observer {observer_id!r}', path='belief.observerId')


def _is_visible_hand(world, observer_id: str, owner: str) -> bool:
    if owner == observer_id:
        return True
    if owner not in world.players:
        return False
    if not world.PROFILE.get('teammate_hand_visibility', True):
        return False
    return world.players[owner].team == world.players[observer_id].team


def knowledge_partition(world, observer_id: str) -> dict:
    """把当前世界拆成“已知牌”和“隐藏区数量”。

    只读取区域归属，不读取隐藏区内部牌面对策略的意义；返回的隐藏区只保留数量。
    """
    _require_player(world, observer_id)
    known: list[str] = []
    hidden: dict[tuple, int] = {}
    seen: set[str] = set()
    for key, uids in sorted(world.zones.items(), key=lambda item: zone_sort_key(item[0])):
        zone, owner, special = key
        if not uids:
            continue
        if zone in HIDDEN_ZONES:
            if zone == 'HAND' and owner and _is_visible_hand(world, observer_id, owner):
                for uid in uids:
                    if uid in seen:
                        raise EngineError(ErrorCode.INVALID_PARTICLE,
                                          f'card {uid} appears in multiple zones',
                                          path=f'belief.zones.{key}')
                    seen.add(uid)
                    known.append(uid)
            else:
                hidden[key] = len(uids)
            continue
        for uid in uids:
            if uid in seen:
                raise EngineError(ErrorCode.INVALID_PARTICLE,
                                  f'card {uid} appears in multiple zones',
                                  path=f'belief.zones.{key}')
            seen.add(uid)
            known.append(uid)

    all_cards = set(world.cards)
    unknown = all_cards - seen
    accounted = len(known) + sum(hidden.values())
    if accounted != len(all_cards) or len(unknown) != sum(hidden.values()):
        raise EngineError(ErrorCode.INVALID_PARTICLE,
                          'card conservation violated before sampling',
                          path='belief.conservation',
                          details={'allCards': len(all_cards),
                                   'knownCards': len(known),
                                   'hiddenCards': sum(hidden.values()),
                                   'unknownCards': len(unknown)})
    if set(known) & unknown:
        raise EngineError(ErrorCode.INVALID_PARTICLE,
                          'known and hidden card sets overlap',
                          path='belief.conservation')
    return {'known': sorted(known), 'hiddenCounts': hidden, 'unknownPool': sorted(unknown)}


def validate_conservation(world) -> None:
    """每张实体牌必须恰好位于一个区域一次。"""
    seen: dict[str, tuple] = {}
    for key, uids in world.zones.items():
        for uid in uids:
            if uid in seen:
                raise EngineError(ErrorCode.INVALID_PARTICLE,
                                  f'card {uid} duplicated in {key} and {seen[uid]}',
                                  path='belief.conservation')
            if uid not in world.cards:
                raise EngineError(ErrorCode.INVALID_PARTICLE,
                                  f'unknown card {uid} in zone {key}',
                                  path='belief.conservation')
            seen[uid] = key
    missing = set(world.cards) - set(seen)
    if missing:
        raise EngineError(ErrorCode.INVALID_PARTICLE,
                          f'{len(missing)} cards are not in any zone',
                          path='belief.conservation',
                          details={'sample': sorted(missing)[:5]})


def apply_hidden_zones(world, hidden_zones: dict) -> None:
    for key, uids in hidden_zones.items():
        if key not in world.zones:
            raise EngineError(ErrorCode.INVALID_PARTICLE,
                              f'particle references unknown zone {key}',
                              path='belief.hiddenZones')
        world.zones[key] = list(uids)


def _undersampled(count: int) -> tuple[bool, str | None]:
    if count < MIN_REPRESENTATIVE_PARTICLES:
        return True, (f'particleCount={count} below representative minimum '
                      f'{MIN_REPRESENTATIVE_PARTICLES}')
    return False, None


def sample_belief(world, observer_id: str, config: dict, seed: int,
                  count: int | None = None, generation: int = 0) -> Belief:
    """生成归一化粒子集合；不复制真实敌方手牌归属。"""
    _require_player(world, observer_id)
    particle_count = int(count if count is not None else config['belief']['particleCount'])
    if particle_count < 1:
        raise EngineError(ErrorCode.INVALID_PARTICLE,
                          f'particleCount must be >= 1, got {particle_count}')

    partition = knowledge_partition(world, observer_id)
    pool = list(partition['unknownPool'])
    hidden_keys = sorted(partition['hiddenCounts'], key=zone_sort_key)
    observed_hash = observation_hash(world.observe(observer_id))

    particles = []
    for index in range(particle_count):
        particle_random = make_rng(particle_seed(seed, index, generation), 'hidden-zones')
        shuffled = list(pool)
        particle_random.shuffle(shuffled)
        hidden_zones: dict[tuple, list[str]] = {}
        offset = 0
        for key in hidden_keys:
            size = partition['hiddenCounts'][key]
            hidden_zones[key] = shuffled[offset:offset + size]
            offset += size
        particles.append({
            'particleId': f'g{generation}p{index}',
            'weight': 1.0 / particle_count,
            'seed': particle_seed(seed, index, generation),
            'generation': generation,
            'observationHash': observed_hash,
            'hiddenZones': hidden_zones,
            'hiddenWorldHandle': None,
            'revision': None,
        })

    undersampled, reason = _undersampled(particle_count)
    belief = Belief(
        observationHash=observed_hash,
        beliefVersion=BELIEF_VERSION,
        particles=particles,
        ess=float(particle_count),
        normalized=False,
        generation=generation,
        diagnostics={
            'strategy': 'UNKNOWN_POOL_PERMUTATION',
            'knownCardCount': len(partition['known']),
            'unknownCardCount': len(pool),
            'hiddenZoneCounts': {str(key): size
                                 for key, size in partition['hiddenCounts'].items()},
            'undersampled': undersampled,
            'undersampledReason': reason,
        },
    )
    belief.normalize()
    return belief


def uniformly_weighted(belief: Belief) -> bool:
    """是否所有粒子等权（重采样后应恒为真）。"""
    if not belief.particles:
        return False
    expected = 1.0 / len(belief.particles)
    return all(math.isclose(particle['weight'], expected, rel_tol=0.0, abs_tol=1e-12)
               for particle in belief.particles)
