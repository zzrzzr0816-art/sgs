"""ltk 2v2 离线裁判验收检查：启动/单次调用性能、确定性 digest、隐藏信息隔离、动作注入。

运行：python ltk引擎/tests/run_checks.py
说明：需要 wasmoon 已装在 研究资料/工具/wasmoon；本检查只读上游、只写 stdout。
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ltk引擎.client import LtkOracleClient  # noqa: E402

RESULTS = []


def check(name, ok, detail=None):
    RESULTS.append({"check": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + ("" if detail is None else " :: " + json.dumps(detail, ensure_ascii=False)[:300]))


def main():
    # 1) 启动 < 5s
    with LtkOracleClient() as c:
        check("startup_ms<5000", c.startup_ms is not None and c.startup_ms < 5000, {"startup_ms": c.startup_ms})
        check("ping", c.ping().get("mode") is True, c.ping())

        # 2) new_match + 起手 4/4/4/5（P1 首回合摸 1 后 5/4/4/5）
        m = c.new_match(seed=7)
        hands = m.get("hand_counts") or {}
        check("new_match_boundary", m.get("ok") and m.get("boundary") is True, {"phase": m.get("phase")})
        check("hand_counts_5_4_4_5", [hands.get("1"), hands.get("2"), hands.get("3"), hands.get("4")] == [5, 4, 4, 5], hands)

        # 3) legal_actions 单次调用 < 50ms（预热后统计 50 次）
        la0 = c.legal_actions(seat=1)
        times = []
        for _ in range(50):
            t0 = time.perf_counter()
            c.legal_actions(seat=1)
            times.append((time.perf_counter() - t0) * 1000)
        avg = sum(times) / len(times)
        p95 = sorted(times)[int(len(times) * 0.95) - 1]
        check("legal_actions_avg<50ms", avg < 50, {"avg_ms": round(avg, 2), "p95_ms": round(p95, 2), "n": len(times)})
        check("legal_actions_has_play", la0.get("pending") and la0.get("command") == "PlayCard" and bool(la0.get("actions")),
              {"command": la0.get("command"), "actions": len(la0.get("actions") or [])})

        # 4) 隐藏信息隔离：observe(seat=1) 不能出现敌方手牌，队友手牌可见，牌堆只给数量
        obs = c.observe(seat=1)["state"]
        players = {p["seat"]: p for p in obs["players"]}
        enemy_hidden = all("hand" not in players[s] for s in (2, 3))
        teammate_visible = "hand" in players[4]
        check("hidden_enemy_hand", enemy_hidden, {"seats_with_hand": [s for s, p in players.items() if "hand" in p]})
        check("teammate_hand_visible", teammate_visible)
        check("draw_pile_order_hidden", isinstance(obs.get("draw_pile_count"), int) and "draw_pile" not in obs)
        full = c.observe(full=True)["state"]
        check("observer_full_has_all_hands", all("hand" in p for p in full["players"]))

        # 5) 动作注入：合法动作 → play_card reply → 状态推进
        la = c.legal_actions(seat=1)
        combo = (la.get("actions") or [None])[0]
        if combo:
            res = c.apply(seat=1, action={"kind": "play_card", "card_id": combo["card_id"],
                                          "targets": combo.get("legal_targets") or []})
            check("apply_play_card", res.get("ok") is True, {"card_name": combo.get("card_name"), "step": res.get("step")})
            log = c.export_log()["log"]
            check("export_log_has_reply", any(e.get("kind") == "reply" for e in log), {"log_size": len(log)})
        else:
            check("apply_play_card", False, "no legal action")

    # 6) 同 seed 复跑 digest 一致（相同 AI 动作序列）
    def run_digest():
        with LtkOracleClient() as c:
            c.new_match(seed=99)
            for _ in range(30):
                seat = None
                for probe in (1, 2, 3, 4):
                    r = c.legal_actions(seat=probe)
                    if r.get("pending"):
                        seat = probe
                        break
                if seat is None:
                    break
                res = c.apply(seat=seat, action={"kind": "ai"})
                if res.get("step", {}).get("finished"):
                    break
            return c.digest()

    d1 = run_digest()
    d2 = run_digest()
    check("determinism_same_seed_digest", d1 == d2, {"digest": d1[:16], "digest2": d2[:16]})

    print(json.dumps({"passed": sum(1 for r in RESULTS if r["ok"]), "total": len(RESULTS),
                      "results": RESULTS}, ensure_ascii=False, indent=1))
    return 0 if all(r["ok"] for r in RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
