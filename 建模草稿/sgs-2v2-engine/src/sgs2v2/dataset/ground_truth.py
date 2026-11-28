"""§13 ground_truth 物理隔离层。

隔离原则（§4 / §13 / §29-B/C）：
    - ground_truth（对手真实手牌、牌堆顺序、未公开随机结果、未来事件）绝不允许写入
      observable_state / belief_state / recent_events，也绝不写入 train/eval/test.jsonl。
    - 本阶段真实原生日志未包含任何「非公开」私有信息（日志展示的对手手牌属于公开可观察事件），
      故 ground_truth 记录集为空；但隔离边界与落盘位置必须先建立，防止后续阶段误接。
    - 落盘位置固定为 data/decision_dataset/ground_truth.jsonl（独立于训练分片）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

# ground_truth 唯一落盘位置（独立文件，禁止并入 train/eval/test）
GROUND_TRUTH_FILENAME = "ground_truth.jsonl"


@dataclass
class GroundTruthRecord:
    decision_id: str
    fields: Dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"decision_id": self.decision_id, "ground_truth": self.fields}


def build_ground_truth(samples: List[dict], raw_logs: List[Path] | None = None) -> List[GroundTruthRecord]:
    """从原始日志提取「非公开」隐藏信息。

    当前真实日志（sgs-native-text/0.1）不包含全局牌堆顺序、未来事件或未公开的私有手牌，
    因此返回空列表；此函数的存在是为固定隔离边界，而非产出伪造数据。
    """
    return []
