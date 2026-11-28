"""离线点击闭环回归：用真实录制帧跑 ui_policy → 固定点击规划（DryRun，不点鼠标）。

统计每局：
- 本回合可执行动作（CLICK + structured_action）→ plan_action_click 成功率/拒绝原因
- 只有单点计划的 CLICK（legacy）
- WAIT 原因分布
用法: python -X utf8 脚本/offline_click_replay.py 对局记录/实机识屏_xxx [更多...]
"""
import sys, json, collections
from pathlib import Path
sys.path.insert(0, r"D:\sgs")
from 屏幕桥接.ui_policy import UiPilot
from 屏幕桥接.action_clicker import ActionClickRefused, plan_action_click


def replay(session: Path):
    pilot = UiPilot(input_driven=False)
    plans = collections.Counter(); struct_ok = struct_fail = legacy = 0
    refuse = collections.Counter(); waits = collections.Counter(); examples = []
    frames = 0
    with (session / "observations.jsonl").open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                frame = json.loads(line)
            except Exception:
                continue
            frames += 1
            plan = pilot.plan(frame) or {}
            kind = plan.get("kind")
            plans[kind] += 1
            if kind == "WAIT":
                waits[str(plan.get("reason_zh") or "")[:44]] += 1
                continue
            if kind != "CLICK":
                continue
            action = plan.get("structured_action")
            if not isinstance(action, dict):
                legacy += 1
                continue
            try:
                steps = plan_action_click(frame, action)
                struct_ok += 1
                if len(examples) < 3:
                    examples.append({"frame": frame.get("number"),
                                     "stage": frame.get("stage"),
                                     "action": action,
                                     "steps": [s.to_dict() for s in steps]})
            except ActionClickRefused as error:
                struct_fail += 1
                refuse[error.code] += 1
                if len(examples) < 6:
                    examples.append({"frame": frame.get("number"),
                                     "stage": frame.get("stage"),
                                     "action": action, "refused": error.code,
                                     "reason": error.reason_zh})
    print(f"== {session.name} frames={frames} plan={dict(plans)}")
    print(f"   structured_ok={struct_ok} structured_refused={struct_fail} legacy_single_point={legacy}")
    if refuse:
        print("   拒绝原因:", dict(refuse.most_common(8)))
    if waits:
        print("   WAIT top:", dict(waits.most_common(6)))
    for row in examples:
        print("   sample:", json.dumps(row, ensure_ascii=False)[:300])


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        replay(Path(arg))
