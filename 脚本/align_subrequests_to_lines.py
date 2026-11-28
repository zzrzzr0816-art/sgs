"""把 rec-analyst 的 subrequest JSONL 对齐到 shadow live 的日志行序号。

shadow live 的识别事件 seq = 行号*1000；subrequest 文件用观察帧号。
这里用“日志时间(本地) ↔ 观察帧时间(UTC)”对齐，再按座位取窗口内最新可用输入。
"""
import json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(r"D:\sgs")
SESSION = sys.argv[1] if len(sys.argv) > 1 else "实机识屏_20261128_005549"
SUB = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "输出报告" / f"子请求_{SESSION}.jsonl"
OUT = Path(sys.argv[3]) if len(sys.argv) > 3 else ROOT / "输出报告" / f"子请求_对齐_{SESSION}.jsonl"

session_dir = ROOT / "对局记录" / SESSION
obs_frames = []
with (session_dir / "observations.jsonl").open(encoding="utf-8") as f:
    for line in f:
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        ts = o.get("observed_at")
        if not ts:
            continue
        try:
            t = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        obs_frames.append((int(o.get("number") or 0), t))
obs_frames.sort()

subs = []
with SUB.open(encoding="utf-8") as f:
    for line in f:
        if not line.strip():
            continue
        d = json.loads(line)
        inp = d.get("input") or {}
        if inp.get("tentative"):
            continue
        subs.append(d)
subs.sort(key=lambda d: int(d.get("frame") or 0))

def nearest_frame(utc_ts):
    best = None
    for num, t in obs_frames:
        d = abs(t - utc_ts)
        if best is None or d < best[0]:
            best = (d, num)
        if t > utc_ts + 2:
            break
    return best[1] if best and best[0] <= 1.5 else None

out = []
log_lines = (session_dir / "逐条日志.txt").read_text(encoding="utf-8-sig", errors="replace").splitlines()
for idx, line in enumerate(log_lines, start=1):
    line = line.strip()
    if not line:
        continue
    try:
        clock = line.split()[0]
        hh, mm, ss = [int(x) for x in clock.split(":")]
    except (ValueError, IndexError):
        continue
    # 日志用本地时间；日期取观察帧首帧(UTC)+8h 后的日期，避免跨日错位
    first_utc = datetime.fromtimestamp(obs_frames[0][1], tz=timezone.utc)
    log_date = (first_utc + timedelta(hours=8)).date()
    local = datetime(log_date.year, log_date.month, log_date.day, hh, mm, ss,
                     tzinfo=timezone(timedelta(hours=8)))
    utc_ts = local.timestamp()
    frame = nearest_frame(utc_ts)
    if frame is None:
        continue
    seat_m = None
    import re
    m = re.search(r"(\d)号位", line)
    if m:
        seat_m = int(m.group(1))
    window = [s for s in subs if frame - 10 <= int(s.get("frame") or 0) <= frame + 3]
    if seat_m is not None:
        window = [s for s in window if int(s.get("seat") or 0) == seat_m]
    if not window:
        continue
    window.sort(key=lambda s: (int(s.get("frame") or 0), s.get("confidence") or 0))
    pick = window[-1]
    out.append({"frame": idx * 1000, "seat": pick.get("seat"),
                "kind": pick.get("kind"), "input": pick.get("input"),
                "source_frame": pick.get("frame"), "confidence": pick.get("confidence")})

OUT.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in out) + "\n", encoding="utf-8")
print(f"对齐完成：{OUT} 条数={len(out)}")
for x in out[:8]:
    print(json.dumps(x, ensure_ascii=False)[:220])
