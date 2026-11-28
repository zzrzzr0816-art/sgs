"""C5：群体锦囊的联合响应分支。

同一粒子内一次性判定全部目标，按可用性向量去重；队友与敌方的伤害、
资源消耗分别统计，不合并成一个净收益。
"""
from __future__ import annotations

from .belief import BeliefState
from .branches import (Branch, ResponseOption, ResponsePolicy,
                       lethal_route_exists)

SUPPORTED = {'万箭齐发': '闪', '南蛮入侵': '杀'}


def branches(actor: str, card: str, targets: list[str], damage: int,
             hp: dict[str, int], hand: dict[str, int],
             team_side: dict[str, str], belief: BeliefState,
             policy: ResponsePolicy | None = None,
             remaining_damage_options: dict[str, list[int]] | None = None,
             prefix: str = 'c5') -> list[Branch]:
    required = SUPPORTED.get(card)
    if required is None or not targets:
        return []
    policy = policy or ResponsePolicy()
    requirements = {seat: required for seat in targets}
    result = []
    for index, vector in enumerate(belief.joint(requirements)):
        available = vector['available']
        options = []
        enemy_damage = ally_damage = 0
        enemy_consumed: dict[str, int] = {}
        ally_consumed: dict[str, int] = {}
        delta = {}
        for seat in targets:
            side = team_side.get(seat, 'enemy')
            can = bool(available.get(seat))
            will = policy.will_respond(seat, required,
                                       {'available': can,
                                        'hp': hp.get(seat, 0),
                                        'hand': hand.get(seat, 0)})
            responded = can and will
            dealt = 0 if responded else damage
            hp_after = hp.get(seat, 0) if responded else max(
                0, hp.get(seat, 0) - damage)
            hand_after = max(0, hand.get(seat, 0) - 1) if responded else hand.get(
                seat, 0)
            options.append(ResponseOption(
                seat=seat, required=required, available=can,
                will_respond=responded,
                consumed=(required,) if responded else (), damage=dealt,
                hp_before=hp.get(seat, 0), hp_after=hp_after,
                hand_before=hand.get(seat, 0), hand_after=hand_after,
                team_side=side))
            if dealt:
                if side == 'enemy':
                    enemy_damage += dealt
                else:
                    ally_damage += dealt
            if responded:
                bucket = enemy_consumed if side == 'enemy' else ally_consumed
                bucket[required] = bucket.get(required, 0) + 1
            delta[seat] = {'hp': hp_after, 'hand': hand_after}
        killable = [seat for seat in targets
                    if side_of(team_side, seat) == 'enemy'
                    and delta[seat]['hp'] > 0 and lethal_route_exists(
                        delta[seat]['hp'],
                        (remaining_damage_options or {}).get(seat, []))]
        dead = [seat for seat in targets if delta[seat]['hp'] <= 0]
        result.append(Branch(
            branch_id=f'{prefix}-{card}-{index}', kind='aoe_joint',
            weight=round(vector['weight'], 12), options=tuple(options),
            particles=tuple((pid, weight)
                            for pid, weight in vector['particles']),
            enemy_damage=enemy_damage, ally_damage=ally_damage,
            enemy_resources_consumed=enemy_consumed,
            ally_resources_consumed=ally_consumed,
            state_delta={'targets': delta},
            next_context={'killableTargets': killable,
                          'deadTargets': dead,
                          'targetDefense': {seat: delta[seat]['hand']
                                            for seat in targets}}))
    return result


def side_of(team_side: dict[str, str], seat: str) -> str:
    return team_side.get(seat, 'enemy')
