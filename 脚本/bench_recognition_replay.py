"""A/B 回放（按图像哈希对齐）：保存帧重新跑新识别，与录制时的旧结果对比。"""
import json, sys, tempfile, time, hashlib
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, r"D:\sgs")
from sgs_core.app.worker import ScreenWorker

import os
SESSIONS = [Path(item) for item in os.environ.get("BENCH_SESSIONS", "").split(";") if item]
PROMPT_STAGES = {"PROMPT_PANEL", "SKILL_PROMPT", "SELECT_TARGET", "SELECT_CARD"}

for session in SESSIONS:
    frames = sorted((session/"frames").glob("frame-*.png"), key=lambda p: int(p.stem.split("-")[1]))
    if not frames: continue
    obs = {}
    with (session/"observations.jsonl").open(encoding="utf-8") as f:
        for line in f:
            if not line.strip(): continue
            try: o = json.loads(line)
            except Exception: continue
            sha = o.get("source_sha256")
            if sha: obs[sha] = o
    worker = ScreenWorker(Path(tempfile.mkdtemp(prefix="bench_")), input_driven=True, ui_fallback=True)
    compared = 0; old_c = new_c = 0; old_b = new_b = 0
    alive_frames = old_ac = new_ac = 0
    plan_clicks = plan_ok = 0
    pf = opb = npb = 0; plf = oplay = nplay = 0
    started = time.perf_counter()
    for path in frames:
        image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if image is None: continue
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        sha = hashlib.sha256(gray.tobytes()).hexdigest()
        o = obs.get(sha)
        if not o: continue
        worker.analyze(path, window_id=None)
        f = worker.last_frame or {}
        compared += 1
        if o.get("hand_complete"): old_c += 1
        if f.get("hand_complete"): new_c += 1
        dead = (o.get("board") or {}).get("SELF", {}).get("alive") is False or o.get("stage") == "DEAD_SPECTATING"
        if not dead and o.get("stage") not in ("MATCH_RESULT", "HUMAN_ROOM", "SELECT_GENERAL"):
            alive_frames += 1
            if o.get("hand_complete"): old_ac += 1
            if f.get("hand_complete"): new_ac += 1
            plan = f.get("plan") or {}
            action = plan.get("structured_action")
            if plan.get("kind") == "CLICK" and isinstance(action, dict):
                plan_clicks += 1
                try:
                    from sgs_core.decision.action_clicker import plan_action_click
                    plan_action_click(f, action)
                    plan_ok += 1
                except Exception:
                    pass
        if o.get("own_hand_count_badge") is not None: old_b += 1
        if f.get("own_hand_count_badge") is not None: new_b += 1
        if o.get("stage") in PROMPT_STAGES:
            pf += 1
            lo = {c.get("label_zh") for c in o.get("controls") or ()}
            ln = {c.get("label_zh") for c in f.get("controls") or ()}
            if "确定" in lo and "取消" in lo: opb += 1
            if "确定" in ln and "取消" in ln: npb += 1
        if o.get("stage") == "PLAY":
            plf += 1
            lo = {c.get("label_zh") for c in o.get("controls") or ()}
            ln = {c.get("label_zh") for c in f.get("controls") or ()}
            if lo & {"出牌","结束","结束出牌","确定"}: oplay += 1
            if ln & {"出牌","结束","结束出牌","确定"}: nplay += 1
    print(f"== {session.name}  compared={compared} ({time.perf_counter()-started:.0f}s)")
    print(f"   手牌完整: {old_c} -> {new_c}  ({old_c/max(compared,1):.1%} -> {new_c/max(compared,1):.1%})")
    print(f"   徽标可读: {old_b} -> {new_b}  ({old_b/max(compared,1):.1%} -> {new_b/max(compared,1):.1%})")
    print(f"   提示按钮: {opb}/{pf} -> {npb}/{pf}")
    print(f"   PLAY按钮: {oplay}/{plf} -> {nplay}/{plf}")
    print(f"   存活帧手牌完整: {old_ac} -> {new_ac} / {alive_frames}  ({old_ac/max(alive_frames,1):.1%} -> {new_ac/max(alive_frames,1):.1%})")
    print(f"   可执行动作规划: {plan_ok}/{plan_clicks} success")
