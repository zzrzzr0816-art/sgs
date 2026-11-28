"""W05 Observation Adapter：把现有 observable/1.0 投影为 V2 Observation。

只做字段拆分，不增加任何信息。敌方手牌、牌堆顺序、特殊区内容不会进入
publicState / ownPrivateState / knownCards。
"""
from __future__ import annotations

import copy
from typing import Any

from ..core.errors import EngineError, ErrorCode
from ..core.hash import hash_value, observation_hash
from ..core.version import rule_version as default_rule_version

OBSERVATION_SCHEMA = 'observable/1.0'
TEAM_NAMES = {0: 'A', 1: 'B'}

_PUBLIC_PLAYER_EXCLUDED = ('hand', 'private_view', 'choice_context')


def team_name(team_id: Any) -> str:
    if isinstance(team_id, str):
        return team_id
    if team_id in TEAM_NAMES:
        return TEAM_NAMES[team_id]
    raise EngineError(ErrorCode.INTERNAL_ERROR,
                      f'unknown team id {team_id!r}', path='observation.identity.team_id')


def _public_players(raw: dict) -> dict:
    result = {}
    for pid, player in raw['players'].items():
        result[pid] = {key: copy.deepcopy(value) for key, value in player.items()
                       if key not in _PUBLIC_PLAYER_EXCLUDED}
    return result


def _known_cards(raw: dict) -> list[dict]:
    viewer = raw['viewer']
    identity = raw.get('identity') or {}
    teammates = identity.get('teammates', [])
    known = []
    for pid in [viewer, *teammates]:
        for card in raw['players'].get(pid, {}).get('hand', []):
            known.append({'owner': pid, 'card': copy.deepcopy(card)})
    return known


def build_observation(raw: dict, rule_version: str | None = None) -> dict:
    """observable/1.0 -> V2 Observation。"""
    if not isinstance(raw, dict) or raw.get('schema_version') != OBSERVATION_SCHEMA:
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          'unsupported simulator observation',
                          path='observation.schema_version')
    viewer = raw['viewer']
    if viewer not in raw['players']:
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          f'viewer {viewer!r} missing from players', path='observation.viewer')

    identity = raw.get('identity') or {}
    team_id = team_name(identity.get('team_id', raw['players'][viewer]['team']))
    teammates = list(identity.get('teammates', []))
    own_hand = copy.deepcopy(raw['players'][viewer].get('hand', []))
    teammate_hands = {
        pid: copy.deepcopy(raw['players'][pid]['hand'])
        for pid in teammates if 'hand' in raw['players'].get(pid, {})
    }

    public_state = {
        key: copy.deepcopy(value)
        for key, value in raw.items()
        if key not in ('players', 'viewer')
    }
    public_state['players'] = _public_players(raw)
    public_state['schemaVersion'] = raw['schema_version']

    private_state = {
        'hand': own_hand,
        'teammateHands': teammate_hands,
    }
    if 'choice_context' in raw:
        private_state['choiceContext'] = copy.deepcopy(raw['choice_context'])
    if 'private_view' in raw:
        private_state['privateView'] = copy.deepcopy(raw['private_view'])

    phase = raw.get('phase') or {}
    observation = {
        'observerId': viewer,
        'teamId': team_id,
        'publicState': public_state,
        'ownPrivateState': private_state,
        'knownCards': _known_cards(raw),
        'deckConstraints': {
            'drawPileCount': raw.get('draw_pile_count'),
            'unknownOrder': True,
            'discardPile': copy.deepcopy(raw.get('discard_pile', [])),
        },
        'observableHistory': copy.deepcopy(raw.get('public_history', [])),
        'phase': str(phase.get('phase') or 'NONE'),
        'currentPlayerId': (raw.get('turn') or {}).get('actor'),
        'ruleVersion': rule_version or default_rule_version(),
        'observationHash': observation_hash(raw),
    }
    return observation


def hash_observation(observation: dict) -> str:
    """V2 Observation 的稳定哈希（不含自身缓存的 observationHash）。"""
    if not isinstance(observation, dict) or 'observerId' not in observation:
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          'V2 observation requires observerId', path='observation')
    payload = {key: value for key, value in observation.items() if key != 'observationHash'}
    return hash_value(payload)
