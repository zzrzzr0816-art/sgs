"""201254 失败局离线重放审计：
1) ui_policy 在真实录制帧上重新决策（响应窗口是否还乱取消/弃牌是否按张数）；
2) AI 建议可采纳率（时间新鲜度/stage/牌在识别手牌）。
"""
import json, collections
from pathlib import Path
import sys
sys.path.insert(0, r"D:\sgs")
from 屏幕桥接.ui_policy import UiPilot

SESSION = Path(r"D:\sgs\对局记录\实机识屏_20261128_201254")
OBS = SESSION / "observations.jsonl"

frames = {}
with OBS.open(encoding="utf-8") as f:
    for line in f:
        if not line.strip():
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        frames[o.get("number")] = o
print("frames loaded:", len(frames))

pilot = UiPilot(input_driven=False)
response_frames = [o for o in frames.values()
                   if o.get("stage") in ("PROMPT_PANEL", "SKILL_PROMPT", "SELECT_CARD")
                   and isinstance(o.get("prompt_request"), dict)
                   and o["prompt_request"].get("kind") == "RESPONSE_CARD"]
discard_frames = [o for o in frames.values()
                  if o.get("stage") == "DISCARD_SELECTION"]
print("响应窗口帧:", len(response_frames), "弃牌帧:", len(discard_frames))

res_plans = collections.Counter(); res_examples = []
for o in response_frames:
    plan = pilot.plan(o) or {}
    res_plans[plan.get("kind")] += 1
    if len(res_examples) < 6:
        need = (o.get("prompt_request") or {}).get("need")
        hand = [c.get("name") for c in o.get("hand") or []]
        res_examples.append({"frame": o.get("number"), "need": need,
                             "hand": hand, "plan": plan.get("kind"),
                             "step": plan.get("step"),
                             "reason": plan.get("reason_zh")})
print("响应窗口 plan 分布:", dict(res_plans))
for row in res_examples:
    print(json.dumps(row, ensure_ascii=False))

disc_plans = collections.Counter(); disc_examples = []
for o in discard_frames:
    plan = pilot.plan(o) or {}
    disc_plans[plan.get("kind")] += 1
    if len(disc_examples) < 6:
        disc_examples.append({"frame": o.get("number"), "hp": (o.get("board") or {}).get("SELF", {}).get("hp"),
                              "hand": len(o.get("hand") or []),
                              "discard_count": o.get("discard_count"),
                              "plan": plan.get("kind"), "step": plan.get("step"),
                              "reason": plan.get("reason_zh")})
print("弃牌 plan 分布:", dict(disc_plans))
for row in disc_examples:
    print(json.dumps(row, ensure_ascii=False))
