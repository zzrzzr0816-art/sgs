"""§7 流水线编排：Raw Native Log → ... → DecisionSample JSONL + Dataset Report。

    原生日志 → Log Normalizer → Event Parser → Event Stream
             → State Builder → Decision Window Detector
             → Belief Builder → Skill IR Loader → Legal Action Generator
             → Decision Sample Builder → Dataset Validator → JSONL

本模块只做编排与落盘，不做任何语义猜测；所有失败样本按其标记进入 unsupported/invalid 分桶，
并在报告中给出原因与「是否 Parser Gap / 是否 Skill IR Gap / 是否日志信息不足」（§33）。
"""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from ..registry import Registry
from .dataset_common import PARSER_VERSION, SCHEMA_VERSION
from .dataset_validator import DatasetValidator
from .event_parser import parse_log
from .ground_truth import GROUND_TRUTH_FILENAME, build_ground_truth
from .log_normalizer import LOG_FORMAT, normalize_file_multi
from .sample_builder import DecisionSampleBuilder
from .skill_ir_loader import SkillIRLoader
from .splitter import assign_splits

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT = ROOT / "data" / "decision_dataset"
DEFAULT_REPORTS = ROOT / "data" / "dataset_reports"


@dataclass
class DatasetBuildResult:
    samples: List[dict] = field(default_factory=list)
    buckets: Dict[str, List[dict]] = field(default_factory=dict)
    split: dict = field(default_factory=dict)
    match_meta: List[dict] = field(default_factory=list)
    validation: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)
    written: Dict[str, str] = field(default_factory=dict)


def _percentile(vals: Sequence[int], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    if len(s) == 1:
        return float(s[0])
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 2)


def compute_stats(samples: List[dict], match_meta: List[dict], split: dict) -> dict:
    from collections import Counter

    flags = Counter()
    wtype = Counter()
    per_general = Counter()
    per_skill = Counter()
    belief_comp = Counter()
    match_kind = Counter()
    la_completeness = Counter()
    la_counts: List[int] = []
    skill_windows = 0
    skill_executable = 0
    unparsed_total = 0

    for s in samples:
        st = s.get("status", {})
        for f in st.get("flags", []):
            flags[f] += 1
        wtype[(s.get("decision_window") or {}).get("type", "?")] += 1
        actor = s.get("actor", {})
        if actor.get("general_id"):
            per_general[actor["general_id"]] += 1
        w = s.get("decision_window", {})
        act = s.get("actual_action") or {}
        if w.get("type") == "SKILL_ACTIVATION" and act.get("skill"):
            per_skill[act["skill"]] += 1
            skill_windows += 1
            if s.get("active_skill_ir"):
                skill_executable += 1
        la_counts.append(len(s.get("legal_actions") or []))
        belief_comp[(s.get("belief_state") or {}).get("completeness", "?")] += 1
        match_kind[s.get("legal_action_match", "?")] += 1
        la_completeness[s.get("legal_actions_completeness", "?")] += 1
    for m in match_meta:
        unparsed_total += m.get("unparsed", 0)

    total = len(samples)
    matched = match_kind.get("STRICT", 0) + match_kind.get("LENIENT", 0)
    return {
        "matches_read": len(match_meta),
        "samples_total": total,
        "per_window_type": dict(wtype),
        "per_general": dict(per_general),
        "per_skill": dict(per_skill),
        "flag_histogram": dict(flags),
        "legal_actions_count": {
            "avg": round(statistics.fmean(la_counts), 2) if la_counts else 0.0,
            "p50": _percentile(la_counts, 0.5),
            "p95": _percentile(la_counts, 0.95),
            "max": max(la_counts) if la_counts else 0,
        },
        "legal_action_match": {
            "strict": match_kind.get("STRICT", 0),
            "lenient": match_kind.get("LENIENT", 0),
            "unsupported": match_kind.get("UNSUPPORTED", 0),
            "none": match_kind.get("NONE", 0),
            "matched_rate": round(matched / total, 4) if total else 0.0,
            "strict_rate": round(match_kind.get("STRICT", 0) / total, 4) if total else 0.0,
        },
        "legal_actions_completeness": dict(la_completeness),
        "skill_ir": {
            "skill_windows": skill_windows,
            "executable_hit": skill_executable,
            "hit_rate": round(skill_executable / skill_windows, 4) if skill_windows else 0.0,
        },
        "belief_completeness": dict(belief_comp),
        "split_sizes": split.get("match_sizes", {}),
        "unparsed_lines_total": unparsed_total,
    }


def render_report_md(stats: dict, validation: dict, match_meta: List[dict]) -> str:
    """把构建统计渲染为可读的 dataset_report.md（§18 产物之一，构建时自动生成，保证可复现）。"""
    la = stats.get("legal_actions_count", {})
    lm = stats.get("legal_action_match", {})
    compl = stats.get("legal_actions_completeness", {})
    sir = stats.get("skill_ir", {})
    buckets = stats.get("bucket_sizes", {})
    lines: List[str] = []
    lines.append("# Decision Dataset 报告（训练数据阶段 §30）")
    lines.append("")
    lines.append(f"- schema_version: `{stats.get('schema_version')}`")
    lines.append(f"- parser_version: `{stats.get('parser_version')}`")
    lines.append(f"- split_seed: `{stats.get('split_seed')}`（按 match_id 切分，§20）")
    lines.append("")
    lines.append("## 1. 规模")
    lines.append("")
    lines.append("| 指标 | 值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 读取真实对局 | {stats.get('matches_read')} |")
    lines.append(f"| Decision Samples 总数 | {stats.get('samples_total')} |")
    lines.append(f"| valid / unsupported / invalid | {buckets.get('valid', 0)} / "
                 f"{buckets.get('unsupported', 0)} / {buckets.get('invalid', 0)} |")
    lines.append(f"| 未解析日志行累计 | {stats.get('unparsed_lines_total')} |")
    lines.append("")
    lines.append("### 决策窗口类型分布")
    lines.append("")
    lines.append("| 窗口类型 | 数量 |")
    lines.append("| --- | --- |")
    for k, v in sorted(stats.get("per_window_type", {}).items(), key=lambda x: -x[1]):
        lines.append(f"| {k} | {v} |")
    lines.append("")
    lines.append("### Level 3 阻塞标记直方图（§4）")
    lines.append("")
    lines.append("| 标记 | 数量 | 含义 |")
    lines.append("| --- | --- | --- |")
    reasons = {
        "MISSING_CONTEXT": "原生日志缺关键上下文（阵容/手牌/阶段…）→ 不可用于训练",
        "UNSUPPORTED_RULE": "技能不可执行（Skill IR 未覆盖）→ 排除",
        "LEGAL_ACTION_MISMATCH": "actual_action 不在枚举 legal_actions 中",
        "HIDDEN_INFO_LEAK": "疑似隐藏信息（须为 0）",
    }
    for k, v in sorted(stats.get("flag_histogram", {}).items(), key=lambda x: -x[1]):
        lines.append(f"| {k} | {v} | {reasons.get(k, '')} |")
    lines.append("")
    lines.append("## 2. Legal Actions 与对齐（§15 / §29-E）")
    lines.append("")
    lines.append(f"- 平均候选数 avg={la.get('avg')}，P50={la.get('p50')}，"
                 f"P95={la.get('p95')}，max={la.get('max')}")
    lines.append(f"- 候选集完备度：COMPLETE={compl.get('COMPLETE', 0)}，"
                 f"PARTIAL_OBSERVABLE_ONLY={compl.get('PARTIAL_OBSERVABLE_ONLY', 0)}，"
                 f"UNAVAILABLE={compl.get('UNAVAILABLE', 0)}")
    lines.append(f"- 实际动作合法匹配：STRICT={lm.get('strict')}，LENIENT={lm.get('lenient')}，"
                 f"UNSUPPORTED={lm.get('unsupported', 0)}，NONE={lm.get('none')}，"
                 f"匹配率={lm.get('matched_rate')}")
    lines.append(f"- 严格匹配率（仅 STRICT）：{lm.get('strict_rate')}")
    lines.append("- 说明：legal_actions 为 observable-only 枚举（仅已知手牌/可观察技能），"
                 "在缺少手牌声明的日志上必然不全 → NONE 属**日志信息不足**而非静默修正（§4/§15）。")
    lines.append("- 说明：`LEGAL_ACTION_MISMATCH` 仅在候选集**完全可枚举**（COMPLETE）却仍未命中 actual_action 时判定；"
                 "`PARTIAL_OBSERVABLE_ONLY`（日志未展示手牌牌面）与 `UNAVAILABLE`（技能未通过 Executable IR，"
                 "候选集不可得）均记为「无法判定」，不判 MISMATCH（§15/§16/§17/§33）。")
    lines.append("")
    lines.append("## 3. Skill IR 命中（§16 / §17 / §30-14）")
    lines.append("")
    lines.append(f"- 技能决策窗口：{sir.get('skill_windows')}")
    lines.append(f"- 命中可执行 IR：{sir.get('executable_hit')}（hit_rate={sir.get('hit_rate')}）")
    lines.append("- 未命中的技能窗口一律带 `UNSUPPORTED_RULE` 并进入 `unsupported.jsonl`，不静默执行。")
    lines.append("")
    lines.append("## 4. Belief 完备度（§12）")
    lines.append("")
    for k, v in sorted(stats.get("belief_completeness", {}).items(), key=lambda x: -x[1]):
        lines.append(f"- {k}: {v}")
    lines.append("")
    lines.append("## 5. 分片（§20）")
    lines.append("")
    lines.append(f"- train={stats.get('split_sizes', {}).get('train', 0)}，"
                 f"eval={stats.get('split_sizes', {}).get('eval', 0)}，"
                 f"test={stats.get('split_sizes', {}).get('test', 0)}（单位：match）")
    lines.append("")
    lines.append("## 6. Dataset Validator 独立校验（§19）")
    lines.append("")
    lines.append(f"- 通过 {validation.get('passed', 0)}/{validation.get('total', 0)}，"
                 f"失败 {validation.get('failed', 0)}")
    lines.append(f"- 失败项计数：{validation.get('checks_failed_counts', {})}")
    lines.append(f"- **隐藏信息泄漏检测 = {validation.get('hidden_info_leak_detected')}（应为 0）**")
    lines.append("")
    lines.append("## 7. 逐场元信息")
    lines.append("")
    lines.append("| match_id | 窗口数 | 未解析 | 阵容完整 | roster |")
    lines.append("| --- | --- | --- | --- | --- |")
    for m in match_meta:
        lines.append(f"| {m.get('match_id')} | {m.get('windows')} | {m.get('unparsed')} | "
                     f"{m.get('roster_complete')} | {'、'.join(m.get('roster', []))} |")
    lines.append("")
    lines.append("> 注：标签格式（`[MATCH NN]`）各场均由 `[SETUP]` 显式声明 4 人阵容，均为阵容完整；"
                 "散文中的省略简称（如「卧龙」→「卧龙诸葛」）已按唯一映射归一到声明原名（§25）。"
                 "`real_001` 为早期自由文本日志，全文仅出现 3 名武将、且无阵容/阵营声明，"
                 "属**日志信息本身不足**，其窗口按 §4/§33 记 `MISSING_CONTEXT` 并排除（正确性优先于样本数量）。")
    lines.append("")
    return "\n".join(lines)


def _write_jsonl(path: Path, items: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")


def build_dataset(raw_logs: Sequence[Path], *, out_dir: Optional[Path] = None,
                  reports_dir: Optional[Path] = None, split_seed: int = 20261007,
                  recent_events: int = 10, write: bool = True,
                  registry: Optional[Registry] = None) -> DatasetBuildResult:
    registry = registry or Registry()
    loader = SkillIRLoader(registry)
    out_dir = Path(out_dir) if out_dir else DEFAULT_OUT
    reports_dir = Path(reports_dir) if reports_dir else DEFAULT_REPORTS

    res = DatasetBuildResult()
    match_ids: List[str] = []

    for path in raw_logs:
        # 一个文件可能含多场（§18：[MATCH NN] 标签格式）→ 逐场独立构建
        for normalized in normalize_file_multi(path):
            parsed = parse_log(normalized)
            builder = DecisionSampleBuilder(
                registry, loader, source_file=str(path),
                log_format=normalized.log_format or LOG_FORMAT,
                parser_version=PARSER_VERSION, recent_events=recent_events,
                split_seed=split_seed,
            )
            mr = builder.build_match(normalized, parsed)
            res.samples.extend(mr.samples)
            match_ids.append(mr.match_id)
            res.match_meta.append({
                "match_id": mr.match_id, "source_file": mr.source_file,
                "windows": mr.windows_total, "unparsed": len(mr.unparsed_lines),
                "roster": mr.roster, **mr.meta,
            })

    # 分片（按 match_id）
    split = assign_splits(match_ids, seed=split_seed)
    res.split = split.to_dict()
    for s in res.samples:
        s.setdefault("provenance", {})["split_seed"] = split_seed
        s["split"] = split.assignments.get(s.get("match_id"), "train")

    # 分桶
    buckets: Dict[str, List[dict]] = {"valid": [], "unsupported": [], "invalid": []}
    for s in res.samples:
        fl = set(s.get("status", {}).get("flags", []))
        if "UNSUPPORTED_RULE" in fl:
            buckets["unsupported"].append(s)
        elif not s.get("status", {}).get("valid", False):
            buckets["invalid"].append(s)
        else:
            buckets["valid"].append(s)
    res.buckets = buckets

    # 校验（独立于 Builder 结论）
    validator = DatasetValidator()
    rep = validator.validate(res.samples)
    res.validation = rep.to_dict()
    res.validation["hidden_info_leak_detected"] = res.validation["checks_failed_counts"].get("hidden_info_leak", 0)

    res.stats = compute_stats(res.samples, res.match_meta, res.split)
    res.stats["schema_version"] = SCHEMA_VERSION
    res.stats["parser_version"] = PARSER_VERSION
    res.stats["split_seed"] = split_seed
    res.stats["bucket_sizes"] = {k: len(v) for k, v in buckets.items()}

    if write:
        by_split = {"train": [], "eval": [], "test": []}
        for s in buckets["valid"]:
            by_split.setdefault(s.get("split", "train"), []).append(s)
        for name in ("train", "eval", "test"):
            p = out_dir / f"{name}.jsonl"
            _write_jsonl(p, by_split[name])
            res.written[name] = str(p)
        _write_jsonl(out_dir / "unsupported.jsonl", buckets["unsupported"])
        res.written["unsupported"] = str(out_dir / "unsupported.jsonl")
        _write_jsonl(out_dir / "invalid.jsonl", buckets["invalid"])
        res.written["invalid"] = str(out_dir / "invalid.jsonl")

        gt = build_ground_truth(res.samples, list(raw_logs))
        _write_jsonl(out_dir / GROUND_TRUTH_FILENAME, [g.to_dict() for g in gt])
        res.written["ground_truth"] = str(out_dir / GROUND_TRUTH_FILENAME)

        reports_dir.mkdir(parents=True, exist_ok=True)
        (reports_dir / "dataset_report.json").write_text(
            json.dumps({"stats": res.stats, "validation": res.validation,
                        "match_meta": res.match_meta}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        res.written["dataset_report"] = str(reports_dir / "dataset_report.json")

        (reports_dir / "dataset_report.md").write_text(
            render_report_md(res.stats, res.validation, res.match_meta), encoding="utf-8")
        res.written["dataset_report_md"] = str(reports_dir / "dataset_report.md")

    return res
