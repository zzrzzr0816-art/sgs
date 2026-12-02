"""跨批次累计覆盖统计：把多次模糊测试报告的触发记录合并，统计累计武将/技能覆盖。

用法：
  python -X utf8 脚本\\技能覆盖统计.py                      # 最近 20 份报告
  python -X utf8 脚本\\技能覆盖统计.py --reports a.json b.json
  python -X utf8 脚本\\技能覆盖统计.py --limit 5 --min-skill-coverage 701
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def known_generals():
    data = json.loads((ROOT / "规则资产" / "小程序武将池.json").read_text(encoding="utf-8"))
    return [g["id"] for g in data["generals"]]


def known_skills(generals):
    skills = set()
    skill_general = {}
    for gid in generals:
        path = ROOT / "武将建模" / (gid + ".source.json")
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for skill in data.get("skills") or ():
            sid = skill.get("skill_id")
            if sid:
                skills.add(sid)
                skill_general[sid] = gid
    return skills, skill_general


def main(argv=None):
    parser = argparse.ArgumentParser(description="跨批次累计覆盖统计")
    parser.add_argument("--reports", nargs="*", default=None)
    parser.add_argument("--limit", type=int, default=20,
                        help="未指定报告时，取最近 N 份")
    parser.add_argument("--min-skill-coverage", type=int, default=0)
    parser.add_argument("--out", default=None)
    parser.add_argument("--extra-skills", nargs="*", default=None,
                        help="额外的技能触发 JSON（数组，或含 triggered_skills 的报告），可多个")
    args = parser.parse_args(argv)

    if args.reports:
        paths = [Path(p) if Path(p).is_absolute() else ROOT / p
                 for p in args.reports]
    else:
        paths = sorted((ROOT / "输出报告").glob("引擎模糊测试_*.json"),
                       key=lambda p: p.stat().st_mtime,
                       reverse=True)[:args.limit]
    paths = [p for p in paths if p.exists()]
    if not paths:
        print("没有可统计的报告")
        return 2

    generals = known_generals()
    skills, skill_general = known_skills(generals)
    covered_generals = set()
    triggered_skills = set()
    matches = 0
    for path in paths:
        report = json.loads(path.read_text(encoding="utf-8"))
        matches += int(report.get("matches") or 0)
        for result in report.get("results") or ():
            covered_generals.update(result.get("generals") or ())
            triggered_skills.update(result.get("triggered_skills") or ())

    extra_triggered = set()
    for extra in args.extra_skills or ():
        extra_path = Path(extra)
        if not extra_path.is_absolute():
            extra_path = ROOT / extra_path
        extra_data = json.loads(extra_path.read_text(encoding="utf-8"))
        if isinstance(extra_data, list):
            extra_triggered |= set(extra_data)
        elif isinstance(extra_data, dict):
            extra_triggered |= set(extra_data.get("triggered_skills") or ())
    triggered_skills |= extra_triggered
    covered_generals &= set(generals)
    triggered_skills &= skills
    missing_skills = sorted(skills - triggered_skills)
    missing_generals = sorted(set(generals) - covered_generals)
    summary = {
        "reports": [p.name for p in paths],
        "matches": matches,
        "generals": {"known": len(generals), "covered": len(covered_generals),
                     "missing_count": len(missing_generals)},
        "triggered_skills": sorted(triggered_skills),
        "skills": {"known": len(skills), "triggered": len(triggered_skills),
                   "coverage_pct": round(100.0 * len(triggered_skills) / len(skills), 1)
                   if skills else 0.0,
                   "missing_count": len(missing_skills),
                   "missing_sample": missing_skills[:40],
                   "missing_generals": sorted({skill_general[s]
                                               for s in missing_skills})[:40]},
    }
    out = Path(args.out) if args.out else (ROOT / "输出报告" / "技能覆盖统计.json")
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"报告数: {len(paths)}  对局数: {matches}")
    print(f"武将覆盖: {summary['generals']['covered']}/{len(generals)}"
          f"（缺 {missing_generals[:8]}）")
    print(f"技能触发覆盖: {summary['skills']['triggered']}/{len(skills)} "
          f"({summary['skills']['coverage_pct']}%)")
    print(f"未触发技能: {len(missing_skills)} 个，"
          f"涉及武将 {len(summary['skills']['missing_generals'])} 个")
    print(f"输出: {out}")
    if args.min_skill_coverage and len(triggered_skills) < args.min_skill_coverage:
        print(f"FAIL 未达到技能覆盖门槛 {args.min_skill_coverage}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
