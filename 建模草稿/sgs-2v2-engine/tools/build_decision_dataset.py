# -*- coding: utf-8 -*-
"""构建决策数据集（训练数据阶段 §7 / §28-P2）。

    原生日志 → Log Normalizer → Event Parser → Event Stream
             → State Builder → Decision Window Detector
             → Belief Builder → Skill IR Loader → Legal Action Generator
             → Decision Sample Builder → Dataset Validator → JSONL + Report

用法：
    python tools/build_decision_dataset.py                    # 扫描 data/raw_运行日志/*.txt
    python tools/build_decision_dataset.py --log <file.txt>   # 指定单局
    python tools/build_decision_dataset.py --no-write         # 只跑不落盘（自检）

严格约束：
    - 只读「游戏原生日志」，不读取 FQA/人工问答/排列好的状态（§2）。
    - 信息隔离：observable/belief 与 ground_truth 物理分离；隐藏信息绝不进入模型输入（§4/§13）。
    - 失败样本显式标记原因并分桶，绝不静默跳过（§4/§33）；正确性优先于样本数量。
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgs2v2.dataset import build_dataset  # noqa: E402
from sgs2v2.dataset.pipeline import DEFAULT_OUT, DEFAULT_REPORTS  # noqa: E402

RAW_DIR = ROOT / "data" / "raw_logs"


def _collect_logs(args) -> list[Path]:
    if args.log:
        p = Path(args.log)
        return [p] if p.is_absolute() else [ROOT / p]
    d = Path(args.dir) if args.dir else RAW_DIR
    if not d.is_absolute():
        d = ROOT / d
    return sorted(d.glob("*.txt"))


def _print_summary(res, raw_logs: list[Path]) -> None:
    st = res.stats
    print("=" * 68)
    print("决策数据集构建结果（训练数据阶段 §30）")
    print("=" * 68)
    print(f"读取日志：{st['matches_read']} 局（{len(raw_logs)} 个文件）")
    print(f"生成 Decision Samples：{st['samples_total']} 条")
    print(f"  分桶：{st.get('bucket_sizes')}")
    print(f"  窗口类型：{st['per_window_type']}")
    print(f"  未解析日志行累计：{st['unparsed_lines_total']}")
    print(f"Legal Actions：avg={st['legal_actions_count']['avg']} "
          f"p50={st['legal_actions_count']['p50']} "
          f"p95={st['legal_actions_count']['p95']} "
          f"max={st['legal_actions_count']['max']}")
    lm = st["legal_action_match"]
    print(f"Actual Action 合法匹配：STRICT={lm['strict']} LENIENT={lm['lenient']} "
          f"NONE={lm['none']}｜matched_rate={lm['matched_rate']:.2%}")
    sk = st["skill_ir"]
    print(f"Skill IR 命中：{sk['executable_hit']}/{sk['skill_windows']} "
          f"(hit_rate={sk['hit_rate']:.2%})")
    print(f"标记直方图：{st['flag_histogram']}")
    print(f"分片：{st['split_sizes']}")
    v = res.validation
    print(f"校验：通过 {v.get('passed')}/{v.get('total')}｜"
          f"隐藏信息泄漏检测={v.get('hidden_info_leak_detected')}（应为 0）")
    if res.written:
        print("-" * 68)
        for k, p in res.written.items():
            try:
                rel = Path(p).relative_to(ROOT)
            except ValueError:
                rel = p
            print(f"  {k:14s} → {rel}")


def main() -> int:
    ap = argparse.ArgumentParser(description="从真实原生日志构建决策数据集")
    ap.add_argument("--log", help="单个原生日志文件路径")
    ap.add_argument("--dir", help="原生日志目录（默认 data/raw_logs）")
    ap.add_argument("--out", help="输出目录（默认 data/decision_dataset）")
    ap.add_argument("--reports", help="报告目录（默认 data/dataset_reports）")
    ap.add_argument("--split-seed", type=int, default=20261007, help="分片随机种子（按 match_id 固定）")
    ap.add_argument("--recent-events", type=int, default=10, help="recent_events 条数上限")
    ap.add_argument("--no-write", action="store_true", help="只运行不落盘")
    args = ap.parse_args()

    raw_logs = _collect_logs(args)
    if not raw_logs:
        print(f"未找到原生日志（目录：{args.dir or RAW_DIR}）", file=sys.stderr)
        return 2

    res = build_dataset(
        raw_logs,
        out_dir=Path(args.out) if args.out else DEFAULT_OUT,
        reports_dir=Path(args.reports) if args.reports else DEFAULT_REPORTS,
        split_seed=args.split_seed,
        recent_events=args.recent_events,
        write=not args.no_write,
    )
    _print_summary(res, raw_logs)
    return 0


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    raise SystemExit(main())
