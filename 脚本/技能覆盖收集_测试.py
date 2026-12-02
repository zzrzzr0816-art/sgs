"""从回归测试运行中收集技能触发覆盖。

回归测试里已经为大量技能构造了受控场景（受伤/濒死/判定/装备/响应等），
这些场景同样会让引擎执行对应技能程序。本脚本在进程内跑指定测试文件，
然后导出 standard_runtime.TRIGGERED_GLOBAL（本进程内被触发过的技能）。

用法：
  python -X utf8 脚本\\技能覆盖收集_测试.py --out 输出报告/测试技能覆盖.json
  python -X utf8 脚本\\技能覆盖收集_测试.py --patterns 'test_*models*.py' 'test_*runtime*.py'
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_PATTERNS = [
    "test_*models*.py", "test_*runtime*.py", "test_*skill*.py",
    "test_*ji*.py", "test_*myriad*.py", "test_limited*.py",
    "test_boundary*.py", "test_standard*.py", "test_rules_engine.py",
    "test_card_models.py", "test_agent_api.py", "test_*mechanism*.py",
]


def main(argv=None):
    parser = argparse.ArgumentParser(description="从测试运行收集技能覆盖")
    parser.add_argument("--patterns", nargs="*", default=DEFAULT_PATTERNS)
    parser.add_argument("--out", default="输出报告/测试技能覆盖.json")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    import pytest
    import 世界模型.standard_runtime as sr

    test_dir = ROOT / "测试"
    files = []
    for pattern in args.patterns:
        files.extend(sorted(test_dir.glob(pattern)))
    files = sorted(set(files))
    if not files:
        print("没有匹配的测试文件")
        return 2
    print(f"收集测试文件 {len(files)} 个")
    pytest_args = [str(p) for p in files] + ["-q", "--no-header",
                                            "-p", "no:cacheprovider"]
    if args.quiet:
        pytest_args.append("--disable-warnings")
    code = pytest.main(pytest_args)
    triggered = sorted(sr.TRIGGERED_GLOBAL)
    report = {
        "schema": "test-skill-coverage/1.0",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "pytest_exit": int(code),
        "test_files": [p.name for p in files],
        "triggered_skills": triggered,
    }
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"测试运行退出码 {code}；收集到触发技能 {len(triggered)} 个")
    print(f"输出: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
