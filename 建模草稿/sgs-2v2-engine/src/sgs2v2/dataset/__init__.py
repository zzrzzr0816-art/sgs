"""sgs2v2.dataset —— 真实原生日志驱动的决策数据集构建（训练数据阶段）。

对应《三国杀 2v2 AI｜训练数据阶段交接文档 v1.0》§7 流水线：
    log_normalizer → event_parser → state_builder → decision_detector
    → belief_builder + skill_ir_loader → legal_actions → sample_builder
    → dataset_validator → splitter → JSONL

对外主入口：build_dataset()
"""

from __future__ import annotations

from .belief_builder import BeliefBuilder
from .dataset_common import BLOCKING_FLAGS, PARSER_VERSION, SCHEMA_VERSION, SKILL_IR_VERSION
from .dataset_validator import DatasetValidator, ValidationReport, load_schema
from .decision_detector import DecisionWindow, detect_windows
from .event_parser import Event, ParsedLog, parse_log
from .legal_actions import build_legal_actions, match_actual
from .log_normalizer import LOG_FORMAT, NormalizedLog, normalize_file, normalize_text
from .pipeline import DatasetBuildResult, build_dataset, compute_stats, render_report_md
from .sample_builder import DecisionSampleBuilder, MatchBuildResult
from .skill_ir_loader import SkillIRLoader
from .splitter import assign_splits
from .state_builder import StateBuilder

__all__ = [
    "build_dataset", "compute_stats", "render_report_md", "DatasetBuildResult",
    "normalize_file", "normalize_text", "NormalizedLog", "LOG_FORMAT",
    "Event", "ParsedLog", "parse_log",
    "StateBuilder", "BeliefBuilder",
    "DecisionWindow", "detect_windows",
    "SkillIRLoader", "build_legal_actions", "match_actual",
    "DecisionSampleBuilder", "MatchBuildResult",
    "DatasetValidator", "ValidationReport", "assign_splits", "load_schema",
    "SCHEMA_VERSION", "SKILL_IR_VERSION", "PARSER_VERSION", "BLOCKING_FLAGS",
]
