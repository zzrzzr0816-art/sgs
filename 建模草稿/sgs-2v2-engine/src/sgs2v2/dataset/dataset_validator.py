"""§19 Dataset Validator：对 DecisionSample 逐条做独立校验（不信任 Builder 的结论）。

校验项（§19）：
    1. Schema 校验（schemas/decision-sample.schema.json；jsonschema 可用时严格校验）
    2. decision_id 唯一性
    3. 时间因果：recent_events 全部早于 decision_window.line_no，无未来事件
    4. 隐藏信息泄漏：递归扫描禁止键（ground_truth/真实手牌/牌堆顺序/未来事件…）
    5. 状态一致性：hp<=max_hp、阵亡者不再行动、计数非负、seat_id/player_id 唯一
    6. 决策窗口类型合法
    7. Legal Action：actual_action ∈ legal_actions（复用 match 结果）
    8. Executable IR：active_skill_ir 中不得含 UNSUPPORTED_RULE
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .dataset_common import HIDDEN_INFO_ALLOWKEYS, HIDDEN_INFO_KEYS

WINDOW_TYPES = {
    "PLAY_PHASE_ACTION", "RESPONSE_WINDOW", "SKILL_ACTIVATION", "TARGET_SELECTION",
    "CARD_SELECTION", "OPTION_SELECTION", "PASS_OR_DECLINE",
}

_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "decision-sample.schema.json"

try:  # pragma: no cover - 环境相关
    import jsonschema  # type: ignore

    _HAS_JSONSCHEMA = True
except Exception:  # pragma: no cover
    _HAS_JSONSCHEMA = False


@dataclass
class ValidationIssue:
    decision_id: str
    check: str
    message: str


@dataclass
class ValidationReport:
    total: int = 0
    passed: int = 0
    failed: int = 0
    checks: Dict[str, int] = field(default_factory=dict)
    issues: List[ValidationIssue] = field(default_factory=list)

    def add_check(self, name: str, bad: int) -> None:
        self.checks[name] = self.checks.get(name, 0) + bad

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "checks_failed_counts": self.checks,
            "issues": [i.__dict__ for i in self.issues],
        }


def _iter_keys(obj: Any, path: str = ""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield f"{path}.{k}" if path else str(k), k, v
            yield from _iter_keys(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _iter_keys(v, f"{path}[{i}]")


def load_schema() -> Optional[dict]:
    if not _SCHEMA_PATH.exists():
        return None
    return json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))


class DatasetValidator:
    def __init__(self, schema: Optional[dict] = None) -> None:
        self.schema = schema if schema is not None else load_schema()
        self._validator = None
        if _HAS_JSONSCHEMA and self.schema:
            try:
                self._validator = jsonschema.Draft202012Validator(self.schema)
            except Exception:  # pragma: no cover
                self._validator = None

    # ------------------------------------------------------------- helpers
    def _check_schema(self, s: dict) -> Optional[str]:
        if self._validator is not None:
            errs = sorted(self._validator.iter_errors(s), key=lambda e: e.path)
            if errs:
                e = errs[0]
                return f"{list(e.path)}: {e.message}"
            return None
        # 回退：必需键检查
        for k in ("schema_version", "decision_id", "match_id", "actor", "decision_window",
                  "recent_events", "observable_state", "belief_state", "legal_actions",
                  "actual_action", "status"):
            if k not in s:
                return f"缺少必需字段 {k}"
        return None

    def _check_hidden(self, s: dict) -> Optional[str]:
        for _full, key, _val in _iter_keys(s):
            lk = str(key).lower()
            if lk in HIDDEN_INFO_ALLOWKEYS:
                continue  # 数据集元信息（如 split_seed），非对局隐藏信息
            for bad in HIDDEN_INFO_KEYS:
                if bad.lower() in lk:
                    return f"字段名 {key!r} 命中隐藏信息禁止键 {bad!r}"
        return None

    def _check_causality(self, s: dict) -> Optional[str]:
        dl = (s.get("decision_window") or {}).get("line_no")
        if dl is None:
            return None
        for ev in (s.get("recent_events") or []):
            ln = ev.get("line_no")
            if ln is not None and ln >= dl:
                return f"recent_events 含未来事件（line_no={ln} >= decision line_no={dl}）"
        return None

    def _check_state(self, s: dict) -> Optional[str]:
        players = ((s.get("observable_state") or {}).get("players") or {})
        seats: Dict[Any, str] = {}
        for pid, p in players.items():
            if p.get("player_id") not in (None, pid):
                return f"player 键 {pid} 与 player_id {p.get('player_id')} 不一致"
            hp, mx = p.get("hp"), p.get("max_hp")
            if hp is not None and not isinstance(hp, int):
                return f"{pid}: hp 类型非法（{hp!r}，应为整数或 null）"
            if mx is not None and not isinstance(mx, int):
                return f"{pid}: max_hp 类型非法（{mx!r}，应为整数或 null）"
            if isinstance(hp, int) and isinstance(mx, int) and hp > mx:
                return f"{pid}: hp({hp}) > max_hp({mx})"
            for cnt_key in ("hand_count",):
                c = p.get(cnt_key)
                if isinstance(c, int) and c < 0:
                    return f"{pid}: {cnt_key} 为负 ({c})"
            sid = p.get("seat_id")
            if sid is not None:
                if sid in seats:
                    return f"seat_id {sid} 重复（{seats[sid]} 与 {pid}）"
                seats[sid] = pid
            if p.get("alive") is False and s.get("actor", {}).get("player_id") == pid:
                return f"阵亡角色 {pid} 出现在 actor 位置"
        return None

    def _check_ir(self, s: dict) -> Optional[str]:
        for ir in (s.get("active_skill_ir") or []):
            if isinstance(ir, dict) and ir.get("status") == "UNSUPPORTED":
                return "active_skill_ir 含 UNSUPPORTED 条目"
        for la in (s.get("legal_actions") or []):
            if la.get("action") == "UNSUPPORTED_RULE":
                return None  # 允许出现在 legal_actions 中作为「不可执行」标记
        return None

    # ------------------------------------------------------------- public
    def validate_one(self, s: dict) -> List[ValidationIssue]:
        did = s.get("decision_id", "?")
        issues: List[ValidationIssue] = []

        msg = self._check_schema(s)
        if msg:
            issues.append(ValidationIssue(did, "schema", msg))
        msg = self._check_hidden(s)
        if msg:
            issues.append(ValidationIssue(did, "hidden_info_leak", msg))
        msg = self._check_causality(s)
        if msg:
            issues.append(ValidationIssue(did, "time_causality", msg))
        msg = self._check_state(s)
        if msg:
            issues.append(ValidationIssue(did, "state_consistency", msg))
        msg = self._check_ir(s)
        if msg:
            issues.append(ValidationIssue(did, "executable_ir", msg))
        wt = (s.get("decision_window") or {}).get("type")
        if wt not in WINDOW_TYPES:
            issues.append(ValidationIssue(did, "decision_window", f"非法窗口类型 {wt!r}"))
        # Legal Action（§15/§19）：仅当候选集**完全可枚举**（completeness=COMPLETE）时，
        # 「actual_action 不在 legal_actions」才算校验失败；PARTIAL_OBSERVABLE_ONLY（日志未展示手牌牌面）
        # 与 UNAVAILABLE（技能未通过 Executable IR，候选集不可得）均属**无法判定**，不判失败（§33）。
        # 独立核验：legal_actions 中若含 UNSUPPORTED_RULE 标记，则该窗口候选集不可得，同样不判失败。
        has_unsupported_marker = any(
            (la or {}).get("action") == "UNSUPPORTED_RULE" for la in (s.get("legal_actions") or []))
        if s.get("legal_action_match") == "NONE" \
                and (s.get("legal_actions_completeness") == "COMPLETE") \
                and not has_unsupported_marker:
            issues.append(ValidationIssue(did, "legal_action",
                                          "actual_action 不在 legal_actions 中（候选完全可枚举）"))
        return issues

    def validate(self, samples: List[dict]) -> ValidationReport:
        rep = ValidationReport(total=len(samples))
        seen: Dict[str, int] = {}
        for s in samples:
            per = self.validate_one(s)
            did = s.get("decision_id", "?")
            if did in seen:
                per.append(ValidationIssue(did, "unique_decision_id", "decision_id 重复"))
            seen[did] = seen.get(did, 0) + 1
            if per:
                rep.failed += 1
                for i in per:
                    rep.add_check(i.check, 1)
                rep.issues.extend(per)
            else:
                rep.passed += 1
        return rep
