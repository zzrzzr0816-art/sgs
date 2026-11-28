"""把引擎原始事件压成算法层可直接消费的事件流（去掉内部对象，只留语义字段）。"""
import json, sys
from pathlib import Path

SUIT = {1: "黑桃", 2: "梅花", 3: "红桃", 4: "方块"}
RANK = {1: "A", 11: "J", 12: "Q", 13: "K"}
LOG_KIND = {
    "#UseCard": "USE_CARD", "#UseCardToTargets": "USE_CARD",
    "#ResponsePlayCard": "RESPOND", "#Damage": "DAMAGE",
    "$TurnStart": "TURN_START", "$TurnEnd": "TURN_END", "$RoundStart": "ROUND_START",
    "#InvokeSkill": "SKILL", "#LoseHp": "LOSE_HP", "#DiscardCard": "DISCARD",
}

def card_of(c):
    if not isinstance(c, dict):
        return None
    suit = SUIT.get(c.get("suit"), c.get("suit"))
    rank = RANK.get(c.get("number"), c.get("number"))
    return {"name": c.get("name"), "suit": suit, "rank": rank}

def seat_of(value, pid2seat):
    try:
        return pid2seat.get(int(value), value)
    except (TypeError, ValueError):
        return value

def main(src, out):
    pid2seat = {}
    rows = []
    with open(src, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            d = json.loads(line)
            if d.get("kind") == "seat_map":
                pid2seat = {int(k): v for k, v in (d.get("pid2seat") or {}).items()}
                rows.append({"kind": "SEAT_MAP", "pid2seat": pid2seat,
                             "seat_general": d.get("seat_general")})
                continue
            e = d.get("event") or {}
            kind = e.get("kind")
            if kind == "game_log":
                log_type = e.get("log_type") or ""
                item = {"seq": e.get("seq"), "clock": d.get("clock"),
                        "kind": LOG_KIND.get(log_type, log_type or "LOG"),
                        "log_type": log_type,
                        "from_seat": seat_of(e.get("from"), pid2seat),
                        "to_seats": [seat_of(x, pid2seat) for x in (e.get("to") or [])],
                        "card": card_of(e.get("card") if isinstance(e.get("card"), dict) else None),
                        "evidence_frame": e.get("evidence_frame"),
                        "trace": e.get("trace_source") or "SIM"}
                rows.append({k: v for k, v in item.items() if v not in (None, [], "")})
            elif kind == "force_play":
                item = {"seq": e.get("seq"), "clock": d.get("clock"), "kind": "USE_CARD",
                        "from_seat": e.get("seat"),
                        "to_seats": [t.get("seat") for t in (e.get("targets") or [])
                                     if isinstance(t, dict) and t.get("seat") is not None],
                        "card": card_of(e.get("card")),
                        "evidence_frame": e.get("evidence_frame"),
                        "trace": "FORCED_FROM_RECOGNITION",
                        "placement": e.get("placement")}
                rows.append({k: v for k, v in item.items() if v not in (None, [], "")})
            elif kind == "skill":
                item = {"seq": e.get("seq"), "clock": d.get("clock"), "kind": "SKILL",
                        "from_seat": seat_of(e.get("from"), pid2seat),
                        "skill": e.get("skill_zh") or e.get("skill"),
                        "evidence_frame": e.get("evidence_frame"), "trace": "SIM"}
                rows.append({k: v for k, v in item.items() if v not in (None, [], "")})
    Path(out).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"写出 {out}：{len(rows)} 条（含 SEAT_MAP 1 条）")

if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else r"D:\sgs\输出报告\影子_原始模式2\引擎原始事件.jsonl"
    out = sys.argv[2] if len(sys.argv) > 2 else r"D:\sgs\输出报告\影子_原始模式2\引擎事件_算法版.jsonl"
    main(src, out)
