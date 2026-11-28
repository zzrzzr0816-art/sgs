"""dataset 子包公共常量（schema 版本、阻塞标记、隐藏信息键、分桶名）。"""

from __future__ import annotations

SCHEMA_VERSION = "sgs-decision/0.1"
SKILL_IR_VERSION = "sgs-skill-ir/0.1"
PARSER_VERSION = "dataset/0.1.0"

# 阻塞性标记：出现任一 → status.valid=False，样本不得进入训练集（§4）
BLOCKING_FLAGS = {
    "MISSING_CONTEXT",
    "UNSUPPORTED_RULE",
    "LEGAL_ACTION_MISMATCH",
    "HIDDEN_INFO_LEAK",
    "STATE_INCONSISTENT",
    "SCHEMA_INVALID",
    "TIME_CAUSALITY_VIOLATION",
}

# 隐藏信息（ground_truth）禁止键：命中即 HIDDEN_INFO_LEAK（§4 / §13 / §19）
# 仅收录「对局隐藏信息」语义的键；不含裸词 seed/未来 等易与数据集元信息混淆的泛化词。
HIDDEN_INFO_KEYS = (
    "ground_truth", "groundtruth", "true_hand", "actual_hand", "opponent_true_hand",
    "opponent_hand", "hidden_hand", "deck_order", "known_deck", "future_events",
    "future_event", "rng_seed", "rng_state",
    "真实手牌", "牌堆顺序", "未来事件", "隐藏信息",
)

# 明确安全的键：即便命中上面的子串也一律放行（非「对局隐藏信息」语义）。
# 注意：禁止词按子串匹配，故 §13 要求的合法 belief 字段会被误命中，必须在此显式放行。
HIDDEN_INFO_ALLOWKEYS = {
    "split_seed",              # 数据集切分种子（元信息）
    "schema_version", "skill_ir_version", "parser_version",
    "opponent_hand_estimate",  # §13 对手手牌「估计」：仅由可观察信息推断，非真实手牌
}

BUCKETS = ("valid", "unsupported", "invalid")
