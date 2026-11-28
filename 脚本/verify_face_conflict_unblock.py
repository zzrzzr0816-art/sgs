import sys, json, hashlib, tempfile, collections
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, r"D:\sgs")
from sgs_core.app.worker import ScreenWorker
session = Path(r"D:\sgs\对局记录\实机识屏_20261129_003318")
worker = ScreenWorker(Path(tempfile.mkdtemp(prefix="cap_")), input_driven=True, ui_fallback=True)
plans = collections.Counter(); reasons = collections.Counter(); play_plans = collections.Counter()
n = 0
for p in sorted((session/"frames").glob("frame-*.png")):
    worker.analyze(p, window_id=None)
    f = worker.last_frame or {}
    n += 1
    plan = f.get("plan") or {}
    plans[plan.get("kind")] += 1
    if f.get("stage") == "PLAY":
        play_plans[plan.get("kind")] += 1
        if plan.get("kind") != "CLICK":
            reasons[str(plan.get("reason_zh"))[:40]] += 1
print("frames:", n, "| plans:", dict(plans))
print("PLAY plans:", dict(play_plans))
print("PLAY WAIT reasons:", dict(reasons.most_common(6)))
