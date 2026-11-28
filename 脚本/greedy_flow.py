import sys, glob, json, collections
from pathlib import Path
sys.path.insert(0, r"D:\sgs")
from 屏幕桥接.worker import ScreenWorker

work = Path(r"D:\sgs\临时文件\greedy_flow"); work.mkdir(parents=True, exist_ok=True)
worker = ScreenWorker(work, input_driven=True, ui_fallback=True)
frames = sorted(glob.glob(r"D:\sgs\临时文件\subset_175922\frames\*.png"))
plans = collections.Counter(); steps = collections.Counter(); cards = collections.Counter(); sources = collections.Counter()
clicks = []; cand_rows = []
for p in frames:
    worker.analyze(p, window_id="probe")
    f = worker.last_frame or {}
    plan = f.get("plan") or {}
    kind = plan.get("kind")
    plans[kind] += 1
    if kind == "CLICK":
        steps[str(plan.get("step"))] += 1
        sources[str(plan.get("source"))] += 1
        card = (plan.get("card") or {}).get("name") if isinstance(plan.get("card"), dict) else plan.get("card")
        if card: cards[str(card)] += 1
        if len(clicks) < 12:
            clicks.append({"frame": f.get("number"), "stage": f.get("stage"),
                           "step": plan.get("step"), "card": card,
                           "target": plan.get("target"), "point": plan.get("point"),
                           "expect": plan.get("expect"), "reason": plan.get("reason_zh")})
    for c in (f.get("plan_candidates") or [])[:3]:
        cand_rows.append(c)
print("frames:", len(frames))
print("plan kinds:", dict(plans))
print("CLICK steps:", dict(steps))
print("CLICK sources:", dict(sources))
print("CLICK 选牌分布:", dict(cards.most_common(10)))
print("\n=== 贪心决策样例（前12条）===")
for c in clicks: print(json.dumps(c, ensure_ascii=False))
print("\n=== 候选评分样例（前8）===")
for c in cand_rows[:8]: print(json.dumps(c, ensure_ascii=False)[:220])
