"""W07 信念权重更新与重采样。

规范 6.2：
- 归一化 `w_i / sum(w)`，`ESS = 1 / sum(w_i^2)`。
- ESS 低于粒子数的 50%（配置 `essResampleRatio`）时重采样。
- 重采样后等权，记录新旧粒子 ID。
"""
from __future__ import annotations

from ..core.errors import EngineError, ErrorCode
from ..core.rng import make_rng
from .belief_state import Belief


def _require_normalized(belief: Belief) -> None:
    if not belief.normalized:
        belief.normalize()


def update_belief(belief: Belief, likelihoods: dict[str, float],
                  config: dict | None = None) -> Belief:
    """按观测似然更新权重；就地更新并返回同一个 Belief。"""
    before_ess = belief.ess
    belief.update(likelihoods)
    belief.diagnostics['lastWeightUpdate'] = {
        'essBefore': before_ess,
        'essAfter': belief.ess,
        'particleCount': len(belief.particles),
    }
    if config is not None:
        ratio = float(config['belief']['essResampleRatio'])
        belief.diagnostics['lastWeightUpdate']['needsResample'] = belief.needs_resample(ratio)
    return belief


def _systematic_indices(weights: list[float], count: int, rng) -> list[int]:
    step = 1.0 / count
    position = rng.random() * step
    cumulative = 0.0
    indices = []
    index = 0
    for _ in range(count):
        while index < len(weights) - 1 and position >= cumulative + weights[index]:
            cumulative += weights[index]
            index += 1
        indices.append(index)
        position += step
    return indices


def _multinomial_indices(weights: list[float], count: int, rng) -> list[int]:
    return rng.choices(range(len(weights)), weights=weights, k=count)


def resample_belief(belief: Belief, config: dict, seed: int) -> Belief:
    """按当前权重重采样为等权粒子，generation+1，记录新旧 ID。"""
    _require_normalized(belief)
    count = len(belief.particles)
    weights = [float(particle['weight']) for particle in belief.particles]
    rng = make_rng(seed, 'resample', belief.generation)
    systematic = bool(config['belief']['systematicResampling'])
    indices = (_systematic_indices(weights, count, rng) if systematic
               else _multinomial_indices(weights, count, rng))
    generation = belief.generation + 1
    sources = [belief.particles[index] for index in indices]
    particles = []
    for position, source in enumerate(sources):
        particles.append({
            'particleId': f'g{generation}p{position}',
            'weight': 1.0 / count,
            'seed': int(source.get('seed', 0)) + generation,
            'generation': generation,
            'observationHash': belief.observationHash,
            'hiddenZones': {key: list(uids)
                            for key, uids in (source.get('hiddenZones') or {}).items()},
            'hiddenWorldHandle': None,
            'revision': None,
        })
    resampled = Belief(
        observationHash=belief.observationHash,
        beliefVersion=belief.beliefVersion,
        particles=particles,
        ess=float(count),
        normalized=False,
        generation=generation,
        diagnostics=dict(belief.diagnostics),
    )
    resampled.diagnostics['lastResample'] = {
        'method': 'SYSTEMATIC' if systematic else 'MULTINOMIAL',
        'sourceIds': [source['particleId'] for source in sources],
        'newIds': [particle['particleId'] for particle in particles],
        'essBefore': belief.ess,
        'generation': generation,
    }
    return resampled.normalize()


def maybe_resample(belief: Belief, config: dict, seed: int) -> Belief:
    """ESS 低于阈值时重采样；否则原样返回。"""
    _require_normalized(belief)
    ratio = float(config['belief']['essResampleRatio'])
    if not belief.needs_resample(ratio):
        belief.diagnostics['lastResample'] = None
        return belief
    if ratio < 0:
        raise EngineError(ErrorCode.CONFIG_INVALID_VALUE,
                          f'essResampleRatio must be >= 0, got {ratio}',
                          path='config.belief.essResampleRatio')
    return resample_belief(belief, config, seed)
