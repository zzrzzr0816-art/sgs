"""W06 最小信念上下文；W07 会在此之上增加权重更新、ESS 与重采样。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..core.errors import EngineError, ErrorCode
from ..core.hash import belief_hash


@dataclass
class Belief:
    observationHash: str
    beliefVersion: str
    particles: list[dict]
    ess: float
    normalized: bool = False
    generation: int = 0
    diagnostics: dict[str, Any] = field(default_factory=dict)

    def normalize(self) -> 'Belief':
        if not self.particles:
            raise EngineError(ErrorCode.INVALID_PARTICLE, 'belief has no particles')
        total = sum(float(particle['weight']) for particle in self.particles)
        if total <= 0:
            raise EngineError(ErrorCode.INVALID_PARTICLE,
                              f'particle weights must sum to a positive value, got {total}')
        for particle in self.particles:
            particle['weight'] = float(particle['weight']) / total
        weights = [float(particle['weight']) for particle in self.particles]
        self.ess = 1.0 / sum(weight * weight for weight in weights)
        self.normalized = True
        return self

    def update(self, likelihoods: dict[str, float]) -> 'Belief':
        """按粒子似然乘权并重新归一。"""
        if not self.normalized:
            self.normalize()
        ids = {particle['particleId'] for particle in self.particles}
        missing = ids - set(likelihoods)
        extra = set(likelihoods) - ids
        if missing or extra:
            raise EngineError(ErrorCode.INVALID_PARTICLE,
                              'likelihood keys must match particle ids',
                              path='belief.likelihoods',
                              details={'missing': sorted(missing), 'unknown': sorted(extra)})
        for particle in self.particles:
            value = likelihoods[particle['particleId']]
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise EngineError(ErrorCode.INVALID_PARTICLE,
                                  'likelihood must be a number',
                                  details={'particleId': particle['particleId']})
            if value < 0 or value != value or value in (float('inf'),):
                raise EngineError(ErrorCode.INVALID_PARTICLE,
                                  'likelihood must be finite and non-negative',
                                  details={'particleId': particle['particleId'],
                                           'value': value})
            particle['weight'] = float(particle['weight']) * float(value)
        self.normalized = False
        return self.normalize()

    def needs_resample(self, ratio: float) -> bool:
        return self.ess < float(ratio) * len(self.particles)

    def ids(self) -> list[str]:
        return [particle['particleId'] for particle in self.particles]

    def to_dict(self) -> dict:
        return {
            'observationHash': self.observationHash,
            'beliefVersion': self.beliefVersion,
            'particles': [
                {
                    'particleId': particle['particleId'],
                    'weight': particle['weight'],
                    'seed': particle.get('seed'),
                    'generation': particle.get('generation', self.generation),
                }
                for particle in self.particles
            ],
            'ess': self.ess,
            'normalized': self.normalized,
            'generation': self.generation,
            'diagnostics': dict(self.diagnostics),
        }

    def hash(self) -> str:
        return belief_hash(self.to_dict())
