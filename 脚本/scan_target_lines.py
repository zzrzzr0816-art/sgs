"""扫描会话帧，统计/可视化“目标指向线/头像环”检测。"""
import json, sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(r"D:\sgs")
sys.path.insert(0, str(ROOT))
from 屏幕桥接.target_line import read_target_signals

session = sys.argv[1] if len(sys.argv) > 1 else "实机识屏_20261128_005549"
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 0
frames_dir = ROOT / "对局记录" / session / "frames"
outdir = ROOT / "输出报告" / f"指向线检测_{session}"
outdir.mkdir(parents=True, exist_ok=True)

frames = sorted(frames_dir.glob("*.png"))
if limit:
    frames = frames[:limit]
summary = {"session": session, "frames": len(frames), "frames_with_lines": 0,
           "frames_with_rings": 0, "total_lines": 0, "total_rings": 0, "samples": []}
for p in frames:
    im = Image.open(p).convert("RGB")
    bgr = np.array(im)[:, :, ::-1].copy()
    sig = read_target_signals(bgr)
    lines = sig.get("lines") or []
    rings = sig.get("rings") or []
    if not lines and not rings:
        continue
    vis = bgr.copy()
    for line in lines:
        a = tuple(int(v) for v in line["from"])
        b = tuple(int(v) for v in line["to"])
        cv2.line(vis, a, b, (0, 255, 0), 2)
        cv2.circle(vis, a, 5, (0, 255, 0), -1)
        cv2.circle(vis, b, 5, (0, 0, 255), -1)
    for ring in rings:
        c = tuple(int(v) for v in ring["center"])
        cv2.circle(vis, c, 26, (255, 0, 0), 2)
    out = outdir / p.name
    ok, buf = cv2.imencode(".png", vis)
    if ok:
        out.write_bytes(buf.tobytes())
    if lines:
        summary["frames_with_lines"] += 1
    if rings:
        summary["frames_with_rings"] += 1
    summary["total_lines"] += len(lines)
    summary["total_rings"] += len(rings)
    summary["samples"].append({"frame": p.name, "lines": lines, "rings": rings})

(outdir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
print(json.dumps({k: summary[k] for k in summary if k != "samples"}, ensure_ascii=False, indent=1))
print("样例（前 6）:")
for s in summary["samples"][:6]:
    print(" ", s["frame"], "lines=", len(s["lines"]), "rings=", len(s["rings"]),
          s["lines"][:2])
