"""W14 信息集键（规范 10.2）。

键必须包含：当前玩家 ID、该玩家的完整合法观察摘要、当前阶段、公开历史摘要、
该玩家自身历史动作摘要、合法动作语义集合摘要、规则版本、策略版本。

键不得包含：敌方真实手牌、未知牌堆顺序、不属于当前玩家的信息。

实现方式是对观察做**白名单投影**而不是直接哈希整个字典：即使调用方误把
隐藏字段塞进 publicState，投影也会剔除它，键不会因此改变。
"""
from __future__ import annotations

from typing import Any, Iterable

from ..core.errors import EngineError, ErrorCode
from ..core.hash import hash_value
from ..core.version import POLICY_VERSION, rule_version as default_rule_version

INFORMATION_SET_SCHEMA = 'infoset/1.0'
TEAM_INDEX = {'A': 0, 'B': 1}
INDEX_TEAM = {0: 'A', 1: 'B'}
# publicState 中可能被误塞的私有字段；投影一律剔除。
_PRIVATE_PLAYER_KEYS = ('hand', 'private_view', 'choice_context', 'privateView',
                        'choiceContext', 'special_zone', 'specialZone')


def team_name(value: Any) -> str:
    """把 'A'/'B' 或 0/1 统一成队伍名。"""
    if isinstance(value, str) and value in TEAM_INDEX:
        return value
    if isinstance(value, int) and not isinstance(value, bool) and value in INDEX_TEAM:
        return INDEX_TEAM[value]
    raise EngineError(ErrorCode.INTERNAL_ERROR,
                      f'unknown team {value!r}', path='informationSet.teamId')


def legal_signature(semantics: Iterable) -> list[str]:
    """合法动作语义集合摘要：只保留 semanticId，排序去重后稳定。"""
    return sorted({semantic.semanticId for semantic in semantics})


def own_action_log(observation: dict, actor: str) -> list[dict]:
    """当前玩家自身历史动作摘要（来自公开历史中以该玩家为来源的条目）。"""
    rows = []
    for entry in observation.get('observableHistory') or []:
        if isinstance(entry, dict) and entry.get('source') == actor:
            rows.append(entry)
    return rows


def public_projection(observation: dict) -> dict:
    """观察的白名单投影：只保留规范允许进入信息集键的字段。"""
    public = observation.get('publicState') or {}
    players = {}
    for player_id, player in (public.get('players') or {}).items():
        if not isinstance(player, dict):
            continue
        players[player_id] = {key: value for key, value in player.items()
                              if key not in _PRIVATE_PLAYER_KEYS}
    rest = {key: value for key, value in public.items() if key != 'players'}
    rest['players'] = players
    deck = observation.get('deckConstraints') or {}
    return {
        'publicState': rest,
        'ownPrivateState': observation.get('ownPrivateState') or {},
        'knownCards': observation.get('knownCards') or [],
        'deckConstraints': {
            'drawPileCount': deck.get('drawPileCount'),
            'discardPile': deck.get('discardPile') or [],
            'unknownOrder': bool(deck.get('unknownOrder', True)),
        },
        'observableHistory': observation.get('observableHistory') or [],
    }


def information_set_key(observation: dict, actor: str, semantics: Iterable, *,
                        rule_version: str | None = None,
                        policy_version: str = POLICY_VERSION) -> str:
    """构造信息集键。

    `observation` 必须是 `actor` 自己的观察（observerId == actor）；使用他人的
    观察会直接报错，避免把根玩家的视野误当成对手的信息集。
    """
    if not isinstance(observation, dict):
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          f'observation must be an object, got {type(observation).__name__}',
                          path='informationSet.observation')
    viewer = observation.get('observerId')
    if viewer != actor:
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          f'observation viewer {viewer!r} is not the acting player {actor!r}',
                          path='informationSet.observerId',
                          details={'viewer': viewer, 'actor': actor})
    payload = {
        'schema': INFORMATION_SET_SCHEMA,
        'actorId': actor,
        'teamId': team_name(observation.get('teamId')),
        'phase': observation.get('phase'),
        'currentPlayerId': observation.get('currentPlayerId'),
        'projection': public_projection(observation),
        'ownHistory': own_action_log(observation, actor),
        'legalActions': legal_signature(semantics),
        'ruleVersion': rule_version or observation.get('ruleVersion')
        or default_rule_version(),
        'policyVersion': policy_version,
    }
    return hash_value(payload)
