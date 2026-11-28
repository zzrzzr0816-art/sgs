"""审计“输出给算法层”的输入完整率：逐帧字段填充率 + 日志目标/事件完整率。"""
import json, sys, re
from pathlib import Path
from collections import Counter

ROOT = Path(r"D:\sgs")

def audit(session_name):
    d = ROOT / "对局记录" / session_name
    obs = d / "observations.jsonl"
    if not obs.exists():
        return {"session": session_name, "error": "no observations"}
    frames = 0
    field_hits = Counter()
    fields = ["general", "hp", "max_hp", "hand_count", "equipment", "judge", "alive"]
    stage = Counter()
    turn_ok = 0
    phase_ok = 0
    own_hand_complete = 0
    roles_ok = 0
    with obs.open(encoding="utf-8") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:
                continue
            st = o.get("stage") or "UNKNOWN"
            stage[st] += 1
            if st in ("MATCH_RESULT", "SELECT_GENERAL", "HUMAN_ROOM", "MULLIGAN"):
                continue
            frames += 1
            board = o.get("board") or {}
            if len(board) >= 4:
                roles_ok += 1
            for role, row in board.items():
                for field in fields:
                    if (row or {}).get(field) is not None:
                        field_hits[f"{role}.{field}"] += 1
            ctx = o.get("turn_context") or {}
            if ctx.get("turn_seat_role"):
                turn_ok += 1
            if ctx.get("current_phase"):
                phase_ok += 1
            if o.get("hand_complete") or o.get("hand_read_complete"):
                own_hand_complete += 1
    # 日志层
    log = d / "逐条日志.txt"
    lines = []
    if log.exists():
        lines = [ln for ln in log.read_text(encoding="utf-8-sig", errors="replace").splitlines() if ln.strip()]
    merged = d / "逐条日志_合并版.txt"
    mlines = []
    if merged.exists():
        mlines = [ln for ln in merged.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    uses = [ln for ln in lines if "使用【" in ln]
    target_pending = [ln for ln in lines if "目标待确认" in ln]
    no_settle = [ln for ln in lines if "无对应结算" in ln]
    pending = [ln for ln in lines if "待确认" in ln]
    return {
        "session": session_name,
        "frames": frames,
        "stage": dict(stage.most_common(6)),
        "unknown_ratio": round(stage.get("UNKNOWN", 0) / max(1, frames), 3),
        "four_seats_ratio": round(roles_ok / max(1, frames), 3),
        "turn_known_ratio": round(turn_ok / max(1, frames), 3),
        "phase_known_ratio": round(phase_ok / max(1, frames), 3),
        "own_hand_complete_ratio": round(own_hand_complete / max(1, frames), 3),
        "per_field_fill": {k: round(v / max(1, frames), 3) for k, v in sorted(field_hits.items())},
        "log_lines": len(lines),
        "uses": len(uses),
        "target_pending": len(target_pending),
        "target_known_ratio": round((len(uses) - len(target_pending)) / max(1, len(uses)), 3),
        "no_settle": len(no_settle),
        "any_pending": len(pending),
        "merged_uses": len([ln for ln in mlines if "使用【" in ln]),
        "merged_target_pending": len([ln for ln in mlines if "目标待确认" in ln]),
    }

sessions = sys.argv[1:] or ["实机识屏_20261128_145022", "实机识屏_20261128_142223", "实机识屏_20261128_005549"]
out = [audit(s) for s in sessions]
print(json.dumps(out, ensure_ascii=False, indent=1))
Path(ROOT/"输出报告"/"算法输入完整率.md").write_text(
    "# 算法层输入完整率审计\n\n```json\n" + json.dumps(out, ensure_ascii=False, indent=1) + "\n```\n",
    encoding="utf-8")
