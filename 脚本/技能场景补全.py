"""逐技能定向场景补全：对仍未触发的技能构造最接近真实时机的触发场景。

做法：
- 读取 技能覆盖统计.json 里未触发的技能；
- 对每个技能按其程序形态选择场景：
  * stage/listener：合成对应阶段的事件并派发（payload 多组变体）；
  * queries：直接查询对应规则属性；
  * card_properties：直接调用卡牌属性规则；
  * 其他（conversion/blocked/kernel）：先用受控对局场景尝试；
- 选择请求用“候选答案 + 重试”自动应答。
输出：输出报告/技能场景补全.json。
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 世界模型 import GameWorld
from 世界模型.agent_api import controller
from 世界模型.standard_runtime import SkillChoiceRequired

POOL_FILE = ROOT / "规则资产" / "小程序武将池.json"


def load_pool():
    data = json.loads(POOL_FILE.read_text(encoding="utf-8"))
    return [g["id"] for g in data["generals"]]


def program_of(gid, sid):
    path = ROOT / "武将建模" / (gid + ".source.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    for skill in data.get("skills") or ():
        if skill.get("skill_id") == sid:
            return skill.get("executable_ir") or {}
    return {}


def seat_of(world, template):
    for pid in world.seat_order:
        if getattr(world.players[pid].character, "template_id", None) == template:
            return pid
    return world.seat_order[0]


def make_world(gid, rng, pool):
    others = [g for g in pool if g != gid]
    lineup = [gid] + rng.sample(others, 3)
    rng.shuffle(lineup)
    world = GameWorld(lineup, seed=rng.randrange(1, 10 ** 9))
    try:
        world.command("start_match")
    except Exception:
        pass
    return world, lineup


def plausible_answer(request):
    kind = request.get("type")
    if kind in ("choose_mode", "zhulu_option", "yeyan_plan", "jiangchi_mode",
                "xuanhuo_choice", "taoxin_choice", "miji_count"):
        options = request.get("options") or []
        return options[0] if options else None
    if kind in ("select_player", "xuanhuo_slash_target"):
        candidates = request.get("candidates") or []
        return candidates[0] if candidates else None
    if kind == "select_skill_card":
        candidates = request.get("candidates") or []
        return candidates[0] if candidates else None
    if kind == "select_cards":
        candidates = request.get("candidates") or []
        count = request.get("min") or request.get("max") or 1
        count = min(int(count), len(candidates))
        return {"cards": list(candidates[:count])} if candidates else None
    if kind in ("activate_or_pass", "yes_no", "continue_judgment"):
        return False
    options = request.get("options") or request.get("candidates")
    if options:
        return options[0]
    return False


def stage_name(program):
    if program.get("stage"):
        return "stage", program["stage"]
    for listener in program.get("listeners") or ():
        if listener.get("stage"):
            return "listener", listener["stage"]
    return None, None


def synth_event(world, owner, stage, rng, variant):
    """按阶段名合成事件；返回 (event, stage) 或 None。"""
    others = [p for p in world.seat_order if p != owner]
    victim = rng.choice(others) if others else owner
    hand = list(world.cards_in(owner, "手牌"))
    discard = list(world.zones[("DISCARD_PILE", None, None)])
    card = rng.choice(hand or discard) if (hand or discard) else None
    slash_view = {"name": "杀", "category": "基本牌", "targets": [owner],
                  "suit": "spade", "rank": 7, "color": "black"}
    if stage.startswith("PHASE_START"):
        phase = stage.replace("PHASE_START_", "")
        e = world._new("PHASE_START", source=owner,
                       payload={"phase": phase, "number": 1})
        return e, stage
    if stage.startswith("PHASE_END"):
        phase = stage.replace("PHASE_END_", "")
        e = world._new("PHASE_END", source=owner,
                       payload={"phase": phase, "number": 1})
        return e, stage
    if stage == "TURN_START":
        return world._new("TURN_START", source=owner), stage
    if stage == "TURN_END":
        return world._new("TURN_END", source=owner), stage
    if stage.startswith("DAMAGE"):
        e = world._new("DAMAGE", source=victim if variant % 2 else owner,
                       target=owner if variant % 3 else victim,
                       payload={"final_amount": 1, "card_view": slash_view,
                                "targets": [owner]})
        return e, stage
    if stage.startswith("AFTER_CARD_MOVE") or stage == "CARD_MOVE":
        payload = {"cards": [card] if card else [], "reason": "discard",
                   "from": {card: ["HAND", owner, None]} if card else {},
                   "to": ["DISCARD_PILE", None, None]}
        return world._new("CARD_MOVE", payload=payload), stage
    if stage in ("TARGET_CONFIRMED", "BECOME_TARGET_CONFIRMING",
                 "TARGET_SELECT_BEGIN", "TARGET_VALIDATE"):
        e = world._new("TARGET", source=victim, target=owner,
                       payload={"card_view": slash_view, "targets": [owner]})
        return e, stage
    if stage.startswith("DYING"):
        world.players[owner].hp = 0
        return world._new("DYING_CHECK", target=owner,
                          payload={"target": owner}), stage
    if stage == "DRAW_MODIFY":
        return world._new("DRAW", target=owner,
                          payload={"count": 2, "reason": "effect"}), stage
    if stage == "PLAY_FINISHED" or stage == "CARD_USE_END":
        kind = "CARD_USE" if stage == "CARD_USE_END" else "CARD_PLAY"
        e = world._new(kind, source=owner,
                       payload={"card_view": slash_view, "targets": [victim],
                                "name": "杀", "subcards": [card] if card else []})
        return e, stage
    if stage.startswith("PINDIAN"):
        e = world._new("PINDIAN", source=owner,
                       payload={"participants": [owner, victim],
                                "ranks_by_player": {owner: 5, victim: 3},
                                "cards": [card] if card else [],
                                "submitted_cards": [card] if card else [],
                                "committed": {owner: card} if card else {}})
        return e, stage
    return None


def exercise_skill(gid, sid, program, pool, rng, max_tries=8):
    mode, stage = stage_name(program)
    variants = 4
    history = {}
    for attempt in range(max_tries):
        world, lineup = make_world(gid, rng, pool)
        pid = seat_of(world, gid)
        world._skill_choices = {k: list(v) for k, v in history.items()}
        try:
            if program.get("queries") and stage is None:
                for query in program["queries"]:
                    prop = query.get("property")
                    default = [] if isinstance(query.get("value"), list) else (
                        False if isinstance(query.get("value"), bool) else 0)
                    world.standard_runtime.query(world, prop, pid, default)
            elif program.get("card_properties"):
                hand = list(world.cards_in(pid, "手牌"))
                if hand:
                    rule = program["card_properties"][0]
                    world.standard_runtime.card_property(
                        world, pid, hand[0], rule["property"],
                        rule.get("from"), "use")
            elif program.get("conversion"):
                # 转化技：先尝试在窗口场景里使用
                pass
            elif program.get("kernel_constraints"):
                for prop in program["kernel_constraints"]:
                    world.standard_runtime.query(world, prop, pid, False)
            elif stage:
                event, event_stage = synth_event(world, pid, stage, rng, attempt % variants)
                if event is not None:
                    world._stage(event, event_stage)
        except SkillChoiceRequired as need:
            key = need.owner + ":" + need.skill
            history.setdefault(key, []).append(plausible_answer(need.request))
            continue
        except Exception:
            continue
        if sid in getattr(world, "triggered_skills", set()):
            return True, attempt, lineup
    return False, None, None


def main(argv=None):
    parser = argparse.ArgumentParser(description="逐技能定向场景补全")
    parser.add_argument("--stats", default="输出报告/技能覆盖统计.json")
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument("--seed0", type=int, default=7000)
    parser.add_argument("--out", default="输出报告/技能场景补全.json")
    args = parser.parse_args(argv)

    stats = json.loads((Path(args.stats) if Path(args.stats).is_absolute()
                        else ROOT / args.stats).read_text(encoding="utf-8"))
    triggered = set(stats.get("triggered_skills") or ())
    pool = load_pool()
    rng = random.Random(args.seed0 * 7919 + 17)
    remaining = []
    newly = []
    for gid in pool:
        path = ROOT / "武将建模" / (gid + ".source.json")
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for skill in data.get("skills") or ():
            sid = skill.get("skill_id")
            if not sid or sid in triggered:
                continue
            program = skill.get("executable_ir") or {}
            ok, attempt, lineup = exercise_skill(
                gid, sid, program, pool, rng, args.attempts)
            if ok:
                newly.append(sid)
                print(f"OK  {sid} (attempt={attempt})", flush=True)
            else:
                remaining.append({"skill": sid, "general": gid,
                                  "program_kind": (
                                      "queries" if program.get("queries")
                                      else "card_properties"
                                      if program.get("card_properties")
                                      else "conversion"
                                      if program.get("conversion")
                                      else "kernel"
                                      if program.get("kernel_constraints")
                                      else "stage")})
                print(f"MISS {sid} ({remaining[-1]['program_kind']})", flush=True)

    report = {
        "schema": "directed-scenario/1.0",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "triggered_skills": newly,
        "remaining": remaining,
    }
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"新触发 {len(newly)} 个；仍缺 {len(remaining)} 个")
    print(f"输出: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
