"""W05 Simulator Adapter：只适配现有模拟器，不修改 世界模型。

handle 就是现有 `GameWorld`。所有动作仍由 `agent_api.legal_actions` 产生，
由 `GameWorld.step` 校验执行；本层不生成合法动作、不放宽规则。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from 世界模型 import GameWorld
from 世界模型.agent_api import legal_actions as concrete_legal_actions
from 世界模型.simulation_copy import simulation_world

from ..core.errors import EngineError, ErrorCode, invalid_action
from ..core.version import rule_version as default_rule_version
from .action_adapter import (
    ActionSemantic,
    ResolutionStatus,
    resolve,
    to_semantic,
)
from .observation_adapter import build_observation, hash_observation

TEAM_INDEX = {'A': 0, 'B': 1}
INDEX_TEAM = {0: 'A', 1: 'B'}


@dataclass(frozen=True)
class TransitionResult:
    world: GameWorld
    applied: bool
    action: dict
    revision: int
    terminal: bool
    winnerTeam: str | None
    digest: str
    seedHonored: bool

    def to_dict(self) -> dict:
        return {
            'applied': self.applied,
            'action': self.action,
            'revision': self.revision,
            'terminal': self.terminal,
            'winnerTeam': self.winnerTeam,
            'digest': self.digest,
            'seedHonored': self.seedHonored,
        }


def _team_index(team: Any) -> int:
    if isinstance(team, str) and team in TEAM_INDEX:
        return TEAM_INDEX[team]
    if isinstance(team, int) and not isinstance(team, bool) and team in INDEX_TEAM:
        return team
    raise EngineError(ErrorCode.INTERNAL_ERROR,
                      f'unknown team {team!r}', path='terminalResult.rootTeamId')


class SimulatorAdapter:
    """现有世界模型的只读适配层。"""

    def __init__(self, rule_version: str | None = None):
        self.rule_version = rule_version or default_rule_version()

    def observe(self, world: GameWorld, player_id: str) -> dict:
        return build_observation(world.observe(player_id), self.rule_version)

    def raw_observation(self, world: GameWorld, player_id: str) -> dict:
        return world.observe(player_id)

    def raw_actions(self, world: GameWorld, player_id: str) -> list[dict]:
        return concrete_legal_actions(world, player_id)

    def legal_actions(self, world: GameWorld, player_id: str) -> list[ActionSemantic]:
        raw = self.raw_observation(world, player_id)
        return [to_semantic(action, raw) for action in self.raw_actions(world, player_id)]

    def legal_pairs(self, world: GameWorld, player_id: str) -> list[tuple[ActionSemantic, dict]]:
        """一次枚举同时返回语义动作与具体动作，供求解器直接执行。

        现有 `legal_actions` 已足够昂贵（每个候选都要探测），逐动作调用
        `resolve_action` 会把同一份枚举重复 N 次；该接口只摊一次。
        """
        raw = None
        pairs = []
        for action in self.raw_actions(world, player_id):
            if raw is None:
                raw = self.raw_observation(world, player_id)
            pairs.append((to_semantic(action, raw), action))
        return pairs

    def root_semantic_ids(self, world: GameWorld, player_id: str) -> list[str]:
        return sorted({semantic.semanticId for semantic in self.legal_actions(world, player_id)})

    def clone_world(self, world: GameWorld) -> GameWorld:
        return simulation_world(world)

    def _resolve_concrete(self, world: GameWorld, player_id: str,
                          semantic: ActionSemantic,
                          actions: list[dict] | None = None) -> dict:
        raw = self.raw_observation(world, player_id)
        phase = (raw.get('phase') or {}).get('phase')
        shim = {'phase': {'phase': phase}}
        # `actions` 由调用方给出时直接复用：枚举一次合法动作成本很高
        # （每个候选都要在副本上试执行），同一决策内的解析不应重复枚举。
        legal = self.raw_actions(world, player_id) if actions is None else actions
        result = resolve(semantic, legal, shim)
        if result.status is ResolutionStatus.APPLICABLE:
            return result.action
        if result.status is ResolutionStatus.MODEL_ERROR:
            raise EngineError(ErrorCode.INTERNAL_ERROR,
                              'legal action set could not be normalized',
                              path=f'legal_actions.{player_id}',
                              details={'semanticId': semantic.semanticId,
                                       'reason': result.reason})
        raise invalid_action('semantic action is not legal in this world',
                             details={'semanticId': semantic.semanticId,
                                      'player': player_id,
                                      'phase': phase})

    def resolve_action(self, world: GameWorld, player_id: str,
                       semantic: ActionSemantic,
                       actions: list[dict] | None = None) -> dict | None:
        """语义动作 -> 当前世界具体动作；不可用返回 None（RULE_INVALID）。"""
        try:
            return self._resolve_concrete(world, player_id, semantic, actions)
        except EngineError as exc:
            if exc.code == ErrorCode.INVALID_ACTION.value:
                return None
            raise

    def apply_action(self, world: GameWorld, action: ActionSemantic | dict,
                     seed: int | None = None) -> TransitionResult:
        """在给定世界（通常是 clone）上执行动作。

        `seed` 不能注入现有世界模型：GameWorld 的随机源只在构造时设置。
        调用方应通过固定 `GameWorld(seed=...)` 获得可复现性；此处只记录 seed。
        """
        if isinstance(action, ActionSemantic):
            player_id = self.current_actor(world)
            if player_id is None:
                raise invalid_action('no current actor for semantic action',
                                     details={'semanticId': action.semanticId})
            concrete = self._resolve_concrete(world, player_id, action)
        elif isinstance(action, dict):
            legal = self.raw_actions(world, action.get('actor') or '')
            if action.get('action_id'):
                concrete = next((item for item in legal
                                 if item.get('action_id') == action.get('action_id')
                                 and item.get('type') == action.get('type')), None)
            else:
                concrete = next((item for item in legal if item == action), None)
            if concrete is None:
                raise invalid_action('concrete action is not legal in this world', action)
        else:
            raise invalid_action(f'action must be ActionSemantic or dict, got {type(action).__name__}')

        world.step(concrete)
        winner = world.match_state.get('winner')
        return TransitionResult(
            world=world,
            applied=True,
            action=concrete,
            revision=len(world.commands),
            terminal=self.is_terminal(world),
            winnerTeam=INDEX_TEAM.get(winner),
            digest=world.digest(),
            seedHonored=False,
        )

    def is_terminal(self, world: GameWorld) -> bool:
        return bool(world.match_state['ended'])

    def terminal_result(self, world: GameWorld, root_team_id: Any) -> float:
        if not self.is_terminal(world):
            return 0.0
        winner = world.match_state.get('winner')
        if winner is None:
            return 0.0
        return 1.0 if int(winner) == _team_index(root_team_id) else -1.0

    def current_actor(self, world: GameWorld) -> str | None:
        return world.turn_state.get('actor')

    def current_phase(self, world: GameWorld) -> str | None:
        return world.phase_state.get('phase')

    def materialize_belief(self, observation: dict, particle: dict) -> Any:
        if not isinstance(particle, dict):
            raise EngineError(ErrorCode.INVALID_PARTICLE,
                              f'particle must be an object, got {type(particle).__name__}')
        if 'hiddenWorldHandle' not in particle:
            raise EngineError(ErrorCode.INVALID_PARTICLE,
                              'particle requires hiddenWorldHandle',
                              details={'particleId': particle.get('particleId')})
        return particle['hiddenWorldHandle']

    def hash_observable_state(self, observation: dict) -> str:
        return hash_observation(observation)
