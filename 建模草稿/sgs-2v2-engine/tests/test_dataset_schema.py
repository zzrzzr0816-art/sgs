# -*- coding: utf-8 -*-
"""dataset Schema 自检：§5 DecisionSample schema、§19-1 Schema 校验、§28-P1 正/负样本。

覆盖：
    - decision-sample.schema.json 可加载且为合法 JSON Schema；
    - 一个手工构造的「合法样本」通过 Schema 校验；
    - 缺必需字段 / 枚举越界 / 类型错误 的「非法样本」被拒（负样本）；
    - 真实原生日志端到端产出的样本，逐条通过 Schema 校验（正样本，真实驱动）。

直接运行：python 测试/test_dataset_schema.py
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgs2v2.dataset import build_dataset  # noqa: E402
from sgs2v2.dataset.dataset_validator import DatasetValidator, load_schema  # noqa: E402

CHECKS = 0


def check(cond: bool, msg: str) -> None:
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def _schema_issues(sample: dict) -> list:
    return [i for i in DatasetValidator().validate_one(sample) if i.check == "schema"]


def minimal_valid_sample() -> dict:
    """一个结构完整、仅供 Schema 校验用的最小合法样本（字段值刻意取最简）。"""
    return {
        "schema_version": "sgs-decision/0.1",
        "decision_id": "demo_match:w0001",
        "match_id": "demo_match",
        "timestamp": None,
        "actor": {"player_id": "P1", "seat_id": 0, "relation": "SELF"},
        "decision_window": {
            "window_id": "w0001", "type": "PLAY_PHASE_ACTION",
            "phase": "PLAY", "round": 1, "turn_player": "P1", "line_no": 5,
        },
        "recent_events": [
            {"event_id": "e0001", "type": "MATCH_START", "line_no": 1,
             "source_line": "对局开始", "parse_confidence": 1.0, "payload": {}},
        ],
        "observable_state": {
            "players": {
                "P1": {"player_id": "P1", "seat_id": 0, "team": None, "general_id": "g031",
                       "max_hp": 4, "hp": 4, "hp_known": True, "alive": True,
                       "equipment": [], "judge_zone": [], "known_hand": [], "hand_count": None},
            },
            "current_phase": "PLAY", "current_turn_player": "P1",
            "roster_complete": True, "unknown_fields": [],
        },
        "belief_state": {"opponent_hand_estimate": {}, "notes": []},
        "active_skill_ir": [],
        "rule_state": {"phase": "PLAY", "turn_player": "P1", "round": 1},
        "legal_actions": [
            {"action_id": "w0001/a000", "action": "END_PLAY_PHASE",
             "card": None, "skill": None, "target": None, "source": "observable_only",
             "usable": True},
        ],
        "legal_actions_completeness": "PARTIAL_OBSERVABLE_ONLY",
        "actual_action": {"action_id": "obs", "action": "END_PLAY_PHASE",
                          "card": None, "source": "observed_log", "usable": True},
        "outcome": {"team_result": None, "match_result": None},
        "labels": {"preferred_action": None, "action_rank": None,
                   "action_quality": None, "state_value": None},
        "status": {"valid": True, "flags": [], "reasons": [],
                   "is_parser_gap": False, "is_skill_ir_gap": False,
                   "log_info_insufficient": False},
        "provenance": {"source_file": "demo.txt", "line_no": 5,
                       "log_format": "sgs-native-text/0.1",
                       "parser_version": "dataset/0.1.0",
                       "skill_ir_version": "sgs-skill-ir/0.1", "split_seed": 20261007},
    }


def null_():
    return None


def main() -> int:
    # 1. Schema 文件可加载
    schema = load_schema()
    check(isinstance(schema, dict), "decision-sample.schema.json 应可加载为 dict")
    check(schema.get("$schema", "").endswith("2020-12/schema"), "应为 draft 2020-12")

    # 2. 正样本：合法样本通过
    good = minimal_valid_sample()
    check(_schema_issues(good) == [], f"合法样本不应有 schema 问题：{_schema_issues(good)}")

    # 3. 负样本 a：缺必需字段
    bad_missing = minimal_valid_sample()
    bad_missing.pop("legal_actions")
    check(_schema_issues(bad_missing) != [], "缺 legal_actions 应被 Schema 拒绝")

    # 4. 负样本 b：枚举越界（窗口类型非法）
    bad_enum = minimal_valid_sample()
    bad_enum["decision_window"]["type"] = "NOT_A_WINDOW"
    check(_schema_issues(bad_enum) != [], "非法窗口类型应被 Schema 拒绝")

    # 5. 负样本 c：类型错误（hp 非整数）
    bad_type = minimal_valid_sample()
    bad_type["observable_state"]["players"]["P1"]["hp"] = "很多"
    check(_schema_issues(bad_type) != [], "hp 类型错误应被 Schema 拒绝")

    # 6. 负样本 d：schema_version 常量不符
    bad_ver = minimal_valid_sample()
    bad_ver["schema_version"] = "sgs-decision/9.9"
    check(_schema_issues(bad_ver) != [], "schema_version 不符应被拒绝")

    # 7. 真实端到端：所有样本通过 Schema 校验
    raw = sorted((ROOT / "data" / "raw_logs").glob("*.txt"))
    check(len(raw) >= 1, "data/raw_logs 应至少存在 1 份真实日志")
    res = build_dataset(raw, write=False)
    check(len(res.samples) > 0, "真实日志应产出至少 1 条样本")
    offenders = [s.get("decision_id") for s in res.samples if _schema_issues(s)]
    check(offenders == [], f"真实样本应全部通过 Schema 校验，违规：{offenders[:5]}")

    print(f"[test_dataset_schema] OK  检查点={CHECKS}  真实样本={len(res.samples)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
