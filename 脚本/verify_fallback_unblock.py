import sys, os, tempfile, collections
from pathlib import Path
sys.path.insert(0, r"D:\sgs")
from sgs_core.app.worker import ScreenWorker
session = Path(os.environ["SESSION_DIR"])
worker = ScreenWorker(Path(tempfile.mkdtemp(prefix="cap_")), input_driven=True, ui_fallback=True)
plans = collections.Counter(); play = collections.Counter(); disc = collections.Counter()
for p in sorted((session/"frames").glob("frame-*.png")):
    worker.analyze(p, window_id=None)
    f = worker.last_frame or {}
    plan = f.get("plan") or {}
    plans[plan.get("kind")] += 1
    if f.get("stage") == "PLAY":
        play[plan.get("kind")] += 1
    if f.get("stage") == "DISCARD_SELECTION":
        disc[plan.get("kind")] += 1
print("frames plans:", dict(plans))
print("PLAY plans:", dict(play), "| DISCARD plans:", dict(disc))
