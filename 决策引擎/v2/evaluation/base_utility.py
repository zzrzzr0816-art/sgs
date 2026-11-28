"""W09 基础局面价值（BaseUtility）。

严格对应规范 7.2：

- 终局：`V_T = +1 / -1 / 0`。
- 非终局：计数特征 `z_A, z_H, z_C, z_E, z_I, z_D` 全部归一化到 [-1, 1]，
  `U0 = Σ w_k z_k`，`BaseUtility = 0.95 * tanh(2 * U0)`。
- `z_D = P(敌方即将死亡) - P(我方即将死亡)`，不做敌我死亡概率相乘。

除六个计数型特征外，另加 `z_Q` 手牌质量：只比“张数”会让制衡、武圣这类
交换/改造手牌的技能在一步估值里增量为 0（换进好牌与换出废牌同权）。
`z_Q` 用牌的用途宽度给每张手牌定值，再按固定参考量归一化两队质量总和，
因此换牌动作即使不改变张数也会改变评价。

技能协同（W10）仍不在此处；评价为 [-0.95, 0.95]，保证终局奖励恒占优。
"""
from __future__ import annotations

import math
from typing import Any

from ..core.errors import EngineError, ErrorCode

TEAM_INDEX = {'A': 0, 'B': 1}
# 规范 7.2 的公式常量（不属于配置项）。
BASE_UTILITY_SCALE = 0.95
BASE_UTILITY_GAIN = 2.0
DEATH_THREAT_HP = 1

FEATURE_WEIGHTS = (
    ('aliveWeight', 'zA'),
    ('hpWeight', 'zH'),
    ('cardWeight', 'zC'),
    ('equipmentWeight', 'zE'),
    ('initiativeWeight', 'zI'),
    ('deathThreatWeight', 'zD'),
    ('resourceWeight', 'zQ'),
)

# 牌的用途宽度：1.0 = 任何局面都能兑现（救援/翻盘），0.3 = 只能等特定时机。
# 这是牌的固有属性，与当前局面无关，因此不随对局阶段变化，也不是可调策略权重。
CARD_ROLE_VALUE = {
    '桃': 1.0,
    '无懈可击': 0.9,
    '无中生有': 0.85,
    '顺手牵羊': 0.75,
    '过河拆桥': 0.7,
    '万箭齐发': 0.65,
    '乐不思蜀': 0.65,
    '杀': 0.6,
    '火杀': 0.6,
    '雷杀': 0.6,
    '南蛮入侵': 0.6,
    '兵粮寸断': 0.6,
    '决斗': 0.55,
    '火攻': 0.55,
    '水淹七军': 0.55,
    '铁索连环': 0.55,
    '酒': 0.5,
    '五谷丰登': 0.5,
    '借刀杀人': 0.5,
}
EQUIPMENT_ROLE_VALUE = 0.5
DEFAULT_ROLE_VALUE = 0.3
# 归一化参考：稳定局面下每队约 6 张手牌、平均用途宽度 0.6。
# 用固定参考量而不是两队总量之比，避免“对手空手”时一张牌就占满整个特征。
REFERENCE_HAND_CARDS = 6.0
REFERENCE_CARD_VALUE = 0.6
REFERENCE_HAND_QUALITY = REFERENCE_HAND_CARDS * REFERENCE_CARD_VALUE


def _team_index(team: Any) -> int:
    if isinstance(team, str) and team in TEAM_INDEX:
        return TEAM_INDEX[team]
    if isinstance(team, int) and not isinstance(team, bool) and team in (0, 1):
        return team
    raise EngineError(ErrorCode.INTERNAL_ERROR, f'unknown team {team!r}',
                      path='baseUtility.rootTeam')


def _clamp(value: float) -> float:
    return max(-1.0, min(1.0, value))


def _team_players(world, team_index: int) -> list:
    return [player for player in world.players.values() if int(player.team) == team_index]


def _ratio_difference(left: float, right: float) -> float:
    total = left + right
    if total <= 0:
        return 0.0
    return _clamp((left - right) / total)


def _alive_difference(world, root_index: int) -> float:
    root_alive = sum(1 for player in _team_players(world, root_index) if player.alive)
    enemy_alive = sum(1 for player in _team_players(world, 1 - root_index) if player.alive)
    return _clamp((root_alive - enemy_alive) / 2.0)


def _hp_difference(world, root_index: int) -> float:
    def team_hp_ratio(team_index: int) -> float:
        players = _team_players(world, team_index)
        maximum = sum(max(player.max_hp, 0) for player in players)
        if maximum <= 0:
            return 0.0
        current = sum(max(player.hp, 0) for player in players)
        return max(0.0, min(1.0, current / maximum))
    return _clamp(team_hp_ratio(root_index) - team_hp_ratio(1 - root_index))


def _card_difference(world, root_index: int) -> float:
    def team_cards(team_index: int) -> float:
        return float(sum(len(world.cards_in(player.player_id, '手牌'))
                         for player in _team_players(world, team_index)))
    return _ratio_difference(team_cards(root_index), team_cards(1 - root_index))


def _equipment_difference(world, root_index: int) -> float:
    def team_equipment(team_index: int) -> float:
        return float(sum(len(world.cards_in(player.player_id, '装备区的牌'))
                         for player in _team_players(world, team_index)))
    return _ratio_difference(team_equipment(root_index), team_equipment(1 - root_index))


def _initiative_difference(world, root_index: int) -> float:
    actor = world.turn_state.get('actor')
    if actor is None or actor not in world.players:
        return 0.0
    return 1.0 if int(world.players[actor].team) == root_index else -1.0


def _death_threat(world, team_index: int) -> float:
    """该队“即将死亡”的经验概率：存活且体力 <= 1 的成员占比。"""
    alive = [player for player in _team_players(world, team_index) if player.alive]
    if not alive:
        return 0.0
    threatened = sum(1 for player in alive if player.hp <= DEATH_THREAT_HP)
    return threatened / len(alive)


def _death_threat_difference(world, root_index: int) -> float:
    return _clamp(_death_threat(world, 1 - root_index) - _death_threat(world, root_index))


def _card_role_value(card) -> float:
    name = getattr(card, 'printed_name', None)
    if name in CARD_ROLE_VALUE:
        return CARD_ROLE_VALUE[name]
    if getattr(card, 'category', None) in ('武器', '防具', '坐骑', '宝物', '装备牌'):
        return EQUIPMENT_ROLE_VALUE
    return DEFAULT_ROLE_VALUE


def _team_hand_quality(world, team_index: int) -> float:
    """该队存活成员手牌质量之和；每张牌按用途宽度计分（0.3..1.0）。"""
    total = 0.0
    for player in _team_players(world, team_index):
        if not player.alive:
            continue
        for uid in world.cards_in(player.player_id, '手牌'):
            card = world.cards.get(uid)
            if card is not None:
                total += _card_role_value(card)
    return total


def _hand_quality_difference(world, root_index: int) -> float:
    # 总量差除以固定参考量：增加一张低价值牌仍应略微提升资源，
    # “废牌换好牌”在张数不变时也能体现为质量差上升。
    difference = (_team_hand_quality(world, root_index)
                  - _team_hand_quality(world, 1 - root_index))
    return _clamp(difference / REFERENCE_HAND_QUALITY)


def evaluate_features(world, root_team: Any, config: dict) -> dict:
    """返回七个归一化特征、加权和与最终价值；用于日志与方向测试。"""
    root_index = _team_index(root_team)
    features = {
        'zA': _alive_difference(world, root_index),
        'zH': _hp_difference(world, root_index),
        'zC': _card_difference(world, root_index),
        'zE': _equipment_difference(world, root_index),
        'zI': _initiative_difference(world, root_index),
        'zD': _death_threat_difference(world, root_index),
        'zQ': _hand_quality_difference(world, root_index),
    }
    weights = config['evaluation']
    weighted = 0.0
    for weight_key, feature_key in FEATURE_WEIGHTS:
        weighted += float(weights[weight_key]) * features[feature_key]
    return {
        'features': features,
        'weights': {weight_key: float(weights[weight_key])
                    for weight_key, _ in FEATURE_WEIGHTS},
        'weighted': weighted,
    }


def evaluate_world(world, root_team: Any, config: dict) -> float:
    if world.match_state['ended']:
        winner = world.match_state.get('winner')
        if winner is None:
            return 0.0
        return 1.0 if int(winner) == _team_index(root_team) else -1.0
    weighted = evaluate_features(world, root_team, config)['weighted']
    return _clamp(BASE_UTILITY_SCALE * math.tanh(BASE_UTILITY_GAIN * weighted))


# 终局势能：必须大于任意非终局势能，否则“现在就能赢”会在局部比较里
# 输给“继续积累优势”。这是结构性常量，不是策略权重。
POTENTIAL_GAIN = BASE_UTILITY_SCALE * BASE_UTILITY_GAIN
POTENTIAL_TERMINAL = 4.0


def utility_potential(world, root_team: Any, config: dict) -> float:
    """未饱和的势能，用于比较动作之间的局部得失。

    `evaluate_world` 的 tanh 在局面已经明显偏向一方时被压到 ±0.95 附近，
    那里任意动作的叶值差都趋近 0：落后方会把“再掉 1 点体力”和“不行动”
    看成等价，于是停止进攻与防守。局部取舍改用 tanh 在原点处的斜率
    （`0.95 × 2 = 1.9`）乘加权特征和，既保持与既有成本标尺一致，
    又不会在极端局面把差值压平。终局与搜索叶值仍用规范规定的 tanh 形式。
    """
    if world.match_state['ended']:
        winner = world.match_state.get('winner')
        if winner is None:
            return 0.0
        return (POTENTIAL_TERMINAL if int(winner) == _team_index(root_team)
                else -POTENTIAL_TERMINAL)
    weighted = evaluate_features(world, root_team, config)['weighted']
    return POTENTIAL_GAIN * weighted
