"""W04 动作语义：归一化、语义 ID、跨粒子根动作映射。

具体动作来自现有 `世界模型.agent_api.legal_actions`，结构为
`{'actor','type','operation','parameters','revision'}`。本模块只做投影，
不生成、不放宽、不修改任何合法动作。

语义 ID 只由“行动者可见且跨粒子稳定”的字段构成：
动作类型、阶段、自家/公共卡牌 ID、技能 ID、选项、目标。
粒子之间行动者手牌一致，因此自家卡牌 ID 稳定；敌方暗牌不会进入语义 ID。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable

from ..core.errors import EngineError, ErrorCode, invalid_action

# 参数中不进入 optionId 的通用字段。
_BASE_PARAMETERS = {'player', 'skill', 'cards', 'target', 'targets', 'uid', 'uids'}
# 消耗牌的动作类型。
_CARD_COST_KINDS = {
    'USE_CARD', 'USE_WEAPON_CARD', 'ACTIVATE_SKILL', 'RESPOND', 'PAY_COST',
    'DISCARD', 'FOLLOWUP_SLASH',
}
_KNOWN_KINDS = {
    'START_MATCH', 'START_TURN', 'ADVANCE_PHASE', 'END_TURN', 'USE_CARD',
    'USE_WEAPON_CARD', 'ACTIVATE_SKILL', 'END_PLAY_PHASE', 'DISCARD',
    'CONTINUE', 'SELECT_CARD', 'REVEAL_CARD', 'PAY_COST', 'PASS', 'RESPOND',
    'USE_EQUIPMENT', 'FOLLOWUP_SLASH', 'CHOOSE',
}


class ResolutionStatus(str, Enum):
    APPLICABLE = 'APPLICABLE'
    RULE_INVALID = 'RULE_INVALID'
    MODEL_ERROR = 'MODEL_ERROR'


@dataclass(frozen=True)
class ResourceCost:
    resourceType: str
    resourceId: str
    quantity: int
    irreversible: bool

    def to_dict(self) -> dict:
        return {
            'resourceType': self.resourceType,
            'resourceId': self.resourceId,
            'quantity': self.quantity,
            'irreversible': self.irreversible,
        }


@dataclass(frozen=True)
class ActionSemantic:
    semanticId: str
    kind: str
    cardIds: tuple[str, ...]
    skillId: str | None
    optionId: str | None
    targetIds: tuple[str, ...]
    declaredCosts: tuple[ResourceCost, ...]
    phaseId: str
    operation: str = field(default='')

    def to_dict(self) -> dict:
        return {
            'semanticId': self.semanticId,
            'kind': self.kind,
            'cardIds': list(self.cardIds),
            'skillId': self.skillId,
            'optionId': self.optionId,
            'targetIds': list(self.targetIds),
            'declaredCosts': [cost.to_dict() for cost in self.declaredCosts],
            'phaseId': self.phaseId,
            'operation': self.operation,
        }


@dataclass(frozen=True)
class ResolveResult:
    status: ResolutionStatus
    action: dict | None
    candidates: tuple[dict, ...]
    semantic: ActionSemantic | None
    reason: str | None = None


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _require_action(action: Any) -> dict:
    if not isinstance(action, dict):
        raise invalid_action(f'action must be an object, got {type(action).__name__}', action)
    for key in ('actor', 'type', 'parameters'):
        if key not in action:
            raise invalid_action(f'action requires {key}', action)
    if not isinstance(action['actor'], str) or not action['actor']:
        raise invalid_action('action.actor must be a non-empty string', action)
    if not isinstance(action['type'], str) or not action['type']:
        raise invalid_action('action.type must be a non-empty string', action)
    if not isinstance(action['parameters'], dict):
        raise invalid_action('action.parameters must be an object', action)
    if 'revision' in action and not isinstance(action['revision'], int):
        raise invalid_action('action.revision must be an integer', action)
    return action


def _phase_id(observation: dict | None) -> str:
    if not observation:
        return 'UNKNOWN'
    phase = observation.get('phase')
    if isinstance(phase, str) and phase:
        return phase
    value = phase.get('phase') if isinstance(phase, dict) else None
    return str(value) if value else 'NONE'


def _string_list(value: Any, field_name: str, action: dict) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise invalid_action(f'{field_name} must be a list', action)
    for item in value:
        if not isinstance(item, str) or not item:
            raise invalid_action(f'{field_name} must contain non-empty strings', action)
    return list(value)


def _card_ref(value: Any, field_name: str, action: dict) -> str:
    """卡牌引用 -> 稳定字符串。

    其他玩家手牌对行动者不可见，现有模拟器用
    `{'hidden_hand': {'owner': ..., 'index': ...}}` 表示位置引用。
    这类引用在粒子之间保持相同位置，因此可以进入语义 ID；真实牌面 ID
    不会进入语义 ID，避免泄漏隐藏信息。
    """
    if isinstance(value, str):
        if not value:
            raise invalid_action(f'{field_name} must contain non-empty strings', action)
        return value
    if isinstance(value, dict) and set(value) == {'hidden_hand'}:
        ref = value['hidden_hand']
        if not isinstance(ref, dict) or set(ref) != {'owner', 'index'}:
            raise invalid_action(f'{field_name} has malformed hidden-hand reference', action)
        owner, index = ref['owner'], ref['index']
        if not isinstance(owner, str) or not owner:
            raise invalid_action(f'{field_name} hidden-hand owner must be a string', action)
        if not isinstance(index, int) or isinstance(index, bool) or index < 0:
            raise invalid_action(f'{field_name} hidden-hand index must be a non-negative integer',
                                 action)
        return f'hidden:{owner}:{index}'
    raise invalid_action(f'{field_name} must contain card ids or hidden-hand references', action)


def _ref_list(value: Any, field_name: str, action: dict) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise invalid_action(f'{field_name} must be a list', action)
    return [_card_ref(item, field_name, action) for item in value]


def _card_ids(action: dict) -> list[str]:
    parameters = action['parameters']
    if 'uids' in parameters:
        return _ref_list(parameters['uids'], 'parameters.uids', action)
    if 'cards' in parameters:
        return _ref_list(parameters['cards'], 'parameters.cards', action)
    if parameters.get('uid'):
        return _ref_list([parameters['uid']], 'parameters.uid', action)
    return []


def _target_ids(action: dict) -> list[str]:
    parameters = action['parameters']
    if 'targets' in parameters:
        return _string_list(parameters['targets'], 'parameters.targets', action)
    target = parameters.get('target')
    if target is None:
        return []
    if isinstance(target, str):
        return [target]
    return _string_list(target, 'parameters.target', action)


def _option_id(action: dict) -> str | None:
    kind = action['type']
    parameters = action['parameters']
    if kind in ('RESPOND', 'PASS') and parameters.get('window_id') is not None:
        return f'window:{parameters["window_id"]}'
    if kind in ('SELECT_CARD', 'REVEAL_CARD', 'PAY_COST') and parameters.get('use_id') is not None:
        return f'use:{parameters["use_id"]}'
    if kind == 'CONTINUE':
        if parameters.get('event_id') is not None:
            return f'event:{parameters["event_id"]}'
        if parameters.get('use_id') is not None:
            return f'use:{parameters["use_id"]}'
    if kind == 'FOLLOWUP_SLASH' and parameters.get('previous_use') is not None:
        return f'use:{parameters["previous_use"]}'
    if kind == 'ADVANCE_PHASE' and parameters.get('phase') is not None:
        return f'phase:{parameters["phase"]}'
    if kind == 'CHOOSE':
        return 'answer:' + canonical_json(parameters.get('answer'))
    if kind == 'USE_EQUIPMENT' and parameters.get('window_id') is not None:
        return f'window:{parameters["window_id"]}'
    if kind == 'USE_CARD' and parameters.get('weapon_options'):
        return 'weapon:' + canonical_json(parameters['weapon_options'])
    if kind == 'ACTIVATE_SKILL':
        extra = {key: value for key, value in parameters.items() if key not in _BASE_PARAMETERS}
        return 'skilloption:' + canonical_json(extra) if extra else None
    return None


def _declared_costs(action: dict, card_ids: list[str]) -> tuple[ResourceCost, ...]:
    if action['type'] not in _CARD_COST_KINDS:
        return ()
    return tuple(
        ResourceCost(resourceType='CARD', resourceId=card_id, quantity=1, irreversible=True)
        for card_id in card_ids
    )


def semantic_id(kind: str, phase_id: str, card_ids: Iterable[str],
                skill_id: str | None, option_id: str | None,
                target_ids: Iterable[str]) -> str:
    payload = {
        'kind': kind,
        'phase': phase_id,
        'cards': sorted(card_ids),
        'skill': skill_id,
        'option': option_id,
        'targets': sorted(target_ids),
    }
    digest = hashlib.sha256(canonical_json(payload).encode('utf-8')).hexdigest()
    return f'{kind}:{digest[:24]}'


def to_semantic(action: dict, observation: dict | None = None) -> ActionSemantic:
    """具体动作 -> 语义动作。非法结构抛 INVALID_ACTION。"""
    action = _require_action(action)
    kind = action['type']
    parameters = action['parameters']
    phase_id = _phase_id(observation)
    operation = str(action.get('operation') or '')
    skill_id = parameters.get('skill') if kind == 'ACTIVATE_SKILL' else None
    if skill_id is not None and not isinstance(skill_id, str):
        raise invalid_action('parameters.skill must be a string', action)
    card_ids = tuple(_card_ids(action))
    target_ids = tuple(_target_ids(action))
    option_id = _option_id(action)
    sem_id = semantic_id(kind, phase_id, card_ids, skill_id, option_id, target_ids)
    return ActionSemantic(
        semanticId=sem_id,
        kind=kind,
        cardIds=card_ids,
        skillId=skill_id,
        optionId=option_id,
        targetIds=target_ids,
        declaredCosts=_declared_costs(action, list(card_ids)),
        phaseId=phase_id,
        operation=operation,
    )


def semantic_map(actions: Iterable[dict],
                 observation: dict | None = None) -> dict[str, tuple[ActionSemantic, list[dict]]]:
    """按语义 ID 聚合具体动作；重复语义 ID 保留全部候选。"""
    result: dict[str, tuple[ActionSemantic, list[dict]]] = {}
    for action in actions:
        semantic = to_semantic(action, observation)
        if semantic.semanticId not in result:
            result[semantic.semanticId] = (semantic, [])
        result[semantic.semanticId][1].append(action)
    return result


def resolve(semantic: ActionSemantic, actions: Iterable[dict],
            observation: dict | None = None) -> ResolveResult:
    """把语义动作映射回当前粒子/状态的具体动作。

    APPLICABLE：至少一个具体动作匹配。
    RULE_INVALID：动作集合中没有该语义动作（该粒子不可用）。
    MODEL_ERROR：动作集合整体无法解析（适配器或世界模型错误）。
    """
    matched: list[dict] = []
    malformed = 0
    for action in actions:
        try:
            candidate = to_semantic(action, observation)
        except EngineError:
            malformed += 1
            continue
        if candidate.semanticId == semantic.semanticId:
            matched.append(action)
    if matched:
        return ResolveResult(ResolutionStatus.APPLICABLE, matched[0],
                             tuple(matched), semantic)
    if malformed:
        return ResolveResult(ResolutionStatus.MODEL_ERROR, None, (), semantic,
                             reason=f'{malformed} malformed concrete actions')
    return ResolveResult(ResolutionStatus.RULE_INVALID, None, (), semantic,
                         reason='semantic action absent from legal action set')


def resolve_to_concrete(semantic: ActionSemantic, actions: Iterable[dict],
                        observation: dict | None = None) -> dict | None:
    """便捷函数：只返回具体动作；不可用时返回 None（调用方负责记录状态）。"""
    result = resolve(semantic, actions, observation)
    return result.action if result.status is ResolutionStatus.APPLICABLE else None
