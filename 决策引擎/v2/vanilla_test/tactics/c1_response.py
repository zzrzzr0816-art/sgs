"""C1：单体攻击的响应分支生成。

把“是否有闪 / 是否使用闪 / 使用后结构变化”拆成三个独立字段，
并由同一组粒子给出可用性，避免把三者压成一个命中率。
"""
from __future__ import annotations

from .belief import BeliefState
from .branches import (Branch, ResponseOption, ResponsePolicy,
                       lethal_route_exists)


def branches(actor: str, target: str, required: str, damage: int,
             target_hp: int, target_hand: int, team_side: str,
             belief: BeliefState, policy: ResponsePolicy | None = None,
             remaining_damage_options: list[int] | None = None,
             prefix: str = 'c1') -> list[Branch]:
    policy = policy or ResponsePolicy()
    groups = {'respond': [], 'take': []}
    for item in belief.particles:
        available = (item.hands.get(target) or {}).get(required, 0) > 0
        will = policy.will_respond(target, required, {'available': available,
                                                      'hp': target_hp,
                                                      'hand': target_hand})
        key = 'respond' if (available and will) else 'take'
        groups[key].append((item.particle_id, item.weight, available))

    result = []
    for key, members in groups.items():
        if not members:
            continue
        weight = sum(weight for _, weight, _ in members)
        responded = key == 'respond'
        hp_after = target_hp if responded else max(0, target_hp - damage)
        hand_after = max(0, target_hand - 1) if responded else target_hand
        available_any = any(available for _, _, available in members)
        option = ResponseOption(
            seat=target, required=required, available=available_any,
            will_respond=responded,
            consumed=(required,) if responded else (),
            damage=0 if responded else damage,
            hp_before=target_hp, hp_after=hp_after,
            hand_before=target_hand, hand_after=hand_after,
            team_side=team_side)
        consumed = {required: 1} if responded else {}
        result.append(Branch(
            branch_id=f'{prefix}-{target}-{key}', kind='single_attack',
            weight=round(weight, 12), options=(option,),
            particles=tuple((pid, weight) for pid, weight, _ in members),
            enemy_damage=0 if responded or team_side != 'enemy' else damage,
            ally_damage=0 if responded or team_side != 'ally' else damage,
            enemy_resources_consumed=consumed if team_side == 'enemy' else {},
            ally_resources_consumed=consumed if team_side == 'ally' else {},
            state_delta={'targets': {target: {'hp': hp_after,
                                              'hand': hand_after}}},
            next_context={
                'targetDefense': hand_after,
                'killable': hp_after > 0 and lethal_route_exists(
                    hp_after, remaining_damage_options or []),
                'dead': hp_after <= 0,
                'attacker': actor}))
    return result


def apply_branch(belief: BeliefState, branch: Branch) -> BeliefState:
    """按分支内粒子身份消耗响应牌，返回更新后的信念（供下一刀使用）。"""
    removals: dict[str, dict[str, int]] = {}
    for option in branch.options:
        if option.consumed:
            removals.setdefault(option.seat, {})
            removals[option.seat][option.required] = 1
    selected = {pid: weight for pid, weight in branch.particles}
    subset = tuple(item for item in belief.particles
                   if item.particle_id in selected)
    updated = BeliefState(particles=subset, hand_sizes=belief.hand_sizes,
                          known=belief.known, pool_counts=belief.pool_counts,
                          response_history=belief.response_history)
    return updated.consume(removals)
