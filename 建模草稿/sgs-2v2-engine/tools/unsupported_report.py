# -*- coding: utf-8 -*-
"""生成 §24.2 Unsupported Rule 缺口报告（供 Skill IR 覆盖率扩展阶段使用）。

开发文档 §24.2 要求：技能无法解析时必须停止，并输出
    Unsupported Rule / 原始技能文本 / 无法映射部分 / 当前缺失原语 / 建议扩展 / 影响范围。
本工具把 parse_all_skills 产出的全部 UNSUPPORTED 报告落盘为可复现的缺口清单：
    * data/skill_ir/unsupported_report.json  —— 逐技能完整报告（机器可读）
    * data/skill_ir/unsupported_report.md    —— 聚合摘要（人工评审用）

严格约束：本工具**只报告缺口，不构造任何 IR**（§24.2 禁止静默猜测）。

直接运行：python tools/unsupported_report.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgs2v2 import skill_ir as S  # noqa: E402
from sgs2v2.registry import Registry  # noqa: E402

OUT_JSON = ROOT / "data" / "skill_ir" / "unsupported_report.json"
OUT_MD = ROOT / "data" / "skill_ir" / "unsupported_report.md"
TZ = timezone(timedelta(hours=8))
UNCLASSIFIED = "（未识别子句语义，需人工标注）"


def main() -> int:
    reg = Registry()
    rep = S.parse_all_skills(reg)

    prim_hist: Counter = Counter()
    unclassified: list[tuple[str, str, str]] = []   # (skill_id, name, clause)
    by_skill_missing: dict[str, list[str]] = {}
    rules = []
    for u in rep.unsupported:
        s = reg.skill_by_id.get(u.skill_id, {})
        by_skill_missing[u.skill_id] = u.missing_primitives
        for f in u.fragments:
            prim_hist[f.missing_primitive] += 1
            if f.missing_primitive == UNCLASSIFIED:
                unclassified.append((u.skill_id, s.get("name", ""), f.fragment))
        rules.append({
            "skill_id": u.skill_id,
            "name": s.get("name", ""),
            "raw_text": u.raw_text,
            "reason": u.reason,
            "fragments": [f.to_json() for f in u.fragments],
            "missing_primitives": u.missing_primitives,
            "suggested_extensions": u.suggested_extensions,
            "impact": u.impact,
        })

    total_frag = sum(prim_hist.values())
    payload = {
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "spec": "§24.2 Unsupported Rule 缺口报告",
        "total_skills": rep.total,
        "parsed": len(rep.parsed),
        "unsupported": len(rep.unsupported),
        "coverage": round(rep.coverage, 6),
        "total_fragments": total_frag,
        "unclassified_fragments": len(unclassified),
        "missing_primitive_histogram": dict(prim_hist.most_common()),
        "rules": rules,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# §24.2 Unsupported Rule 缺口报告",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- 技能总数：{rep.total}｜PARSED：{len(rep.parsed)}｜UNSUPPORTED：{len(rep.unsupported)}"
        f"｜覆盖率：{rep.coverage:.1%}",
        f"- 无法映射片段总数：{total_frag}｜其中需人工标注：{len(unclassified)}",
        "",
        "## 当前缺失原语分布（按子句计）",
        "",
        "| 缺失原语 | 子句数 |",
        "| --- | ---: |",
    ]
    for k, v in prim_hist.most_common():
        lines.append(f"| {k} | {v} |")
    lines += ["", "## 高频无法映射片段（Top 40，需人工标注）", "", "| 技能 | 片段 |", "| --- | --- |"]
    for sid, name, frag in unclassified[:40]:
        lines.append(f"| {name}({sid}) | {frag} |")
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"unsupported_report: {len(rules)} 条技能报告 → {OUT_JSON.relative_to(ROOT)}")
    print(f"  片段总数 {total_frag}｜需人工标注 {len(unclassified)}")
    print(f"  缺失原语分布：{dict(prim_hist.most_common(6))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
