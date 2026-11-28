"""W11 动态资源边际价值。

规范 7.3：

    MV(r | I) = V_base(I | r 可用) - V_base(I | r 不可用)

「r 不可用」只能通过动作约束表达：从合法动作集合中剔除依赖 r 的动作，
不修改真实规则状态，也不修改真实世界。

执行顺序：

1. 从动作语义提取资源前置条件（牌、技能使用次数、标记）。
2. 查找依赖该资源的合法动作。
3. 用同一组粒子与同一随机种子做对照模拟，得到收益差。
4. 保存资源价值及其置信信息（均值、标准差、逐粒子差值和胜负平计数）。
5. 资源价值只用于叶节点评估和候选动作排序，不写成卡牌永久分数。
"""
from __future__ import annotations

import json
import statistics

from ..core.errors import EngineError, ErrorCode

RESOURCE_VALUE_MIN = 0.0
RESOURCE_VALUE_MAX = 2.0
CARD_RESOURCE_TYPES = frozenset({'CARD'})
CONSUMING_KINDS = frozenset({'USE_CARD', 'USE_WEAPON_CARD', 'ACTIVATE_SKILL',
                             'RESPOND', 'PAY_COST', 'DISCARD', 'FOLLOWUP_SLASH',
                             'SELECT_CARD', 'REVEAL_CARD'})
_CHOICE_PREFIX = 'answer:'


def _resource(resource_type: str, resource_id: str, **detail) -> dict:
    return {'resourceType': resource_type, 'resourceId': resource_id, **detail}


def _choice_card(semantic, known_cards) -> str | None:
    """CHOOSE 的答案若是实体牌（如拼点提交牌），它就是被占用的资源。

    只有答案能在已知牌实例集合中命中时才认定为牌，避免把选项标签
    误判成卡牌资源。
    """
    if semantic.kind != 'CHOOSE' or known_cards is None:
        return None
    option = semantic.optionId or ''
    if not option.startswith(_CHOICE_PREFIX):
        return None
    payload = option[len(_CHOICE_PREFIX):]
    try:
        answer = json.loads(payload)
    except json.JSONDecodeError:
        return None
    if isinstance(answer, str) and answer in known_cards:
        return answer
    return None


def action_resources(semantic, skill_catalog=None, known_cards=None) -> list[dict]:
    """动作依赖的资源：实体牌、技能使用次数、标记。"""
    resources: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(resource):
        key = (resource['resourceType'], resource['resourceId'])
        if key in seen:
            return
        seen.add(key)
        resources.append(resource)

    for cost in semantic.declaredCosts:
        add(_resource(cost.resourceType, cost.resourceId, costType='DECLARED',
                      quantity=cost.quantity, irreversible=cost.irreversible))
    if semantic.kind in CONSUMING_KINDS:
        for card_id in semantic.cardIds:
            add(_resource('CARD', card_id, costType='MATERIAL'))
    chosen_card = _choice_card(semantic, known_cards)
    if chosen_card is not None:
        add(_resource('CARD', chosen_card, costType='CHOICE'))
    if semantic.kind == 'ACTIVATE_SKILL' and semantic.skillId:
        add(_resource('SKILL_USE', semantic.skillId, skillName=None))
        if skill_catalog is not None:
            skill = skill_catalog.skill(semantic.skillId)
            for cost in (skill or {}).get('costs', []):
                if cost.get('op') == 'ADD_MARK' and isinstance(cost.get('mark'), str):
                    add(_resource('MARK', cost['mark'], delta=cost.get('value'),
                                  skillId=semantic.skillId))
    return resources


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _clamp(value: float) -> float:
    return max(RESOURCE_VALUE_MIN, min(RESOURCE_VALUE_MAX, value))


def _plan_values(action_ids: list[str], per_particle_values: dict) -> list[float]:
    """多个动作共享同一粒子时取各粒子上的最优，避免用不同粒子混合比较。"""
    series = [per_particle_values[action_id] for action_id in action_ids]
    length = max((len(item) for item in series), default=0)
    values = []
    for index in range(length):
        candidates = [item[index] for item in series
                      if index < len(item) and item[index] is not None]
        if candidates:
            values.append(max(candidates))
    return values


def compute_marginals(actions: list, per_particle_values: dict[str, list],
                      baseline_value: float, skill_catalog=None,
                      known_cards=None) -> dict:
    """返回资源边际价值、置信信息与候选动作排序。"""
    if not actions:
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          'resource marginal requires at least one action',
                          path='resourceMarginal.actions')

    action_ids = [semantic.semanticId for semantic in actions]
    dependencies = {semantic.semanticId:
                    action_resources(semantic, skill_catalog, known_cards)
                    for semantic in actions}

    valued = [action_id for action_id in action_ids
              if any(value is not None for value in per_particle_values.get(action_id, []))]
    if not valued:
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          'resource marginal requires at least one valued action',
                          path='resourceMarginal.values')

    available_values = _plan_values(valued, per_particle_values)
    available_mean = _mean(available_values)

    resource_keys: dict[tuple[str, str], dict] = {}
    for action_id in action_ids:
        for resource in dependencies[action_id]:
            key = (resource['resourceType'], resource['resourceId'])
            resource_keys.setdefault(key, resource)

    marginals = []
    for key, resource in resource_keys.items():
        dependent = [action_id for action_id in action_ids
                     if any(item['resourceType'] == key[0]
                            and item['resourceId'] == key[1]
                            for item in dependencies[action_id])]
        alternatives = [action_id for action_id in valued if action_id not in dependent]
        unavailable_values = (_plan_values(alternatives, per_particle_values)
                              if alternatives else [baseline_value])
        unavailable_mean = _mean(unavailable_values)
        marginal = _clamp(available_mean - unavailable_mean)
        differences = []
        for index in range(min(len(available_values), len(unavailable_values))):
            differences.append(available_values[index] - unavailable_values[index])
        wins = sum(1 for value in differences if value > 1e-12)
        ties = sum(1 for value in differences if abs(value) <= 1e-12)
        marginals.append({
            **resource,
            'marginalValue': marginal,
            'availableValue': available_mean,
            'unavailableValue': unavailable_mean,
            'dependentActions': dependent,
            'alternativeActions': alternatives,
            'confidence': {
                'particles': len(differences),
                'mean': _mean(differences) if differences else 0.0,
                'std': statistics.pstdev(differences) if len(differences) > 1 else 0.0,
                'min': min(differences) if differences else 0.0,
                'max': max(differences) if differences else 0.0,
                'wins': wins,
                'ties': ties,
            },
        })
    marginals.sort(key=lambda item: (-item['marginalValue'],
                                     item['resourceType'], item['resourceId']))

    candidate_order = [{'semanticId': action_id,
                        'value': _mean([value for value in per_particle_values[action_id]
                                        if value is not None])}
                       for action_id in valued]
    candidate_order.sort(key=lambda item: (-item['value'], item['semanticId']))

    return {
        'schemaVersion': 'resource-marginal/1.0',
        'availableValue': available_mean,
        'baselineValue': baseline_value,
        'resources': marginals,
        'candidateOrder': candidate_order,
    }


def summarize(result: dict, limit: int = 8) -> list[dict]:
    """写入决策日志的精简视图；只保留正价值资源。"""
    return [{'resourceType': item['resourceType'],
             'resourceId': item['resourceId'],
             'marginalValue': item['marginalValue'],
             'particles': item['confidence']['particles'],
             'wins': item['confidence']['wins']}
            for item in result['resources'][:limit] if item['marginalValue'] > 0]


def dependency_view(result: dict, limit: int = 16) -> list[dict]:
    """决策日志中的资源依赖视图：保留全部被识别到的资源。

    与 `summarize` 不同，这里不按正价值过滤，用于证明资源被识别
    （例如拼点提交牌在一步评估下边际价值为 0，但依赖关系必须留痕）。
    """
    return [{'resourceType': item['resourceType'],
             'resourceId': item['resourceId'],
             'marginalValue': item['marginalValue'],
             'dependentActions': list(item['dependentActions'])}
            for item in result['resources'][:limit]]
