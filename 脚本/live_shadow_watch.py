"""等待新的识屏会话目录出现，然后启动实时影子引擎（两份日志同目录输出）。"""
import subprocess, sys, time
from pathlib import Path

ROOT = Path(r"D:\sgs")
RECORDS = ROOT / "对局记录"
existing = {p.name for p in RECORDS.iterdir() if p.is_dir()}
print("[watch] 等待新的识屏会话（请打开三国杀小程序窗口开始对局）...", flush=True)
target = None
for _ in range(3600):
    names = {p.name for p in RECORDS.iterdir() if p.is_dir()}
    fresh = names - existing
    if fresh:
        name = max(fresh)
        target = RECORDS / name
        print(f"[watch] 新会话: {target}", flush=True)
        break
    time.sleep(1)
if target is None:
    sys.exit(1)
# 识别日志一出现就启动影子引擎（--from-start 从头读，保住“游戏开始/武将/轮次”锚点）
log = target / "逐条日志.txt"
for _ in range(600):
    if log.exists():
        break
    time.sleep(0.5)
print("[watch] 启动实时影子引擎（tailing 识别日志）", flush=True)
cmd = [sys.executable, "-X", "utf8", str(ROOT / "ltk引擎" / "shadow_match.py"),
       "--live", str(target), "--from-start", "--max-seconds", "5400",
       "--out-dir", str(target)]
print("[watch] " + " ".join(cmd), flush=True)
proc = subprocess.call(cmd)
print(f"[watch] 影子引擎退出 code={proc}", flush=True)
