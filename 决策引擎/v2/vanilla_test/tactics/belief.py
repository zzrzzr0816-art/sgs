"""粒子信念：隐藏信息的唯一来源。

设计约束（来自接口规范）：
- 所有可用性判定都来自同一组粒子，不做独立概率相乘；
- 分支合并时保留粒子身份与条件权重，不把多个隐藏世界合成一个虚构世界；
- 消耗响应牌后必须能产出“更新后的信念”，供第二刀、第三刀使用。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Particle:
    particle_id: str
    weight: float
    hands: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass(frozen=True)
class BeliefState:
    particles: tuple[Particle, ...] = ()
    hand_sizes: dict[str, int] = field(default_factory=dict)
    known: dict[str, tuple[str, ...]] = field(default_factory=dict)
    pool_counts: dict[str, int] = field(default_factory=dict)
    response_history: dict[str, dict[str, int]] = field(default_factory=dict)

    # ---- 构造 -----------------------------------------------------------
    @classmethod
    def from_spec(cls, particles: list[dict], hand_sizes: dict[str, int] | None,
                  known: dict[str, list[str]] | None = None,
                  pool_counts: dict[str, int] | None = None,
                  history: dict[str, dict[str, int]] | None = None,
                  ) -> 'BeliefState':
        items = tuple(Particle(str(item['id']), float(item['weight']),
                               {seat: dict(counts) for seat, counts
                                in (item.get('hands') or {}).items()})
                      for item in particles)
        total = sum(item.weight for item in items) or 1.0
        items = tuple(Particle(item.particle_id, item.weight / total, item.hands)
                      for item in items)
        return cls(particles=items,
                   hand_sizes=dict(hand_sizes or {}),
                   known={seat: tuple(names) for seat, names
                          in (known or {}).items()},
                   pool_counts=dict(pool_counts or {}),
                   response_history=dict(history or {}))

    # ---- 查询 -----------------------------------------------------------
    def availability(self, seat: str, card: str) -> float:
        return sum(item.weight for item in self.particles
                   if (item.hands.get(seat) or {}).get(card, 0) > 0)

    def holders(self, seat: str, card: str) -> list[str]:
        return [item.particle_id for item in self.particles
                if (item.hands.get(seat) or {}).get(card, 0) > 0]

    def joint(self, requirements: dict[str, str]):
        """多目标联合可用性：同一粒子内同时判定，按向量去重。"""
        buckets: dict[tuple, float] = {}
        members: dict[tuple, list[tuple[str, float]]] = {}
        for item in self.particles:
            vector = tuple(sorted(
                (seat, (item.hands.get(seat) or {}).get(card, 0) > 0)
                for seat, card in requirements.items()))
            buckets[vector] = buckets.get(vector, 0.0) + item.weight
            members.setdefault(vector, []).append((item.particle_id, item.weight))
        return [{'available': dict(vector), 'weight': round(weight, 12),
                 'particles': members[vector]}
                for vector, weight in sorted(buckets.items(),
                                             key=lambda pair: -pair[1])]

    def expected_count(self, seat: str, card: str) -> float:
        return sum(item.weight * (item.hands.get(seat) or {}).get(card, 0)
                   for item in self.particles)

    def total_cards(self) -> float:
        return sum(item.weight * sum(sum(counts.values())
                                     for counts in item.hands.values())
                   for item in self.particles)

    # ---- 更新 -----------------------------------------------------------
    def consume(self, removals: dict[str, dict[str, int]]) -> 'BeliefState':
        """按座位/牌名移除响应牌；只影响持有该牌的粒子，权重不变。"""
        particles = []
        for item in self.particles:
            hands = {seat: dict(counts) for seat, counts in item.hands.items()}
            for seat, cards in removals.items():
                for card, count in cards.items():
                    current = (hands.get(seat) or {}).get(card, 0)
                    left = max(0, current - count)
                    if left:
                        hands.setdefault(seat, {})[card] = left
                    elif seat in hands:
                        hands[seat].pop(card, None)
            particles.append(Particle(item.particle_id, item.weight, hands))
        return replace(self, particles=tuple(particles))

    # ---- 序列化 ---------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            'particles': [{'id': item.particle_id, 'weight': item.weight,
                           'hands': item.hands} for item in self.particles],
            'handSizes': self.hand_sizes, 'known': self.known,
            'poolCounts': self.pool_counts,
            'responseHistory': self.response_history,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> 'BeliefState':
        payload = json.loads(text)
        return cls.from_spec(payload['particles'], payload.get('handSizes'),
                             payload.get('known'), payload.get('poolCounts'),
                             payload.get('responseHistory'))
