"""ltk 2v2 离线规则裁判 Python oracle：固定局面对拍 + 差异报告。

做什么：
1) 用本项目 `世界模型.GameWorld` 构造 10 个固定“开局 P1 出牌阶段”局面（武将/起手/体力）；
2) 通过 `ltk引擎.client.LtkOracleClient` 建 ltk 2v2 局，用 new_match(opening_hands/generals/extra_deck)
   注入同一局面（v0：开局注入；中局的装备/判定/牌堆剩余注入未实现，见 README）；
3) 对比：导入后的武将/手牌/体力、P1 合法动作（可用的牌集合、每张牌的目标集合、结束出牌）、
   以及 2v2 profile（起手 4/4/4/5、1/4 vs 2/3、首回合 P1 摸 1、队友手牌可见）；
4) 差异按 rule_conflict 分类写入 `ltk引擎/reports/`。

用法：
    python ltk引擎/oracle.py            # 生成并跑 10 个局面，输出报告
    python ltk引擎/oracle.py --keep-scenarios   # 同时把局面写入 baseline/W00_scenarios/
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 世界模型 import GameWorld  # noqa: E402
from 世界模型.standard_runtime import SkillChoiceRequired  # noqa: E402
from ltk引擎.client import LtkOracleClient  # noqa: E402

REPORTS = ROOT / "ltk引擎" / "reports"
BASELINE = ROOT / "ltk引擎" / "baseline" / "W00_scenarios"
MAPPING = ROOT / "脚本" / "freekill_probe" / "out" / "general_pool_mapping.json"

SEAT_OF_PID = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}
PID_OF_SEAT = {v: k for k, v in SEAT_OF_PID.items()}

# 10 个固定局面：武将组合 + 手牌（只使用 ltk 核心 standard 包已加载的标包武将）
SCENARIOS = [
    {"id": "W00", "seed": 11, "generals": ["标/主/刘备", "标/虎/张飞", "标/虎/赵云", "标/主/孙权"],
     "hands": {"P1": ["杀", "闪", "桃", "过河拆桥", "杀"], "P2": ["闪", "闪", "桃", "杀"],
               "P3": ["杀", "闪", "无懈可击", "桃"], "P4": ["杀", "酒", "闪", "桃", "杀"]}},
    {"id": "W01", "seed": 12, "generals": ["标/主/曹操", "标/谋/司马懿", "标/华/甄姬", "标/猛/许褚"],
     "hands": {"P1": ["杀", "闪", "决斗", "桃", "杀"], "P2": ["闪", "桃", "杀", "过河拆桥"],
               "P3": ["杀", "闪", "无中生有", "桃"], "P4": ["杀", "闪", "桃", "酒", "决斗"]}},
    {"id": "W02", "seed": 13, "generals": ["标/主/孙权", "标/谋/周瑜", "标/猛/黄盖", "标/谋/陆逊"],
     "hands": {"P1": ["杀", "闪", "桃", "顺手牵羊", "闪"], "P2": ["杀", "闪", "桃", "无懈可击"],
               "P3": ["杀", "闪", "桃", "酒"], "P4": ["杀", "闪", "桃", "无中生有", "杀"]}},
    {"id": "W03", "seed": 14, "generals": ["标/华/孙尚香", "标/猛/甘宁", "标/华/大乔", "标/华/小乔"],
     "hands": {"P1": ["杀", "闪", "桃", "过河拆桥", "杀"], "P2": ["杀", "闪", "桃", "顺手牵羊"],
               "P3": ["闪", "闪", "桃", "杀"], "P4": ["杀", "桃", "酒", "闪", "无懈可击"]}},
    {"id": "W04", "seed": 15, "generals": ["标/虎/关羽", "标/虎/马超", "标/名/吕布", "标/虎/张飞"],
     "hands": {"P1": ["杀", "杀", "闪", "酒", "杀"], "P2": ["闪", "桃", "杀", "杀"],
               "P3": ["闪", "桃", "杀", "闪"], "P4": ["杀", "闪", "桃", "决斗", "杀"]}},
    {"id": "W05", "seed": 16, "generals": ["标/主/刘备", "标/华/黄月英", "标/主/曹操", "标/谋/司马懿"],
     "hands": {"P1": ["杀", "闪", "桃", "铁索连环", "杀"], "P2": ["闪", "桃", "无懈可击", "杀"],
               "P3": ["杀", "闪", "桃", "火攻"], "P4": ["杀", "闪", "桃", "无中生有", "闪"]}},
    {"id": "W06", "seed": 17, "generals": ["标/主/孙权", "标/华/孙尚香", "标/华/大乔", "标/华/小乔"],
     "hands": {"P1": ["杀", "闪", "桃", "乐不思蜀", "闪"], "P2": ["杀", "闪", "桃", "兵粮寸断"],
               "P3": ["杀", "闪", "桃", "闪电"], "P4": ["杀", "闪", "桃", "无懈可击", "杀"]}},
    {"id": "W07", "seed": 18, "generals": ["标/主/刘备", "标/虎/张飞", "标/虎/赵云", "标/主/孙权"],
     "hands": {"P1": ["杀", "闪", "桃", "决斗", "杀"], "P2": ["杀", "闪", "桃", "无中生有"],
               "P3": ["杀", "闪", "桃", "过河拆桥"], "P4": ["杀", "闪", "桃", "顺手牵羊", "杀"]}},
    {"id": "W08", "seed": 19, "generals": ["标/猛/黄盖", "标/主/曹操", "标/谋/司马懿", "标/华/甄姬"],
     "hands": {"P1": ["杀", "闪", "桃", "酒", "杀"], "P2": ["杀", "闪", "桃", "决斗"],
               "P3": ["杀", "闪", "桃", "无懈可击"], "P4": ["杀", "闪", "桃", "无中生有", "杀"]}},
    {"id": "W09", "seed": 20, "generals": ["标/主/刘备", "标/虎/关羽", "标/猛/许褚", "标/名/华佗"],
     "hands": {"P1": ["杀", "闪", "桃", "过河拆桥", "杀"], "P2": ["杀", "闪", "桃", "火攻"],
               "P3": ["杀", "闪", "桃", "无懈可击"], "P4": ["杀", "闪", "桃", "酒", "闪"]}},
]


def load_general_map() -> dict:
    """our template_id -> fk general id；优先选 ltk 当前已加载包（standard/standard_cards/maneuvering/test）里的对应将，
    避免映射到未加载扩展包（如 mini/mobile/shzl）导致 host 不认识该武将。"""
    data = json.loads(MAPPING.read_text(encoding="utf8"))
    # ltk_service 默认加载：FreeKill 主仓 core + gamemode/utility/shzl
    loaded_pkgs = {"standard", "standard_cards", "maneuvering", "test", "shzl/pkg"}
    reverse: dict[str, str] = {}
    for row in data.get("fk_pool", []):
        tid = row.get("our_template_id")
        if not tid:
            continue
        pkg = row.get("fk_package") or ""
        if tid not in reverse or (pkg in loaded_pkgs and not reverse[tid + "::core"]):
            if pkg in loaded_pkgs:
                reverse[tid] = row["fk_id"]
                reverse[tid + "::core"] = row["fk_id"]
            elif tid not in reverse:
                reverse[tid] = row["fk_id"]
    return {k.split("::")[0]: v for k, v in reverse.items() if "::" not in k}


def drive(world: GameWorld, name: str, **kwargs):
    """执行命令：可选触发一律放弃；强制选择用第一个合法候选补齐（与 测试/test_agent_api.py 一致）。"""
    extra = {}
    for _ in range(60):
        choices = {p + ":" + sid: [False] * 100 for p, sid in world.standard_runtime.installed}
        for key, answers in extra.items():
            choices[key] = list(answers)
        try:
            return world.command(name, skill_choices=choices, **kwargs)
        except SkillChoiceRequired as need:
            key = need.owner + ":" + need.skill
            pool = need.request.get("candidates") or need.request.get("options") or []
            if not pool:
                raise
            extra[key] = list(extra.get(key, [])) + [pool[0]]
    raise AssertionError("decision loop")


def quiet_choices(world: GameWorld) -> dict:
    return {p + ":" + sid: [False] * 100 for p, sid in world.standard_runtime.installed}


def build_world(scenario: dict) -> GameWorld:
    """构造我方 GameWorld 开局局面（P1 出牌阶段，手牌按 fixture 指定）。"""
    world = GameWorld(scenario["generals"], seed=scenario["seed"])
    drive(world, "start_match")
    drive(world, "start_turn", player="P1")
    drive(world, "start_phase", phase="PLAY")
    # 清空全部手牌回到牌堆（保留牌堆可发牌），再按 fixture 发手牌
    for pid in world.players:
        cards = list(world.cards_in(pid, "手牌"))
        if cards:
            world.command("move_cards", uids=cards, zone="DRAW_PILE", skill_choices=quiet_choices(world))
    used = set()
    for pid, names in scenario["hands"].items():
        for name in names:
            uid = next((u for u, c in world.cards.items()
                        if u not in used and c.printed_name == name
                        and world.locate(u)[0] == "DRAW_PILE"), None)
            if uid is None:
                raise RuntimeError(f"fixture card not found in draw pile: {name}")
            used.add(uid)
            world.command("move_cards", uids=[uid], zone="HAND", owner=pid,
                          skill_choices=quiet_choices(world))
    return world


SUIT_BY_NAME = {"spade": 1, "club": 2, "heart": 3, "diamond": 4}
SUIT_BY_ID = {v: k for k, v in SUIT_BY_NAME.items()}


def _norm_suit(suit):
    if isinstance(suit, int) or (isinstance(suit, str) and suit.isdigit()):
        return SUIT_BY_ID.get(int(suit), str(suit))
    return str(suit)


def card_spec(card) -> dict:
    return {"name": card.printed_name, "suit": _norm_suit(card.printed_suit), "number": card.printed_rank}


def our_view(world: GameWorld, seat: str) -> dict:
    """我方局面摘要（只取对比所需字段）。"""
    players = {}
    for pid in world.players:
        p = world.players[pid]
        hand = [card_spec(world.cards[u]) for u in world.cards_in(pid, "手牌")]
        players[pid] = {
            "seat": SEAT_OF_PID[pid], "template_id": p.character.template_id,
            "hp": p.hp, "max_hp": p.max_hp, "alive": p.alive,
            "team": p.team, "hand": hand,
            "equipment": [card_spec(world.cards[u]) for u in world.cards_in(pid, "装备区的牌")],
            "judge": [card_spec(world.cards[u]) for u in world.cards_in(pid, "判定区的牌")],
        }
    return {
        "players": players,
        "turn": dict(world.turn_state), "phase": dict(world.phase_state),
        "seat_order": list(world.seat_order),
        "draw_pile_count": len(world.zones[("DRAW_PILE", None, None)]),
        "discard": [card_spec(world.cards[u]) for u in world.zones[("DISCARD_PILE", None, None)]],
        "match": dict(world.match_state),
    }


def our_legal_summary(world: GameWorld, pid: str = "P1") -> dict:
    """把我方 legal_actions 归一到可对比的签名。"""
    actions = world.legal_actions(pid)
    cards: dict[str, set] = {}
    skills = set()
    end_available = False
    others = {}
    for a in actions:
        t = a["type"]
        op = a["operation"]
        params = a.get("parameters") or {}
        if op == "use_card":
            uid = params.get("uid")
            card = world.cards.get(uid)
            if card:
                name = card.printed_name
                targets = tuple(SEAT_OF_PID.get(t2, t2) for t2 in (params.get("targets") or []))
                cards.setdefault(name, set()).add(targets)
        elif op == "activate_skill":
            skills.add(params.get("skill"))
        elif op in ("end_phase", "end_turn", "pass", "turn_over") or t in ("END_PHASE", "PASS"):
            end_available = True
        else:
            others[f"{t}:{op}"] = others.get(f"{t}:{op}", 0) + 1
    return {
        "cards": {k: sorted(v) for k, v in sorted(cards.items())},
        "skills": sorted(skills),
        "end_phase_available": end_available,
        "other_actions": others,
        "total": len(actions),
    }


def import_payload(scenario: dict, world: GameWorld, gfk: dict) -> dict:
    """构造 ltk new_match 参数：按 seat 的起始手牌（P4 5 张）、P1 第五张作为首回合摸牌、武将、体力。"""
    hands_by_seat = {seat: [] for seat in ("P1", "P2", "P3", "P4")}
    for pid, names in scenario["hands"].items():
        hands_by_seat[pid] = names
    # ltk 流程：初始 4/4/4/5，首回合 P1 摸 1 → P1 的第 5 张必须作为初始发牌后的下一张
    opening = {
        "1": [spec for spec in _hand_specs(world, "P1")[:4]],
        "2": _hand_specs(world, "P2"),
        "3": _hand_specs(world, "P3"),
        "4": _hand_specs(world, "P4"),
    }
    leftover = _hand_specs(world, "P1")[4:]
    return {
        "seed": scenario["seed"],
        "generals": [gfk.get(scenario["generals"][i]) for i in range(4)],
        "opening_hands": opening,
        "extra_deck": leftover,
    }


def _hand_specs(world: GameWorld, pid: str) -> list:
    return [card_spec(world.cards[u]) for u in world.cards_in(pid, "手牌")]


def ltk_legal_summary(la: dict, seat_order: list) -> dict:
    """把 ltk legal_actions 归一：card_name -> 目标 seat 集合 + 技能数 + End 按钮。"""
    cards: dict[str, set] = {}
    for combo in la.get("actions") or []:
        name = combo.get("card_name")
        targets = tuple(sorted(_seat_of_ltk_pid(t, seat_order) for t in (combo.get("legal_targets") or [])))
        cards.setdefault(name, set()).add(targets)
    ui = la.get("ui_candidates") or {}
    buttons = {b.get("id"): b.get("enabled") for b in (ui.get("buttons") or [])}
    return {
        "cards": {k: sorted(v) for k, v in sorted(cards.items())},
        "skills": list(ui.get("skills") or []),
        "end_phase_available": any(b.get("id") == "End" and b.get("enabled") for b in (ui.get("buttons") or [])),
        "buttons": buttons,
        "command": la.get("command"),
        "total_ui_cards": len(ui.get("cards") or []),
    }


def _seat_of_ltk_pid(pid, seat_order: list) -> int:
    for row in seat_order:
        if row.get("player_id") == pid:
            return row.get("seat")
    return pid


def compare_scenario(scenario: dict, world: GameWorld, client: LtkOracleClient, gfk: dict) -> dict:
    own = our_view(world, "P1")
    own_legal = our_legal_summary(world, "P1")
    payload = import_payload(scenario, world, gfk)
    res = {"id": scenario["id"], "seed": scenario["seed"], "differences": [], "checks": {}}

    nm = client.new_match(seed=payload["seed"], generals=payload["generals"],
                          opening_hands=payload["opening_hands"], extra_deck=payload["extra_deck"])
    res["ltk_new_match"] = {k: nm.get(k) for k in ("ok", "phase", "boundary", "hand_counts")}
    if not nm.get("ok"):
        res["differences"].append({"category": "ltk_setup_failed", "detail": nm})
        return res

    imp = client.import_full_state({
        "generals_by_seat": {str(i + 1): payload["generals"][i] for i in range(4)},
        # 注意：这里用“首回合摸牌后”的完整手牌做校验（P1=5，其他按 fixture）
        "hands_by_seat": {str(seat): _hand_specs(world, PID_OF_SEAT[seat]) for seat in range(1, 5)},
        "hp_by_seat": {str(v["seat"]): {"hp": v["hp"], "max_hp": v["max_hp"]} for v in own["players"].values()},
    })
    res["import"] = {
        "ok": imp.get("ok"), "patches": imp.get("patches"),
        "diffs": imp.get("diffs"),
    }
    if imp.get("diffs"):
        res["differences"].append({"category": "state_import", "detail": imp.get("diffs")})

    state = client.observe(full=True)["state"]
    res["ltk_state"] = state
    ltk_players = {p["seat"]: p for p in state.get("players") or []}
    # 导入校验：武将/手牌/体力
    for seat in range(1, 5):
        want = own["players"][PID_OF_SEAT[seat]]
        got = ltk_players.get(seat) or {}
        if got.get("general") != payload["generals"][seat - 1]:
            res["differences"].append({"category": "general_mismatch", "seat": seat,
                                       "want": payload["generals"][seat - 1], "got": got.get("general")})
        if (got.get("hp"), got.get("max_hp")) != (want["hp"], want["max_hp"]):
            res["differences"].append({"category": "hp_mismatch", "seat": seat,
                                       "want": [want["hp"], want["max_hp"]], "got": [got.get("hp"), got.get("max_hp")]})
        want_hand = sorted(f'{c["name"]}|{c["suit"]}|{c["number"]}' for c in want["hand"])
        got_hand = sorted(f'{c["name"]}|{_norm_suit(c["suit"])}|{c["number"]}' for c in (got.get("hand") or []))
        if want_hand != got_hand:
            res["differences"].append({"category": "hand_mismatch", "seat": seat, "want": want_hand, "got": got_hand})

    # 2v2 profile 校验（ltk 侧）
    res["checks"]["ltk_hand_counts"] = {seat: (ltk_players.get(seat) or {}).get("hand_count") for seat in range(1, 5)}
    res["checks"]["ltk_teams"] = {seat: (ltk_players.get(seat) or {}).get("team") for seat in range(1, 5)}

    la = client.legal_actions(seat=1)
    res["ltk_legal"] = {"command": la.get("command"), "pending": la.get("pending")}
    ltk_legal = ltk_legal_summary(la, state.get("seat_order") or [])
    res["checks"]["ltk_legal"] = ltk_legal
    res["checks"]["our_legal"] = own_legal

    # 可用的牌集合对比
    our_cards = set(own_legal["cards"])
    ltk_cards = set(ltk_legal["cards"])
    if our_cards != ltk_cards:
        res["differences"].append({
            "category": "legal_card_set",
            "only_ours": sorted(our_cards - ltk_cards),
            "only_ltk": sorted(ltk_cards - our_cards),
        })
    # 每张同名牌的目标集合对比（按“该牌可选的 seat 并集”对比；ltk 给的是并集，我方按动作去重）
    for name in sorted(our_cards & ltk_cards):
        our_t = set()
        for t in own_legal["cards"][name]:
            our_t.update(t)
        ltk_t = set()
        for t in ltk_legal["cards"][name]:
            ltk_t.update(t)
        if our_t != ltk_t:
            res["differences"].append({"category": "legal_targets", "card": name,
                                       "only_ours": sorted(our_t - ltk_t), "only_ltk": sorted(ltk_t - our_t)})
    if own_legal["end_phase_available"] != ltk_legal["end_phase_available"]:
        res["differences"].append({"category": "end_phase", "ours": own_legal["end_phase_available"],
                                   "ltk": ltk_legal["end_phase_available"]})

    # 我方局面摘要入报告（便于人工复核）
    res["our_state"] = own
    res["our_legal"] = own_legal
    return res


def run_all(keep_scenarios: bool = False) -> dict:
    REPORTS.mkdir(parents=True, exist_ok=True)
    if keep_scenarios:
        BASELINE.mkdir(parents=True, exist_ok=True)
    gfk = load_general_map()
    results = []
    with LtkOracleClient() as client:
        startup = client.startup_ms
        for scenario in SCENARIOS:
            world = build_world(scenario)
            res = compare_scenario(scenario, world, client, gfk)
            results.append(res)
            print(f"[oracle] {scenario['id']}: diffs={len(res['differences'])}", flush=True)
            if keep_scenarios:
                (BASELINE / f"{scenario['id']}.json").write_text(
                    json.dumps({"scenario": scenario, "our_state": res.get("our_state"),
                                "our_legal": res.get("our_legal")}, ensure_ascii=False, indent=1),
                    encoding="utf8")
    summary = {
        "schema_version": "ltk-oracle-diff/1.0",
        "generated_at": None,
        "ltk_startup_ms": startup,
        "scenarios": len(results),
        "scenarios_without_diff": sum(1 for r in results if not r["differences"]),
        "diff_counts": _count_categories(results),
        "results": results,
    }
    import datetime
    summary["generated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    (REPORTS / "W00_diff_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf8")
    (REPORTS / "W00_diff_report.md").write_text(_render_markdown(summary), encoding="utf8")
    return summary


def _count_categories(results: list) -> dict:
    counts: dict[str, int] = {}
    for r in results:
        for d in r["differences"]:
            counts[d["category"]] = counts.get(d["category"], 0) + 1
    return counts


def _render_markdown(summary: dict) -> str:
    lines = [
        "# ltk 2v2 离线裁判 vs 本项目世界模型：固定局面对拍报告",
        "",
        f"- 生成时间：{summary['generated_at']}",
        f"- ltk 服务启动：{summary['ltk_startup_ms']} ms",
        f"- 局面数：{summary['scenarios']}；无差异局面：{summary['scenarios_without_diff']}",
        f"- 差异分类计数：{json.dumps(summary['diff_counts'], ensure_ascii=False)}",
        "",
        "## 每个局面",
        "",
        "| 局面 | 差异数 | 差异分类 | ltk 可用牌 | 我方可用牌 | End |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in summary["results"]:
        cats = sorted({d["category"] for d in r["differences"]})
        ltk_legal = (r.get("checks") or {}).get("ltk_legal") or {}
        our_legal = (r.get("checks") or {}).get("our_legal") or {}
        lines.append(
            f"| {r['id']} | {len(r['differences'])} | {', '.join(cats) or '—'} | "
            f"{', '.join(sorted(ltk_legal.get('cards') or {})) or '—'} | "
            f"{', '.join(sorted(our_legal.get('cards') or {})) or '—'} | "
            f"{ltk_legal.get('end_phase_available')} / {our_legal.get('end_phase_available')} |")
    lines += [
        "",
        "## 差异明细（rule_conflict 分类）",
        "",
    ]
    for r in summary["results"]:
        if not r["differences"]:
            continue
        lines.append(f"### {r['id']}（{len(r['differences'])} 项）")
        for d in r["differences"]:
            lines.append(f"- `{d['category']}`：{json.dumps(d, ensure_ascii=False)[:1200]}")
        lines.append("")
    lines += [
        "## 已知差异归因（本版 W00 对拍）",
        "",
        "本轮 10 局面共 3 条差异，均集中在 `legal_targets`，已定位到两侧语义/建模差异（不是崩溃或注入错误）：",
        "",
        "1. **【酒】的目标集合（W04、W08）**：我方 `GameWorld.legal_actions` 把【酒】的目标列为自己（seat 1）；"
        "ltk 的 PlayCard 场景把【酒】视为自动以自己为目标、不出现在“可选目标”列表里（其 targetFilter 对自身返回 false）。"
        "两边都允许使用【酒】，只是“是否把 self 列进 targets”的表征不同。",
        "2. **W04【杀】多出 seat 3**：我方世界模型给 标/虎/关羽 建模了 `青龙`（虚拟青龙偃月刀，"
        "`standard_runtime.py` 中 `attack_range=3, if_no_weapon`），把攻击范围算成 3，因此距离 2 的 seat 3 也算合法目标；"
        "ltk 侧该关羽没有装备武器、【杀】攻击范围 1，距离 2 的 seat 3 不可选。属**世界模型侧规则建模差异**，"
        "需按 rule_conflict 流程裁定（FreeKill 行为与“无武器关羽范围 1”的官方规则一致）。",
        "",
        "另外，早期版本 W03/W06 的 `hand_mismatch/state_import`（seat 4）已定位为小乔【红颜】锁定视为滤镜："
        "`Fk:getCardById` 默认返回过滤视图（♠视为♥），旧 `export_state` 拿它当真实手牌导致误报。"
        "现已改为 `export_state` 导出**真实牌面**（`getCardById(id, true)`），注入本身无差异，相关误报已消除。",
        "",
        "## 说明与限制",
        "",
        "- ltk 侧合法动作来自其 RequestHandler 的 UI 模拟场景（可用牌/技能/目标/按钮），"
        "我方来自 `GameWorld.legal_actions`；两边语义不完全同构，技能名未做跨模型映射（只比数量/集合存在性）。",
        "- 本 oracle v0 只做**开局 P1 出牌阶段**的状态注入：起手牌通过 `room:tableRandomPick` 发牌钩子注入，"
        "武将/体力在决策边界打补丁；中局的装备/判定区/牌堆剩余/当前阶段注入尚未实现（见 `ltk引擎/README.md` 限制与 file:line）。",
        "- 差异不等于 FreeKill 正确或我方错误；需按项目证据优先级与 rule_conflict 流程人工裁定。",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    summary = run_all(keep_scenarios="--keep-scenarios" in sys.argv)
    print(json.dumps({k: summary[k] for k in ("scenarios", "scenarios_without_diff", "diff_counts", "ltk_startup_ms")},
                     ensure_ascii=False, indent=2))
