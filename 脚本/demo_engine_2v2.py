"""引擎输出样例 v3：跑一局 2v2 并导出 shadow 事件（game_log/skill）。"""
import json, sys, time
from collections import Counter
from pathlib import Path
ROOT = Path(r"D:\sgs"); sys.path.insert(0, str(ROOT))
from ltk引擎.client import LtkOracleClient

def choose(la):
    acts = la.get("actions") or []
    cheap = [a for a in acts if a.get("type") == "PLAY_CARD" and (a.get("target_min") or 0) == 0]
    if cheap:
        return {"kind": "play_card", "card_id": cheap[0]["card_id"], "targets": []}
    targeted = [a for a in acts if a.get("type") == "PLAY_CARD" and a.get("legal_targets")]
    if targeted:
        a = targeted[0]
        n = max(1, a.get("target_min") or 1)
        return {"kind": "play_card", "card_id": a["card_id"], "targets": a["legal_targets"][:n]}
    if acts:
        a = acts[0]
        return {"kind": "play_card", "card_id": a.get("card_id"),
                "targets": (a.get("legal_targets") or [])[:1]}
    return {"kind": "cancel"}

out = {"finished": False}
with LtkOracleClient() as c:
    m = c.new_match(seed=7)
    steps = 0
    for _ in range(500):
        seat = None; la = None; seen = False
        for probe in (1, 2, 3, 4):
            r = c.legal_actions(seat=probe)
            if not r.get("pending"):
                continue
            seen = True
            if r.get("actions"):
                seat, la = probe, r
                break
            if seat is None:
                seat, la = probe, r
        if not seen or seat is None:
            break
        try:
            res = c.apply(seat=seat, action=choose(la))
        except Exception as e:
            try:
                res = c.apply(seat=seat, action={"kind": "cancel"})
            except Exception as e2:
                out["abort_error"] = f"{e} / cancel:{e2}"
                break
        steps += 1
        if res.get("step", {}).get("finished"):
            out["finished"] = True
            break
    out["steps"] = steps
    try:
        ev = c.call("export_events", since=0).get("result") or {}
    except Exception as e:
        ev = {"ok": False, "error": str(e)}
    events = ev.get("events") or []
    out["event_count"] = len(events)
    out["event_kinds"] = {k: v for k, v in Counter(e.get("kind") for e in events).items()}
    out["skill_events"] = [e for e in events if e.get("kind") == "skill"][:12]
    out["game_logs"] = [e for e in events if e.get("kind") == "game_log"][:25]
    out["corrections"] = ev.get("corrections")
    out["pending"] = ev.get("pending")
    out["digest"] = c.digest()

Path(r"D:\sgs\输出报告\引擎输出样例_2v2.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: out.get(k) for k in ("steps", "finished", "event_count", "event_kinds", "digest", "abort_error")},
                 ensure_ascii=False, indent=1))
print("\n==== skill 事件样例 ====")
for row in out["skill_events"]:
    print(json.dumps(row, ensure_ascii=False)[:420])
print("\n==== game_log 事件样例（前 20）====")
for row in out["game_logs"][:20]:
    print(json.dumps(row, ensure_ascii=False)[:420])
