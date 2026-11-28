"""分支数据结构与可替换响应策略。

分支可以按“可观察结果”合并，但必须保留内部粒子身份与权重：
`Branch.particles` 记录构成该分支的粒子及其全局权重，第二刀、第三刀据此
重新计算条件分布，而不是使用一个虚构的平均世界。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field


REQUIRED_RESPONSE = {
    '杀': '闪', '火杀': '闪', '雷杀': '闪',
    '决斗': '杀', '万箭齐发': '闪', '南蛮入侵': '杀',
}


class ResponsePolicy:
    """是否使用响应牌的策略；可替换，不写死“有则必出”的假设。"""

    name = 'USE_IF_AVAILABLE'

    def will_respond(self, seat: str, required: str, context: dict) -> bool:
        return bool(context.get('available'))


class AlwaysTakeDamage(ResponsePolicy):
    """测试用：即使有牌也不响应。"""

    name = 'NEVER_RESPOND'

    def will_respond(self, seat: str, required: str, context: dict) -> bool:
        return False


@dataclass(frozen=True)
class ResponseOption:
    seat: str
    required: str
    available: bool
    will_respond: bool
    consumed: tuple[str, ...]
    damage: int
    hp_before: int
    hp_after: int
    hand_before: int
    hand_after: int
    team_side: str

    def to_dict(self) -> dict:
        return self.__dict__ | {'consumed': list(self.consumed)}


@dataclass(frozen=True)
class Branch:
    branch_id: str
    kind: str
    weight: float
    options: tuple[ResponseOption, ...]
    particles: tuple[tuple[str, float], ...] = ()
    enemy_damage: int = 0
    ally_damage: int = 0
    enemy_resources_consumed: dict[str, int] = field(default_factory=dict)
    ally_resources_consumed: dict[str, int] = field(default_factory=dict)
    state_delta: dict = field(default_factory=dict)
    next_context: dict = field(default_factory=dict)
    resolve_error: str | None = None

    def to_dict(self) -> dict:
        return {
            'branchId': self.branch_id, 'kind': self.kind,
            'weight': round(self.weight, 12),
            'options': [item.to_dict() for item in self.options],
            'particles': [[pid, round(weight, 12)]
                          for pid, weight in self.particles],
            'enemyDamage': self.enemy_damage, 'allyDamage': self.ally_damage,
            'enemyResourcesConsumed': self.enemy_resources_consumed,
            'allyResourcesConsumed': self.ally_resources_consumed,
            'stateDelta': self.state_delta, 'nextContext': self.next_context,
            'resolveError': self.resolve_error,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_dict(cls, payload: dict) -> 'Branch':
        options = tuple(ResponseOption(
            seat=item['seat'], required=item['required'],
            available=item['available'], will_respond=item['will_respond'],
            consumed=tuple(item['consumed']), damage=item['damage'],
            hp_before=item['hp_before'], hp_after=item['hp_after'],
            hand_before=item['hand_before'], hand_after=item['hand_after'],
            team_side=item['team_side']) for item in payload['options'])
        return cls(branch_id=payload['branchId'], kind=payload['kind'],
                   weight=payload['weight'], options=options,
                   particles=tuple((pid, weight) for pid, weight
                                   in payload.get('particles') or []),
                   enemy_damage=payload.get('enemyDamage', 0),
                   ally_damage=payload.get('allyDamage', 0),
                   enemy_resources_consumed=payload.get(
                       'enemyResourcesConsumed') or {},
                   ally_resources_consumed=payload.get(
                       'allyResourcesConsumed') or {},
                   state_delta=payload.get('stateDelta') or {},
                   next_context=payload.get('nextContext') or {},
                   resolve_error=payload.get('resolveError'))


def lethal_route_exists(hp: int, damage_options: list[int]) -> bool:
    """`killable` 的严格定义：存在一条合法攻击动作，其伤害足以致死。

    `damage_options` 必须来自**当前合法动作集合**逐动作计算的伤害（已含距离
    合法性、防具减免与伤害防止），不接受“可能是 1 点伤害”这类估计。
    """
    return hp > 0 and any(damage >= hp for damage in damage_options)
