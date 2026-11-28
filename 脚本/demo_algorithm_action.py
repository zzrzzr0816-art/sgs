import sys, json
from pathlib import Path
sys.path.insert(0, r"D:\sgs")
from ltk引擎.shadow_match import load_mapping, resolve_generals, build_client, load_golden_deck

SUIT = {"黑桃": "spade", "红桃": "heart", "梅花": "club", "方块": "diamond"}
RANK = {"A": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9, "10": 10, "J": 11, "Q": 12, "K": 13}

feed = Path(r"D:\sgs\临时文件\replay\实机识屏_20261128_175922\算法输入.jsonl")
slice_frame = None
with feed.open(encoding="utf-8") as f:
    for line in f:
        try: o = json.loads(line)
        except Exception: continue
        own = o.get("own") or {}
        hand = own.get("hand") or []
        gens = [(v or {}).get("general") for v in (o.get("seats") or {}).values()]
        if (o.get("turn_seat") == 1 and o.get("phase") == "PLAY"
                and own.get("hand_complete") and len(hand) >= 3
                and any("杀" in (c.get("name") or "") for c in hand)
                and all(gens)):
            slice_frame = o; break
assert slice_frame, "no decision frame"
print("== 从信息流拆出的决策切片 ==")
print(json.dumps({k: slice_frame.get(k) for k in ("frame","stage","phase","round","turn_seat","window")}, ensure_ascii=False))
print("seats:", json.dumps({k: {kk: v.get(kk) for kk in ("general","hp","max_hp","alive","hand_count")} for k, v in slice_frame["seats"].items()}, ensure_ascii=False))
print("hand:", json.dumps(slice_frame["own"].get("hand"), ensure_ascii=False))

hand = []
for c in slice_frame["own"]["hand"]:
    hand.append({"name": c.get("name"),
                 "suit": SUIT.get(c.get("suit"), c.get("suit")),
                 "number": RANK.get(str(c.get("rank")), c.get("rank") if isinstance(c.get("rank"), int) else 1)})
seat_general = {int(k): v.get("general") for k, v in slice_frame["seats"].items() if v.get("general")}
print("座位武将:", seat_general)

by_template, by_name = load_mapping()
resolved, exts = resolve_generals(seat_general, {}, by_template, by_name)
client, packages = build_client(exts)
try:
    opening = hand[:4]
    extra = hand[4:] if len(hand) > 4 else []
    nm = client.new_match(seed=7, generals=[resolved[s]["fk_id"] for s in (1,2,3,4)],
                          opening_hands={"1": opening}, extra_deck=extra, deck=load_golden_deck())
    print("起手注入 deal_debug:", getattr(nm, "get", lambda *_: None)("deal_debug") or nm.get("deal_debug") if isinstance(nm, dict) else nm)
    hp = {str(k): {"hp": int(v["hp"]), "max_hp": int(v.get("max_hp") or v["hp"])}
          for k, v in slice_frame["seats"].items() if v.get("hp")}
    client.import_full_state({"hp_by_seat": hp})
    state = client.observe(seat=1)["state"]
    seat_of = {p["player_id"]: p["seat"] for p in state["players"]}
    hp_of = {p["seat"]: p.get("hp") for p in state["players"]}
    got = {(c.get("name"), c.get("suit"), c.get("number")) for c in state["players"][0]["hand"]}
    missing = [c for c in hand if (c["name"], c["suit"], c["number"]) not in got]
    if missing:
        # 识别确认的第 5 张牌用 reveal 落位（不编牌，来自切片）
        client.call("set_state", patch={"reveal": {"1": missing}})
        state = client.observe(seat=1)["state"]
        seat_of = {p["player_id"]: p["seat"] for p in state["players"]}
        hp_of = {p["seat"]: p.get("hp") for p in state["players"]}
    print("引擎已按切片起手:", [(c.get("name"), c.get("suit"), c.get("number")) for c in state["players"][0]["hand"]])

    la = client.legal_actions(1)
    print("\n== 算法部分看到的合法动作（规则层提供的候选空间）==")
    for a in la["actions"]:
        print(" -", a["card_name"], "target_min", a["target_min"], "legal_targets", a["legal_targets"])
    print(" buttons:", [b for b in (la.get("ui_candidates") or {}).get("buttons", []) if b.get("enabled")])

    # —— 最简策略（代替尚未实现的算法策略层）：优先杀，其次拆牌，再装备，最后结束 ——
    enemies = [p["player_id"] for p in state["players"] if p["seat"] in (2, 3) and p.get("alive", True)]
    chosen = None
    for a in la["actions"]:
        if "杀" in a["card_name"] and a["legal_targets"]:
            target = min([t for t in a["legal_targets"] if t in enemies] or a["legal_targets"],
                         key=lambda t: hp_of.get(seat_of.get(t), 99))
            chosen = {"kind": "play_card", "card_id": a["card_id"],
                      "targets": [target], "why": f"最简策略：对敌方（{seat_of.get(target)}号位）使用{a['card_name']}"}
            break
    if chosen is None:
        for a in la["actions"]:
            if a["card_name"] in ("过河拆桥", "顺手牵羊") and a["legal_targets"]:
                target = min([t for t in a["legal_targets"] if t in enemies] or a["legal_targets"],
                             key=lambda t: hp_of.get(seat_of.get(t), 99))
                chosen = {"kind": "play_card", "card_id": a["card_id"], "targets": [target],
                          "why": f"最简策略：拆敌方（{seat_of.get(target)}号位）"}
                break
    if chosen is None:
        for a in la["actions"]:
            if a["target_min"] == 0 and a["card_name"] in ("古锭刀", "寒冰剑", "八卦阵", "藤甲", "的卢", "赤兔"):
                chosen = {"kind": "play_card", "card_id": a["card_id"], "targets": [],
                          "why": f"最简策略：装备{a['card_name']}"}
                break
    if chosen is None:
        chosen = {"kind": "reply", "value": "End", "why": "最简策略：结束出牌阶段"}

    print("\n== 算法部分给出的操作 ==")
    print(json.dumps(chosen, ensure_ascii=False))
    before = len(client.call("export_events", since=0)["result"].get("events") or [])
    res = client.apply(1, chosen)
    print("执行结果:", {"ok": res.get("ok"), "step": res.get("step")})
    events = client.call("export_events", since=0)["result"].get("events") or []
    print("引擎返回事件:", len(events), "条")
    for e in events[-6:]:
        e = dict(e)
        print("  -", {k: e.get(k) for k in ("kind","log_type","from","to") if e.get(k) is not None},
              (e.get("skill_zh") or (e.get("card") or {}).get("name") or ""))
    after = client.observe(seat=1)["state"]["players"][0]
    print("行动后 seat1 手牌:", [(c.get("name"), c.get("suit"), c.get("number")) for c in after["hand"]])
    print("行动后 seat1 HP:", after.get("hp"))
finally:
    try: client.stop()
    except Exception: pass
