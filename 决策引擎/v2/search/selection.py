"""W14 UCT / PUCT 选择（规范 10.3 与 10.4）。

- 我方节点取最大分数，敌方节点取最小分数（探索项取负号）。
- 未访问过的动作返回 `+inf`，保证每个合法动作至少被访问一次；
  先验只决定同分时的顺序，永远不删除低先验动作。
- 同分时按（先验降序、semanticId 升序）确定性打破平局，不依赖进程随机盐。
"""
from __future__ import annotations

import math
from typing import Iterable

from ..core.errors import EngineError, ErrorCode
from .infoset import team_name
from .nodes import ISMCTSActionEdge, ISMCTSNode

MODES = ('UCT', 'PUCT')


def maximizes(team_id, root_team) -> bool:
    return team_name(team_id) == team_name(root_team)


def uct_score(edge: ISMCTSActionEdge, parent_visits: int, c: float,
              maximize: bool = True) -> float:
    """UCT(a) = Q(a) ± c·sqrt(ln N / N_a)。"""
    if edge.visits <= 0:
        return math.inf
    exploration = c * math.sqrt(math.log(max(parent_visits, 1)) / edge.visits)
    return edge.meanValue + exploration if maximize else edge.meanValue - exploration


def puct_score(edge: ISMCTSActionEdge, parent_visits: int, c: float,
               maximize: bool = True) -> float:
    """PUCT(a) = Q(a) ± c·P(a)·sqrt(N)/(1+N_a)。"""
    if edge.visits <= 0:
        return math.inf
    bonus = c * edge.prior * math.sqrt(max(parent_visits, 1)) / (1 + edge.visits)
    return edge.meanValue + bonus if maximize else edge.meanValue - bonus


def selection_score(edge: ISMCTSActionEdge, parent_visits: int, c: float,
                    maximize: bool, mode: str = 'UCT') -> float:
    if mode == 'UCT':
        return uct_score(edge, parent_visits, c, maximize)
    if mode == 'PUCT':
        return puct_score(edge, parent_visits, c, maximize)
    raise EngineError(ErrorCode.INTERNAL_ERROR,
                      f'unknown selection mode {mode!r}', path='ismcts.selection',
                      details={'supported': list(MODES)})


def ranked_edges(node: ISMCTSNode, root_team, config: dict,
                 mode: str = 'UCT') -> list[tuple[ISMCTSActionEdge, float]]:
    """按选择优先级从高到低返回全部动作边。

    未访问的动作永远排在最前（先验降序），保证每个合法动作至少被尝试一次；
    已访问动作中，我方节点按分数降序、敌方节点按分数升序（等价于最小化我方
    收益并保留探索）。同分时按语义 ID 升序稳定打破平局。
    """
    settings = config['search']
    c = float(settings['puctConstant'] if mode == 'PUCT' else settings['uctConstant'])
    maximize = maximizes(node.teamId, root_team)
    rows = []
    for edge in node.actions:
        if edge.visits <= 0:
            rows.append((0, -edge.prior, edge.semanticId, edge, math.inf))
            continue
        score = selection_score(edge, node.visitCount, c, maximize, mode)
        key = -score if maximize else score
        rows.append((1, key, edge.semanticId, edge, score))
    rows.sort(key=lambda row: (row[0], row[1], row[2]))
    return [(row[3], row[4]) for row in rows]


def select_edge(node: ISMCTSNode, root_team, config: dict,
                mode: str = 'UCT') -> ISMCTSActionEdge | None:
    rows = ranked_edges(node, root_team, config, mode)
    return rows[0][0] if rows else None


def frontier(node: ISMCTSNode, root_team, config: dict,
             mode: str = 'UCT') -> Iterable[ISMCTSActionEdge]:
    """尚未访问过的动作边，按先验降序；用于“每个动作至少访问一次”。"""
    rows = [(edge, edge.prior) for edge in node.actions if edge.visits <= 0]
    rows.sort(key=lambda row: (-row[1], row[0].semanticId))
    return [edge for edge, _ in rows]
