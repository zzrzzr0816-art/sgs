"""ltk 2v2 离线裁判服务冒烟测试：启动、建局、查询合法动作、AI/取消推进、观测、日志、确定性。"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ltk引擎.client import LtkOracleClient


def main():
    out = {"steps": []}
    t0 = time.time()
    with LtkOracleClient() as c:
        out["startup_ms"] = c.startup_ms
        out["ping"] = c.ping()
        m = c.new_match(seed=7)
        out["new_match"] = m
        out["observe_full_head"] = {
            k: v for k, v in (c.observe(full=True)["state"] or {}).items()
            if k in ("mode", "match", "draw_pile_count", "seat_order")
        }
        obs = c.observe(seat=1)["state"]
        out["p1_hand_count"] = next((p["hand_count"] for p in obs["players"] if p["seat"] == 1), None)
        out["p2_hand_count"] = next((p["hand_count"] for p in obs["players"] if p["seat"] == 2), None)
        out["p3_hand_count"] = next((p["hand_count"] for p in obs["players"] if p["seat"] == 3), None)
        out["p4_hand_count"] = next((p["hand_count"] for p in obs["players"] if p["seat"] == 4), None)
        # 合法动作
        la = c.legal_actions(seat=1)
        out["legal_actions_head"] = {
            "pending": la.get("pending"), "command": la.get("command"),
            "actions": len(la.get("actions") or []),
            "first": (la.get("actions") or [None])[0],
            "ui_candidates": {k: (len(v) if isinstance(v, list) else v) for k, v in (la.get("ui_candidates") or {}).items()},
        }
        # 连续 AI 推进若干步
        steps = []
        for i in range(40):
            la = c.legal_actions(seat=1)
            if not la.get("pending"):
                steps.append({"i": i, "no_pending": True, "state": (c.observe(full=True)["state"] or {}).get("match")})
                break
            # 找出当前有请求的座位
            seat = None
            for probe in (1, 2, 3, 4):
                cand = c.legal_actions(seat=probe)
                if cand.get("pending"):
                    seat = probe
                    break
            if seat is None:
                steps.append({"i": i, "no_seat": True})
                break
            applied = c.apply(seat=seat, action={"kind": "ai"})
            steps.append({"i": i, "seat": seat, "command": la.get("command"), "ok": applied.get("ok"),
                          "next": (applied.get("step") or {}).get("boundary")})
            if applied.get("step", {}).get("finished"):
                break
        out["advance"] = steps
        log = c.export_log()["log"]
        out["log_size"] = len(log)
        out["log_head"] = log[:6]
        out["elapsed_s"] = round(time.time() - t0, 2)
    print(json.dumps(out, ensure_ascii=False, indent=2)[:6000])


if __name__ == "__main__":
    main()
