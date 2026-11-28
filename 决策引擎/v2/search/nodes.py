"""W14 ISMCTS 节点与动作边（规范 10.1）。

接口与规范字段一一对应：

- `ISMCTSNode.informationSetKey / actorId / teamId / visitCount / actions /
  observationHash`
- `ISMCTSActionEdge.action / visits / totalValue / meanValue / prior`

附加字段只用于树内部导航：`childKey` 指向该动作之后的下一名行动者的信息集，
由 `tree.InformationSetTree` 负责维护。节点不保存世界状态，也不保存隐藏牌面。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from ..adapter.action_adapter import ActionSemantic
from ..core.errors import EngineError, ErrorCode
from .infoset import team_name


@dataclass
class ISMCTSActionEdge:
    """一条动作边；统计量始终以根队伍收益为坐标系。"""

    action: ActionSemantic
    prior: float = 0.0
    visits: int = 0
    totalValue: float = 0.0
    childKey: str | None = None

    @property
    def semanticId(self) -> str:
        return self.action.semanticId

    @property
    def meanValue(self) -> float:
        return self.totalValue / self.visits if self.visits else 0.0

    def observe(self, value: float) -> None:
        self.visits += 1
        self.totalValue += float(value)

    def to_dict(self) -> dict:
        return {
            'action': self.action.to_dict(),
            'semanticId': self.semanticId,
            'visits': self.visits,
            'totalValue': self.totalValue,
            'meanValue': self.meanValue,
            'prior': self.prior,
            'childKey': self.childKey,
        }


@dataclass
class ISMCTSNode:
    """一个玩家在一个信息集上的统计节点。"""

    informationSetKey: str
    actorId: str
    teamId: str
    observationHash: str
    visitCount: int = 0
    actions: list[ISMCTSActionEdge] = field(default_factory=list)
    _index: dict[str, int] = field(default_factory=dict, repr=False)

    @property
    def meanValue(self) -> float:
        visits = sum(edge.visits for edge in self.actions)
        total = sum(edge.totalValue for edge in self.actions)
        return total / visits if visits else 0.0

    def edge(self, semantic_id: str) -> ISMCTSActionEdge | None:
        position = self._index.get(semantic_id)
        return None if position is None else self.actions[position]

    def add_action(self, action: ActionSemantic,
                   prior: float = 0.0) -> ISMCTSActionEdge:
        """登记一个合法动作；重复登记返回已有边（不重置统计量）。"""
        existing = self.edge(action.semanticId)
        if existing is not None:
            if prior > existing.prior:
                existing.prior = float(prior)
            return existing
        edge = ISMCTSActionEdge(action=action, prior=float(prior))
        self._index[action.semanticId] = len(self.actions)
        self.actions.append(edge)
        return edge

    def ensure_actions(self, semantics: Iterable[ActionSemantic],
                       priors: dict[str, float] | None = None) -> list[ISMCTSActionEdge]:
        """保证全部合法动作都在边集合中；先验只影响顺序，不删除任何动作。"""
        priors = priors or {}
        return [self.add_action(semantic, priors.get(semantic.semanticId, 0.0))
                for semantic in semantics]

    def __post_init__(self) -> None:
        self.teamId = team_name(self.teamId)
        if not self.actions:
            return
        # 允许调用方直接构造带动作的节点；补齐索引并保持语义顺序。
        self._index = {}
        unique = {}
        for edge in self.actions:
            unique.setdefault(edge.semanticId, edge)
        self.actions = list(unique.values())
        self._index = {edge.semanticId: index
                       for index, edge in enumerate(self.actions)}

    def to_dict(self) -> dict:
        return {
            'informationSetKey': self.informationSetKey,
            'actorId': self.actorId,
            'teamId': self.teamId,
            'observationHash': self.observationHash,
            'visitCount': self.visitCount,
            'meanValue': self.meanValue,
            'actions': [edge.to_dict() for edge in self.actions],
        }


def require_edge(node: ISMCTSNode, semantic_id: str) -> ISMCTSActionEdge:
    edge = node.edge(semantic_id)
    if edge is None:
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          f'action {semantic_id!r} is not registered on the node',
                          path='ismcts.edge',
                          details={'informationSetKey': node.informationSetKey})
    return edge
