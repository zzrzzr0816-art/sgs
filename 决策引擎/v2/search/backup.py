"""W14 反向传播（规范 10.1 统计量更新）。

路径由 `[(node, edge), ...]` 构成，从根节点到叶节点按顺序排列。每条边只属于
它所在的节点，因此每一步同时给节点和边累加一次访问；`value` 始终是根队伍
收益（±1 终点或叶评估），不在对手节点取反——对手节点通过选择时取最小化来
体现对抗性。
"""
from __future__ import annotations

import math
from typing import Iterable

from ..core.errors import EngineError, ErrorCode


def backup(path: Iterable[tuple], value: float) -> float:
    """把一次模拟的结果写回路径上的全部节点与动作边。"""
    value = float(value)
    if not math.isfinite(value):
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          f'backup value must be finite, got {value!r}',
                          path='ismcts.backup')
    for item in path:
        try:
            node, edge = item
        except (TypeError, ValueError) as exc:
            raise EngineError(ErrorCode.INTERNAL_ERROR,
                              'backup path items must be (node, edge) pairs',
                              path='ismcts.backup') from exc
        if not any(candidate is edge for candidate in node.actions):
            raise EngineError(
                ErrorCode.INTERNAL_ERROR,
                'edge does not belong to the node it is backed up through',
                path='ismcts.backup',
                details={'informationSetKey': node.informationSetKey,
                         'semanticId': getattr(edge, 'semanticId', None)})
        node.visitCount += 1
        edge.observe(value)
    return value
