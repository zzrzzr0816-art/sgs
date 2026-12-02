"""定向技能触发补全：对仍未触发技能的武将，用“随机对局 + 状态扰动”逼出冷门技能。

用法：
  python -X utf8 脚本\\技能触发补全.py --stats 输出报告/技能覆盖统计.json --attempts 3 --steps 140

扰动包括：伤害/失去体力/濒死、摸牌、回复、判定、弃牌、装备、随机用牌。
输出：输出报告/技能定向补全.json（本轮触发到的技能 + 仍未触发的武将/技能）。
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 世界模型 import GameWorld
from 世界模型.agent_api import controller


def load_pool():
    data = json.loads((ROOT / "规则资产" / "小程序武将池.json").read_text(encoding="utf-8"))
    return [g["id"] for g in data["generals"]]


def general_skills(generals):
    mapping = {}
    for gid in generals:
        path = ROOT / "武将建模" / (gid + ".source.json")
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        mapping[gid] = [s["skill_id"] for s in data.get("skills") or ()
                        if s.get("skill_id")]
    return mapping


def choose_actor(world):
    pending = getattr(world, "_agent_pending", None)
    if pending:
        return pending.get("owner")
    windows = [w for w in world.response_windows if w.result is None]
    if windows:
        return windows[-1].responder
    return controller(world)


def find_actor_with_actions(world):
    first = controller(world)
    for pid in [first] + [p for p in world.seat_order if p != first]:
        if world.legal_actions(pid):
            return pid
    return None


def inject(world, rng):
    """随机状态扰动；非法扰动直接跳过。"""
    alive = [p for p in world.seat_order if world.players[p].alive]
    if not alive:
        return
    kind = rng.choice([
        "damage", "lose_hp", "draw", "recover", "judge", "discard",
        "equip", "use_card", "strip_equipment", "empty_hand",
        "low_hp", "add_marks",
    ])
    try:
        if kind == "damage":
            source = rng.choice(alive)
            target = rng.choice(alive)
            world.command("damage", source=source, target=target,
                          amount=rng.choice([1, 1, 2]))
        elif kind == "lose_hp":
            world.command("lose_hp", target=rng.choice(alive), amount=1,
                          source=rng.choice(alive))
        elif kind == "draw":
            world.command("draw", player=rng.choice(alive),
                          count=rng.choice([1, 2]))
        elif kind == "recover":
            wounded = [p for p in alive if world.players[p].hp < world.players[p].max_hp]
            if wounded:
                world.command("recover", target=rng.choice(wounded), amount=1)
        elif kind == "judge":
            world.command("judge", player=rng.choice(alive))
        elif kind == "discard":
            pid = rng.choice(alive)
            hand = list(world.cards_in(pid, "手牌"))
            if hand:
                world.command("move_cards", uids=[rng.choice(hand)],
                              zone="DISCARD_PILE", owner=None)
        elif kind == "equip":
            pid = rng.choice(alive)
            for uid in world.cards_in(pid, "手牌"):
                cat = world.effective(uid, "category", pid)
                if cat in ("武器", "防具", "坐骑（-1）", "坐骑（+1）"):
                    world.command("move_cards", uids=[uid], zone="EQUIPMENT",
                                  owner=pid)
                    break
        elif kind == "use_card":
            pid = rng.choice(alive)
            hand = list(world.cards_in(pid, "手牌"))
            if hand:
                targets = [rng.choice(alive)]
                world.command("use_card", player=pid, uid=rng.choice(hand),
                              targets=targets)
        elif kind == "strip_equipment":
            pid = rng.choice(alive)
            slots = list(world.players[pid].equipment_slots.values())
            if slots:
                world.command("move_cards", uids=[rng.choice(slots)],
                              zone="DISCARD_PILE", owner=None)
        elif kind == "empty_hand":
            pid = rng.choice(alive)
            hand = list(world.cards_in(pid, "手牌"))
            if hand:
                world.command("move_cards", uids=hand, zone="DISCARD_PILE",
                              owner=None)
        elif kind == "low_hp":
            pid = rng.choice(alive)
            if world.players[pid].hp > 1:
                world.players[pid].hp = 1
                world.command("draw", player=pid, count=1)
            else:
                world.command("lose_hp", target=pid, amount=1,
                              source=rng.choice(alive))
        elif kind == "add_marks":
            pid = rng.choice(alive)
            marks = ["权", "橘", "拥怀", "忍", "梦", "烈", "魂", "星", "义",
                     "略", "储", "珠", "奇", "逆", "品", "冕", "博", "奕",
                     "龙", "虎", "豹", "军", "功", "粮", "州", "贤", "兵",
                     "乐", "怒", "暴", "道", "势", "威", "望", "名", "残"]
            name = rng.choice(marks)
            try:
                world.players[pid].character.marks[name] = (
                    world.players[pid].character.marks.get(name, 0) + 3)
            except Exception:
                pass
    except Exception:  # noqa: BLE001 - 扰动允许失败
        pass


def apply_preset(world, gid, attempt):
    """开局长局前布置有利状态：发牌、装备、标记、压血/空手等预设。"""
    others = [p for p in world.seat_order if p != gid]
    deck = list(world.zones[("DRAW_PILE", None, None)])
    rng = random.Random(attempt * 131 + 17)

    def draw_to(pid, count):
        for _ in range(count):
            pile = list(world.zones[("DRAW_PILE", None, None)])
            if not pile:
                return
            try:
                world.command("move_cards", uids=[pile[0]], zone="HAND",
                              owner=pid)
            except Exception:
                return

    for pid in world.seat_order:
        draw_to(pid, 6)
    equip_cards = []
    for pid in world.seat_order:
        hand = list(world.cards_in(pid, "手牌"))
        for uid in hand:
            cat = world.effective(uid, "category", pid)
            if cat in ("武器", "防具", "坐骑（-1）", "坐骑（+1）"):
                try:
                    world.command("equip", player=pid, uid=uid)
                except Exception:
                    pass
                break
    marks = ["权", "橘", "拥怀", "忍", "梦", "烈", "魂", "义", "略", "储",
             "珠", "奇", "逆", "品", "冕", "博", "奕", "龙", "虎", "豹",
             "军", "功", "粮", "州", "贤", "兵", "乐", "怒", "暴", "道",
             "势", "威", "望", "名", "残"]
    for name in marks:
        world.players[gid].character.marks[name] = 3
    if attempt % 4 == 0:
        for pid in world.seat_order:
            world.players[pid].hp = min(world.players[pid].hp,
                                        max(1, world.players[pid].max_hp - 1))
    elif attempt % 4 == 1:
        # 空手 + 半血：触发空城/失去装备类
        for pid in world.seat_order:
            hand = list(world.cards_in(pid, "手牌"))
            if hand:
                try:
                    world.command("move_cards", uids=hand,
                                  zone="DISCARD_PILE", owner=None)
                except Exception:
                    pass
    elif attempt % 4 == 2:
        # 失去装备
        for pid in world.seat_order:
            slots = list(world.players[pid].equipment_slots.values())
            if slots:
                try:
                    world.command("move_cards", uids=[rng.choice(slots)],
                                  zone="DISCARD_PILE", owner=None)
                except Exception:
                    pass
    else:
        for pid in others:
            world.players[pid].hp = 1


def run_general(gid, missing, pool, rng, attempts, steps):
    covered = set()
    hits = []
    for attempt in range(attempts):
        if set(missing) <= covered:
            break
        others = [g for g in pool if g != gid]
        lineup = [gid] + rng.sample(others, 3)
        rng.shuffle(lineup)
        try:
            world = GameWorld(lineup, seed=rng.randrange(1, 10**9))
            world.command("start_match")
        except Exception:
            continue
        template = gid
        try:
            pid = next((p for p in world.seat_order
                        if getattr(world.players[p].character, "template_id", None)
                        == template), world.seat_order[0])
            world._directed_pid = pid
            apply_preset(world, pid, attempt)
        except Exception:
            pass
        for step in range(steps):
            if world.match_state.get("ended"):
                break
            actor = choose_actor(world)
            actions = world.legal_actions(actor) if actor else []
            if not actions:
                actor = find_actor_with_actions(world)
                actions = world.legal_actions(actor) if actor else []
            if actions:
                active = [a for a in actions
                          if str(a.get("type", "")).startswith("ACTIVATE")
                          or a.get("operation") == "activate_skill"]
                if active and rng.random() < 0.5:
                    chosen = rng.choice(active)
                else:
                    chosen = rng.choice(actions)
                try:
                    world.step(chosen)
                except Exception:  # noqa: BLE001 - 随机动作允许失败
                    pass
            if rng.random() < 0.40:
                inject(world, rng)
            triggered = getattr(world, "triggered_skills", set())
            new = set(missing) & triggered
            if new - covered:
                covered |= new
                hits.append({"skill": sorted(new), "attempt": attempt,
                             "step": step, "lineup": lineup})
            if set(missing) <= covered:
                break
        if world.match_state.get("ended"):
            continue
    return covered, hits


def main(argv=None):
    parser = argparse.ArgumentParser(description="定向技能触发补全")
    parser.add_argument("--stats", default="输出报告/技能覆盖统计.json")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--steps", type=int, default=140)
    parser.add_argument("--seed0", type=int, default=5000)
    parser.add_argument("--out", default="输出报告/技能定向补全.json")
    parser.add_argument("--generals", nargs="*", default=None,
                        help="只补这些武将（默认全部未覆盖武将）")
    args = parser.parse_args(argv)

    stats_path = Path(args.stats) if Path(args.stats).is_absolute() else ROOT / args.stats
    stats = json.loads(stats_path.read_text(encoding="utf-8"))
    triggered = set(stats.get("triggered_skills") or ())
    pool = load_pool()
    gmap = general_skills(pool)
    targets = {}
    for gid, skills in gmap.items():
        missing = [sid for sid in skills if sid not in triggered]
        if missing:
            targets[gid] = missing
    if args.generals:
        wanted = set(args.generals)
        targets = {g: s for g, s in targets.items() if g in wanted}
    if not targets:
        print("没有待补武将")
        return 0

    rng = random.Random(args.seed0 * 7919 + 11)
    started = time.perf_counter()
    covered_all = {}
    remaining = dict(targets)
    for index, gid in enumerate(sorted(targets), 1):
        covered, hits = run_general(gid, targets[gid], pool, rng,
                                    args.attempts, args.steps)
        if covered:
            covered_all[gid] = sorted(covered)
        remaining[gid] = [s for s in targets[gid] if s not in covered]
        print(f"[{index}/{len(targets)}] {gid} 触发 {len(covered)}/{len(targets[gid])}"
              f" 仍缺 {len(remaining[gid])}", flush=True)

    triggered_union = sorted({s for skills in covered_all.values() for s in skills})
    report = {
        "schema": "directed-skill-exercise/1.0",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "attempts": args.attempts,
        "steps": args.steps,
        "elapsed_seconds": round(time.perf_counter() - started, 1),
        "triggered_skills": triggered_union,
        "covered_by_general": covered_all,
        "remaining_by_general": {g: s for g, s in remaining.items() if s},
    }
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"合计新触发 {len(triggered_union)} 个技能；仍有 "
          f"{sum(len(v) for v in remaining.values())} 个未触发")
    print(f"输出: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
