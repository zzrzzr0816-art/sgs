"""W14 信息集树容器。

树只按信息集键索引节点：同一个玩家的同一个信息集在不同粒子中会命中同一个
节点，从而共享统计量——这正是 AL-ISMCTS 与普通 MCTS 的差别。

节点之间的连接通过动作边的 `childKey` 完成；子节点由下一名行动者自己的
观察构造，因此不会把根玩家的视野带到别人的信息集上。
"""
from __future__ import annotations

from ..core.errors import EngineError, ErrorCode
from .nodes import ISMCTSActionEdge, ISMCTSNode


class InformationSetTree:
    def __init__(self, rootKey: str):
        if not isinstance(rootKey, str) or not rootKey:
            raise EngineError(ErrorCode.INTERNAL_ERROR,
                              'root information set key is required',
                              path='ismcts.tree.rootKey')
        self.rootKey = rootKey
        self.nodes: dict[str, ISMCTSNode] = {}
        self.iterations = 0

    # ------------------------------------------------------------------ nodes
    def create(self, information_set_key: str, actor_id: str, team_id,
               observation_hash: str) -> ISMCTSNode:
        node = self.nodes.get(information_set_key)
        if node is not None:
            return node
        node = ISMCTSNode(informationSetKey=information_set_key,
                          actorId=actor_id,
                          teamId=team_id,
                          observationHash=observation_hash)
        self.nodes[information_set_key] = node
        return node

    def create_root(self, actor_id: str, team_id,
                    observation_hash: str) -> ISMCTSNode:
        return self.create(self.rootKey, actor_id, team_id, observation_hash)

    def get(self, information_set_key: str) -> ISMCTSNode | None:
        return self.nodes.get(information_set_key)

    def root(self) -> ISMCTSNode:
        node = self.nodes.get(self.rootKey)
        if node is None:
            raise EngineError(ErrorCode.INTERNAL_ERROR,
                              'root node has not been created',
                              path='ismcts.tree.root')
        return node

    # ------------------------------------------------------------------ links
    def link(self, node: ISMCTSNode, edge: ISMCTSActionEdge,
             child_key: str) -> ISMCTSNode:
        """把动作边指向子信息集键；子节点必须已经存在或可被创建。"""
        if edge not in node.actions:
            raise EngineError(ErrorCode.INTERNAL_ERROR,
                              'edge does not belong to the parent node',
                              path='ismcts.tree.link',
                              details={'informationSetKey': node.informationSetKey,
                                       'semanticId': edge.semanticId})
        if child_key not in self.nodes:
            raise EngineError(ErrorCode.INTERNAL_ERROR,
                              'child node must be created before linking',
                              path='ismcts.tree.link',
                              details={'childKey': child_key})
        edge.childKey = child_key
        return self.nodes[child_key]

    def child(self, edge: ISMCTSActionEdge) -> ISMCTSNode | None:
        return None if edge.childKey is None else self.nodes.get(edge.childKey)

    def children(self, node: ISMCTSNode) -> list[ISMCTSNode]:
        result = []
        for edge in node.actions:
            child = self.child(edge)
            if child is not None:
                result.append(child)
        return result

    # ------------------------------------------------------------------ stats
    def total_visits(self) -> int:
        return sum(node.visitCount for node in self.nodes.values())

    def size(self) -> int:
        return len(self.nodes)

    def to_dict(self) -> dict:
        """统计快照。只输出语义 ID 与计数，不输出任何牌 ID。"""
        return {
            'rootKey': self.rootKey,
            'iterations': self.iterations,
            'nodes': [{
                'informationSetKey': node.informationSetKey,
                'actorId': node.actorId,
                'teamId': node.teamId,
                'visitCount': node.visitCount,
                'meanValue': node.meanValue,
                'actions': [{
                    'semanticId': edge.semanticId,
                    'kind': edge.action.kind,
                    'visits': edge.visits,
                    'meanValue': edge.meanValue,
                    'prior': edge.prior,
                    'childKey': edge.childKey,
                } for edge in node.actions],
            } for node in self.nodes.values()],
        }
