"""全池验收闸门：校验一次“全将覆盖”随机对局批次的报告是否达到引擎完成标准。

标准（目标 ⑤）：
1. 351 个已建模武将全部至少上场一次；
2. CRASH / STUCK / LOOP / STEP_LIMIT / ENGINE_DEFECTS / SKIPS 全部为 0；
3. 技能触发覆盖达到指定门槛（默认取报告自身数值，发布要求 701/701）。

用法：
  python -X utf8 脚本\\引擎全池验收.py --report 输出报告/引擎模糊测试_xxx.json
  python -X utf8 脚本\\引擎全池验收.py --report ... --min-skill-coverage 701
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def latest_report():
    reports = sorted((ROOT / "输出报告").glob("引擎模糊测试_*.json"),
                     key=lambda p: p.stat().st_mtime, reverse=True)
    return reports[0] if reports else None


def main(argv=None):
    parser = argparse.ArgumentParser(description="全池验收闸门")
    parser.add_argument("--report", default=None,
                        help="引擎模糊测试报告路径（默认取最新）")
    parser.add_argument("--min-skill-coverage", type=int, default=0)
    parser.add_argument("--extra-skills", nargs="*", default=None,
                        help="额外技能触发 JSON（与批次结果合并后判定覆盖率）")
    parser.add_argument("--coverage-stats", default=None,
                        help="技能覆盖统计.json（提供则为累计覆盖的权威口径）")
    parser.add_argument("--require-generals", type=int, default=351)
    args = parser.parse_args(argv)

    path = Path(args.report) if args.report else latest_report()
    if path is None or not path.exists():
        print("FAIL 找不到模糊测试报告")
        return 2
    report = json.loads(path.read_text(encoding="utf-8"))
    failures = []

    counts = report.get("counts") or {}
    for key in ("CRASH", "STUCK", "LOOP", "STEP_LIMIT", "ENGINE_DEFECTS",
                "SKIPS"):
        value = int(counts.get(key, 0) or 0)
        if value:
            failures.append(f"{key}={value}（要求 0）")

    generals = report.get("general_coverage") or {}
    covered = int(generals.get("covered_generals", 0) or 0)
    required = args.require_generals
    if covered < required:
        failures.append(f"武将覆盖 {covered}/{required}"
                        f"（缺 {generals.get('missing_sample') or []}）")

    skills = report.get("skill_coverage") or {}
    triggered = int(skills.get("triggered_skills", 0) or 0)
    known = int(skills.get("known_skills", 0) or 0)
    merged_triggered = set()
    for result in report.get("results") or ():
        merged_triggered.update(result.get("triggered_skills") or ())
    for extra in args.extra_skills or ():
        extra_path = Path(extra)
        if not extra_path.is_absolute():
            extra_path = ROOT / extra_path
        if not extra_path.exists():
            continue
        data = json.loads(extra_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            merged_triggered |= set(data)
        elif isinstance(data, dict):
            merged_triggered |= set(data.get("triggered_skills") or ())
    triggered = max(triggered, len(merged_triggered))
    stats_triggered = None
    stats_known = None
    if args.coverage_stats:
        stats_path = Path(args.coverage_stats)
        if not stats_path.is_absolute():
            stats_path = ROOT / stats_path
        if stats_path.exists():
            stats = json.loads(stats_path.read_text(encoding="utf-8"))
            stats_skills = stats.get("skills") or {}
            stats_triggered = int(stats_skills.get("triggered", 0) or 0)
            stats_known = int(stats_skills.get("known", 0) or 0)
    if stats_triggered is not None and stats_known:
        triggered = stats_triggered
        known = stats_known
    if args.min_skill_coverage and triggered < args.min_skill_coverage:
        failures.append(f"技能触发覆盖 {triggered}/{known}"
                        f"（要求 ≥{args.min_skill_coverage}，缺 "
                        f"{(skills.get('missing_sample') or [])[:8]}）")

    print(f"报告: {path.name}")
    print(f"  对局: {counts.get('OK', 0)} 正常 / 共 {report.get('matches')} 局")
    print(f"  武将覆盖: {covered}/{generals.get('known_generals', required)}")
    print(f"  技能触发覆盖: {triggered}/{known} "
          f"({skills.get('coverage_pct', 0)}%)")
    if failures:
        print("FAIL 未达到全池验收标准：")
        for item in failures:
            print("  -", item)
        return 1
    print("PASS 全池验收通过：全武将上场、零崩溃/零跳过/零引擎缺陷、零循环")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
