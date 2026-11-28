"""回放验收：把 对局记录/<run>/frames 的真实帧无窗口地喂给 ScreenWorker。

dry-run：只做识别/矫正/世界会话/计划，不发送任何点击。
输出每帧的 stage / world_session / world_model / constraint / plan 序列与汇总指标，
用于对比修复前后的识别可信度与点击可达率。

用法：
  python -X utf8 脚本/replay_screen.py 实机识屏_20261127_181045 --ui-fallback
  python -X utf8 脚本/replay_screen.py 实机识屏_20261127_171948 --limit 200
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 屏幕桥接.worker import ScreenWorker  # noqa: E402

MATCH_STAGES = ("PLAY", "CARD_PICK", "MULLIGAN", "DISCARD_SELECTION",
                "SKILL_PROMPT", "DEAD_SPECTATING", "UNKNOWN")
# 屏幕座位 -> stable_state 的世界座位键
SEAT_PID = {"TOP": "P1", "LEFT": "P2", "SELF": "P3", "RIGHT": "P4"}


def _run_dir(value: str) -> Path:
    p = Path(value)
    if p.is_dir():
        return p
    candidate = ROOT / "对局记录" / value
    if candidate.is_dir():
        return candidate
    raise SystemExit(f"找不到回放目录：{value}")


def _frames(run: Path, limit: int) -> list[Path]:
    frames = sorted((run / "frames").glob("frame-*.png"))
    if not frames:
        raise SystemExit(f"目录里没有 frames/frame-*.png：{run}")
    return frames[:limit] if limit else frames


def _general_fact(frame: dict, role: str) -> tuple[str, str]:
    """返回 (status, value)；兼容世界键与屏幕座位键两种表示。"""
    state = frame.get("stable_state") or {}
    players = state.get("players") or {}
    pid = SEAT_PID.get(role, role)
    slot = players.get(pid) or players.get(role) or {}
    fact = (slot.get("fields") or {}).get("general") or {}
    return str(fact.get("status") or "UNKNOWN"), str(fact.get("value") or "")


def _situation_text(worker: ScreenWorker) -> str:
    try:
        return Path(worker.log_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run", help="对局记录下的 run 目录名或绝对路径")
    parser.add_argument("--ui-fallback", action="store_true",
                        help="允许世界未就绪时回退 UiPilot 计划（默认关，与实机一致）")
    parser.add_argument("--limit", type=int, default=0, help="只回放前 N 帧")
    parser.add_argument("--out", type=Path, default=None, help="指标 JSON 输出路径")
    parser.add_argument("--work-dir", type=Path, default=None,
                        help="worker 观察输出目录（默认 临时文件/replay/<run>）")
    args = parser.parse_args()

    run = _run_dir(args.run)
    out = args.out or (ROOT / "输出报告" / f"replay_{run.name}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    work = args.work_dir or (ROOT / "临时文件" / "replay" / run.name)
    work.mkdir(parents=True, exist_ok=True)

    frames = _frames(run, args.limit)
    # 连续帧可信度：只有 frame_policy=all 且没有丢帧时，回放里的 DESYNC
    # 才能归因于真实对齐缺陷；否则只能当作"缺帧伪影"。
    session_json = run / "session.json"
    continuity = {"frame_policy": None, "frames_saved": None,
                  "frames_dropped": None, "frame_budget_reached": None,
                  "warning": None}
    if session_json.exists():
        try:
            recorded = json.loads(session_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            recorded = {}
        for key in continuity:
            if key in recorded:
                continuity[key] = recorded[key]
        if continuity["frame_policy"] not in ('all', 'match'):
            continuity["warning"] = ("本会话不是连续帧保存（frame_policy="
                                     f"{continuity['frame_policy']}）：回放中的 DESYNC "
                                     "不能归因于真实缺陷")
        elif continuity["frames_dropped"]:
            continuity["warning"] = (f"本会话有 {continuity['frames_dropped']} 帧未保存："
                                     "回放中的 DESYNC 不能归因于真实缺陷")
        elif continuity["frame_policy"] == 'match':
            continuity["note"] = ("match 策略只在对局段连续保存；"
                                  "大厅/结算之外没有帧，属于预期")
    else:
        continuity["warning"] = "本会话没有 session.json：无法确认是否连续帧，DESYNC 仅供参考"
    worker = ScreenWorker(work, input_driven=True, ui_fallback=args.ui_fallback)
    rows: list[dict] = []
    for frame_path in frames:
        worker.analyze(frame_path, window_id="replay")
        frame = worker.last_frame or {}
        state = frame.get("stable_state") or {}
        session = frame.get("world_session") or {}
        world_model = frame.get("world_model") or {}
        constraints = frame.get("constraint_report") or {}
        plan = frame.get("plan") or {}
        p2 = _general_fact(frame, "LEFT")
        p4 = _general_fact(frame, "RIGHT")
        rows.append({
            "frame": frame_path.name,
            "stage": frame.get("stage"),
            "session": session.get("status"),
            "session_reason": session.get("reason"),
            "world_model": world_model.get("status"),
            "world_reason": world_model.get("reason"),
            "mismatches": [m.get("field") for m in (world_model.get("mismatches") or [])][:4],
            "plan": plan.get("kind"),
            "plan_step": plan.get("step"),
            "plan_source": frame.get("plan_source"),
            "point": plan.get("point"),
            "expect": plan.get("expect"),
            "constraint": constraints.get("status"),
            "blocked": len(constraints.get("blocked_fields") or {}),
            "constraint_blocked": sorted(constraints.get("blocked_fields") or {})[:4],
            "blocking_fields": list(state.get("blocking_fields") or []),
            "P2_general": p2,
            "P4_general": p4,
            "errors": sorted(k for k in frame if k.endswith("_error")),
        })
        blocked = [k for k in frame if k.endswith("_error")]
        if blocked:
            rows[-1]["error_detail"] = {k: str(frame[k])[:200] for k in blocked}

    text = _situation_text(worker)
    log_lines = [line for line in text.splitlines() if line.strip()]
    keywords = ["待确认", "无对应结算", "推断", "阵亡", "判定", "忽略疑似重复",
                "更正补丁", "游戏开始", "断言", "技能", "转化", "强袭", "发动技能",
                "选择中的牌", "目标待确认"]
    match_rows = [r for r in rows if r["stage"] in MATCH_STAGES]
    identity_rows = [r for r in match_rows if r["session"] and r["session"] != "WAITING_IDENTITY"]
    ready_rows = [r for r in match_rows if r["session"] == "READY"]
    desync_rows = [r for r in match_rows if r["session"] == "DESYNC"]
    clicks = [r for r in rows if r["plan"] == "CLICK"]

    def pct(part: int, total: int) -> str:
        return f"{part}/{total} ({part / total * 100:.1f}%)" if total else f"{part}/0"

    world = getattr(worker.world_session, "world", None)
    summary = {
        "run": run.name,
        "frames": len(rows),
        "ui_fallback": args.ui_fallback,
        "continuity": continuity,
        "stage_counts": dict(Counter(str(r["stage"]) for r in rows)),
        "session_counts": dict(Counter(str(r["session"]) for r in match_rows)),
        "world_model_counts": dict(Counter(str(r["world_model"]) for r in match_rows)),
        "constraint_counts": dict(Counter(str(r["constraint"]) for r in rows)),
        "plan_counts": dict(Counter(str(r["plan"]) for r in rows)),
        "plan_source_counts": dict(Counter(str(r["plan_source"]) for r in rows)),
        "match_frames": len(match_rows),
        "identity_left_waiting": {
            "P2": pct(sum(1 for r in match_rows if r["P2_general"][0] == "CONFIRMED"), len(match_rows)),
            "P4": pct(sum(1 for r in match_rows if r["P4_general"][0] == "CONFIRMED"), len(match_rows)),
            "P2_values": dict(Counter(v for s, v in (r["P2_general"] for r in match_rows) if v)),
            "P4_values": dict(Counter(v for s, v in (r["P4_general"] for r in match_rows) if v)),
        },
        "session_ready": len(ready_rows),
        "session_desync": len(desync_rows),
        "desync_reasons": dict(Counter(str(r.get("session_reason")) for r in desync_rows)),
        "desync_mismatch_fields": dict(Counter(
            m for r in desync_rows for m in (r.get("mismatches") or []))),
        "constraint_conflicts": dict(Counter(
            b for r in rows if r.get("constraint") == "CONFLICT"
            for b in (r.get("constraint_blocked") or []))),
        "first_non_waiting_identity": next(
            (r["frame"] for r in match_rows if r["session"] != "WAITING_IDENTITY"), None),
        "first_ready": next((r["frame"] for r in match_rows if r["session"] == "READY"), None),
        "in_match_clicks": len(clicks),
        "first_click": next(({k: r[k] for k in ("frame", "stage", "plan_step", "plan_source",
                                                "point", "expect")} for r in clicks), None),
        "error_frames": sum(1 for r in rows if r["errors"]),
        "error_fields": dict(Counter(k for r in rows for k in r["errors"])),
        "log_lines": len(log_lines),
        "log_keywords": {k: text.count(k) for k in keywords},
        "world_commands": len(world.commands) if world is not None else 0,
        "world_digest": world.digest() if world is not None else None,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    report = {"summary": summary, "rows": rows}
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n指标已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
