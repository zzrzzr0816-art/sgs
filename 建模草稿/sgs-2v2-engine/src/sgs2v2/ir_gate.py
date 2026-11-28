# -*- coding: utf-8 -*-
"""Candidate IR → Executable IR 门禁（路线调整后的核心组件）。

固定流水线（用户要求 3）：

    Skill Text
      → Semantic Compiler
      → Candidate IR                （semantic_compiler.CandidateIR，**不可执行**）
      → Schema Validation           （skill_ir.validate_ir）
      → Rule Consistency Check      （skill_ir.consistency_check）
      → Reference Validation        （本模块，基于 Registry）
      → Auto Test                   （§24.1 八类用例骨架 + 确定性可判定性）
      → Independent Verification     （ir_verifier.verify_ir，**独立重读原文**）
      → PASS：Executable IR
      → FAIL：Unsupported Rule

硬约束：
    * Candidate IR 不得直接进入规则引擎。只有 ``run_gate`` 返回 PASS 的 IR 才会被登记为
      Executable（见 ``mark_executable`` / ``is_executable`` / ``assert_executable``）。
    * **置信度不参与判定**（用户要求 4）：``CandidateIR.confidence`` 只写入报告附注，
      五道门禁全部是确定性检查，任何一道失败即 FAIL。
    * 门禁失败必须输出 §24.2 Unsupported Rule（原始文本 / 无法映射部分 / 缺失原语 /
      建议扩展 / 影响范围），禁止静默猜测。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Iterator, Mapping, Sequence

from . import skill_ir as S
from . import ir_verifier as V
from .registry import Registry

# ------------------------------------------------------------------ 门禁阶段顺序
STAGE_ORDER: tuple[str, ...] = (
    "schema_validation",
    "rule_consistency",
    "reference_validation",
    "auto_test",
    "independent_verification",
)
STAGE_LABELS: Mapping[str, str] = {
    "schema_validation": "Schema 校验（§24 第一道）",
    "rule_consistency": "规则一致性检查（§24 第二道）",
    "reference_validation": "引用完整性校验（§25/§30）",
    "auto_test": "§24.1 自动测试",
    "independent_verification": "独立验证（§24 第五道）",
}


class GateError(RuntimeError):
    """门禁使用错误（例如把 Candidate IR 当 Executable 使用）。"""


# ------------------------------------------------------------------ Candidate IR
@dataclass
class CandidateIR:
    """语义模型 / Pattern Parser 产出的**候选** IR。未过门禁前一律不可执行。"""

    skill_id: str
    raw_text: str
    ir: dict[str, Any] | None
    source: str = "SEMANTIC"          # PATTERN | SEMANTIC
    evidence: list[str] = field(default_factory=list)
    confidence: float | None = None   # 仅作报告附注，**不参与**门禁判定
    unparsed_clauses: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def executable(self) -> bool:  # 候选阶段永远 False
        return False

    def to_json(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id, "source": self.source,
            "confidence": self.confidence, "evidence": list(self.evidence),
            "unparsed_clauses": list(self.unparsed_clauses), "note": self.note,
            "ir": self.ir,
        }

    @classmethod
    def from_parse_result(cls, res: "S.ParseResult", raw_text: str, *,
                          source: str = "PATTERN") -> "CandidateIR":
        """把 Pattern Parser 的 ParseResult 包装成 Candidate IR（走同一门禁）。"""
        return cls(skill_id=res.skill_id, raw_text=raw_text, ir=res.ir,
                   source=source, note=res.note)


# ------------------------------------------------------------------ 门禁阶段结果
@dataclass
class GateStage:
    name: str
    order: int
    passed: bool
    detail: str
    problems: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"stage": self.name, "label": STAGE_LABELS.get(self.name, self.name),
                "order": self.order, "passed": self.passed, "detail": self.detail,
                "problems": list(self.problems)}


# ------------------------------------------------------------------ 门禁总报告
@dataclass
class GateReport:
    skill_id: str
    source: str
    confidence: float | None
    stages: list[GateStage] = field(default_factory=list)
    executable_ir: dict[str, Any] | None = None
    unsupported: "S.UnsupportedRule | None" = None
    gap_kind: str | None = None
    elapsed_ms: float = 0.0

    @property
    def passed(self) -> bool:
        return self.executable_ir is not None and all(s.passed for s in self.stages)

    @property
    def failed_stages(self) -> list[str]:
        return [s.name for s in self.stages if not s.passed]

    @property
    def problems(self) -> list[str]:
        out: list[str] = []
        for s in self.stages:
            out.extend(f"[{s.name}] {p}" for p in s.problems)
        return out

    def render(self) -> str:
        head = "EXECUTABLE" if self.passed else "REJECTED"
        lines = [f"[GATE {head}] {self.skill_id}｜来源 {self.source}｜"
                 f"置信度 {self.confidence if self.confidence is not None else '-'}（不参与判定）"]
        for s in self.stages:
            mark = "ok" if s.passed else "!!"
            lines.append(f"  {mark} {s.order}.{s.name}：{s.detail}")
            for p in s.problems:
                lines.append(f"     - {p}")
        if self.passed:
            lines.append("  → 产出 Executable IR")
        else:
            lines.append(f"  → 产出 Unsupported Rule（缺口类别：{self.gap_kind or '未归类'}）")
        return "\n".join(lines)

    def to_json(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id, "source": self.source,
            "confidence": self.confidence, "confidence_used_for_decision": False,
            "passed": self.passed, "failed_stages": self.failed_stages,
            "gap_kind": self.gap_kind, "elapsed_ms": round(self.elapsed_ms, 4),
            "stages": [s.to_json() for s in self.stages],
            "executable_ir": self.executable_ir,
            "unsupported": self.unsupported.to_json() if self.unsupported else None,
        }


# ------------------------------------------------------------------ Executable 登记
_EXECUTABLE: dict[str, dict[str, Any]] = {}


def mark_executable(ir: Mapping[str, Any]) -> None:
    _EXECUTABLE[str(ir.get("skill_id"))] = copy.deepcopy(dict(ir))


def is_executable(skill_id: str) -> bool:
    return skill_id in _EXECUTABLE


def assert_executable(ir: Mapping[str, Any] | None) -> dict[str, Any]:
    """规则引擎取用 IR 前的唯一入口：未过门禁的 Candidate IR 一律拒绝。"""
    if not ir or not isinstance(ir, Mapping):
        raise GateError("空白 IR 不可执行：Candidate IR 必须先通过 Candidate→Executable 门禁")
    sid = str(ir.get("skill_id"))
    if sid not in _EXECUTABLE:
        raise GateError(
            f"{sid} 仍为 Candidate IR（未通过门禁），禁止进入规则引擎。"
            f"请先调用 ir_gate.run_gate 取得 PASS。")
    return _EXECUTABLE[sid]


# ------------------------------------------------------------------ 引用校验
_REF_ID_KEYS = ("card_def_id",)
_REF_SKILL_KEYS = ("skill_id",)
_REF_GENERAL_KEYS = ("general_id", "from_general", "to_general")
_VIRTUAL_NAME_KEYS = ("virtual_name",)


def _iter_nodes(node: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(node, Mapping):
        for k, v in node.items():
            here = f"{path}/{k}" if path else str(k)
            yield here, v
            yield from _iter_nodes(v, here)
    elif isinstance(node, (list, tuple)):
        for i, v in enumerate(node):
            yield from _iter_nodes(v, f"{path}[{i}]")


def reference_check(ir: Mapping[str, Any], registry: Registry) -> list[str]:
    """第三道：所有 card_def_id / skill_id / general_id / virtual_name 必须能在 Registry 命中。"""
    problems: list[str] = []
    for path, val in _iter_nodes(ir):
        key = path.rsplit("/", 1)[-1].split("[")[0]
        if val is None or val == "":
            continue
        # 忽略 SkillIR 自身的 skill_id（等于本条技能）
        if key in _REF_SKILL_KEYS and path == "skill_id":
            continue
        if key in _REF_ID_KEYS and isinstance(val, str):
            if val not in registry.card_by_id:
                problems.append(f"{path}={val!r} 不在牌库（§30 禁止按字面猜 card_def_id）")
        elif key in _REF_SKILL_KEYS and isinstance(val, str):
            if val not in registry.skill_by_id:
                problems.append(f"{path}={val!r} 不是已知技能")
        elif key in _REF_GENERAL_KEYS and isinstance(val, str):
            if val not in registry.general_by_id:
                problems.append(f"{path}={val!r} 不是已知武将")
        elif key in _VIRTUAL_NAME_KEYS and isinstance(val, str):
            bare = val.strip("【】")
            if bare not in registry.card_by_name:
                problems.append(f"{path}={val!r} 虚拟牌名无法解析到牌库条目")
    # 本条技能自身必须存在
    sid = ir.get("skill_id")
    if isinstance(sid, str) and sid not in registry.skill_by_id:
        problems.append(f"skill_id={sid!r} 不在技能注册表")
    return problems


# ------------------------------------------------------------------ 自动测试
def auto_test(ir: Mapping[str, Any]) -> tuple[bool, str, list[str]]:
    """§24.1：生成八类用例骨架，并做确定性可判定性检查。"""
    problems: list[str] = []
    try:
        tests = S.generate_skill_tests(ir)
    except Exception as exc:  # pragma: no cover - 生成器异常即门禁失败
        return False, f"用例生成异常：{exc}", [f"generate_skill_tests 抛出 {exc!r}"]

    n_triggers = len(ir.get("triggers", []) or [])
    expected_n = n_triggers * len(S.TEST_CATEGORIES)
    if len(tests) != expected_n:
        problems.append(f"用例数 {len(tests)} != 期望 {expected_n}（{n_triggers} trigger × 8 类）")
    for t in tests:
        if not t.get("test_id") or not t.get("expected") or "given" not in t:
            problems.append(f"用例结构不完整：{t.get('test_id')!r}")
            break

    # 条件必须可被确定性求值（不得抛异常），且在满足/不满足两侧可分辨
    for i, tr in enumerate(ir.get("triggers", []) or [], 1):
        cond = tr.get("condition")
        if not cond:
            continue
        try:
            V.eval_condition(cond, {"condition_holds": True})
            V.eval_condition(cond, {"condition_holds": False})
        except Exception as exc:
            problems.append(f"trigger#{i} 条件不可确定性求值：{exc!r}")

    # 每个 trigger 至少要有一个 cost 或 effect（纯空壳视为不可执行）
    for i, tr in enumerate(ir.get("triggers", []) or [], 1):
        if not (tr.get("cost") or tr.get("effects")):
            problems.append(f"trigger#{i} 既无 cost 也无 effects，属空壳 IR")

    detail = f"生成 {len(tests)} 条用例（{n_triggers} trigger × {len(S.TEST_CATEGORIES)} 类）"
    return (not problems), detail, problems


# ------------------------------------------------------------------ 缺口归类
def classify_gap(candidate: CandidateIR, report: GateReport) -> str | None:
    """把门禁失败归入四类缺口之一（用户要求 5/6）。"""
    try:
        from . import gap_taxonomy as G
    except Exception:  # pragma: no cover
        return None
    if report.failed_stages == ["reference_validation"]:
        return G.GAP_REFERENCE
    try:
        rec = G.classify_skill(candidate.skill_id, candidate.raw_text)
    except Exception:  # pragma: no cover
        return None
    return rec.primary


# ------------------------------------------------------------------ 主门禁入口
def run_gate(candidate: CandidateIR, *, registry: Registry | None = None,
             adv: bool = False) -> GateReport:
    """执行固定流水线；返回 GateReport（PASS 时含 Executable IR）。"""
    import time
    t0 = time.perf_counter()

    rep = GateReport(skill_id=candidate.skill_id, source=candidate.source,
                     confidence=candidate.confidence)
    ir = candidate.ir

    def stage(name: str, passed: bool, detail: str, problems: Sequence[str] = ()) -> None:
        rep.stages.append(GateStage(name, len(rep.stages) + 1, passed, detail, list(problems)))

    # 1) Schema Validation
    if ir is None:
        stage("schema_validation", False, "无 Candidate IR（编译器未产出 IR）",
              ["Candidate IR 为空"])
    else:
        try:
            S.validate_ir(ir)
            stage("schema_validation", True, "$defs/SkillIR 校验通过")
        except S.SkillIRError as exc:
            first = exc.args[0].splitlines() if exc.args else [str(exc)]
            stage("schema_validation", False, "IR 结构不符合 Schema",
                  [l for l in first if l][:6])

    # 2) Rule Consistency Check
    if ir is not None:
        cons = S.consistency_check(ir)
        stage("rule_consistency", not cons,
              f"一致性问题 {len(cons)} 项" if cons else "无一致性问题", cons)

    # 3) Reference Validation
    if ir is not None:
        if registry is None:
            stage("reference_validation", False, "未提供 Registry，无法完成 §25 引用校验",
                  ["Reference Validation 需要 Registry；§25 禁止跳过引用校验继续执行"])
        else:
            refs = reference_check(ir, registry)
            stage("reference_validation", not refs,
                  f"引用问题 {len(refs)} 项" if refs else "全部引用命中 Registry", refs)

    # 4) Auto Test
    if ir is not None:
        ok, detail, problems = auto_test(ir)
        stage("auto_test", ok, detail, problems)

    # 5) Independent Verification
    if ir is not None:
        vr = V.verify_ir(ir, candidate.raw_text,
                         unparsed_clauses=tuple(candidate.unparsed_clauses))
        stage("independent_verification", vr.passed,
              f"检查 {len(vr.checks)} 项｜失败 {len(vr.failed_checks)} 项",
              vr.problems)

    if not rep.stages or any(not s.passed for s in rep.stages):
        rep.executable_ir = None
        rep.unsupported = _build_unsupported(candidate, rep)
        rep.gap_kind = classify_gap(candidate, rep)
    else:
        # PASS：Executable IR 是**原样**通过 Schema 的 IR（不得注入额外字段，SkillIR additionalProperties:false）
        rep.executable_ir = copy.deepcopy(dict(ir))
        mark_executable(rep.executable_ir)

    rep.elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return rep


def _build_unsupported(candidate: CandidateIR, rep: GateReport) -> "S.UnsupportedRule":
    """门禁失败 → §24.2 Unsupported Rule。"""
    frags: list["S.UnsupportedFragment"] = []
    for s in rep.stages:
        if s.passed:
            continue
        for p in (s.problems or [s.detail]):
            frags.append(S.UnsupportedFragment(
                fragment=f"[{s.name}] {p}",
                missing_primitive=f"门禁未通过：{STAGE_LABELS.get(s.name, s.name)}",
                suggested_extension=_stage_fix(s.name)))
    for c in candidate.unparsed_clauses:
        frags.append(S.UnsupportedFragment(
            fragment=c, missing_primitive="未映射子句（编译器未产出 IR）",
            suggested_extension="补充该子句的语义映射或按 §29 扩展 Schema"))
    return S.UnsupportedRule(
        skill_id=candidate.skill_id, raw_text=candidate.raw_text, fragments=frags,
        reason="Candidate IR 未通过全部门禁（" + "、".join(rep.failed_stages) + "）")


def _stage_fix(stage_name: str) -> str:
    return {
        "schema_validation": "修正 IR 结构；若属表达力不足按 §29 先修 Schema",
        "rule_consistency": "修正 activation/on_event/condition.op/原语 kind/usage_limit.scope",
        "reference_validation": "补齐牌库/技能/武将引用；禁止按字面猜 card_def_id（§30）",
        "auto_test": "补全 trigger 的 cost/effects 使条件可确定性求值",
        "independent_verification": "按独立验证报告补齐条件/激活/次数/目标/持续/实体牌等缺失信息",
    }.get(stage_name, "人工复核该阶段")


# ------------------------------------------------------------------ 批量
def run_gate_batch(candidates: Sequence[CandidateIR], *,
                   registry: Registry | None = None) -> list[GateReport]:
    return [run_gate(c, registry=registry) for c in candidates]


def render_batch(reports: Sequence[GateReport]) -> str:
    ok = sum(1 for r in reports if r.passed)
    lines = [f"门禁批次：{len(reports)} 条｜EXECUTABLE {ok}｜REJECTED {len(reports) - ok}"]
    for r in reports:
        tag = "EXECUTABLE" if r.passed else "REJECTED"
        why = "" if r.passed else f"｜失败 {'/'.join(r.failed_stages)}"
        lines.append(f"  [{tag}] {r.skill_id}{why}")
    return "\n".join(lines)
