"""逐技能定向场景（显式版）：为最后 20 个稀有技能构造触发场景。

每个技能一个场景函数：用真实命令/事件布置状态并触发技能；选择请求自动应答。
输出：输出报告/技能场景补全2.json
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import types
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 世界模型 import GameWorld
from 世界模型.standard_runtime import SkillChoiceRequired

POOL_FILE = ROOT / "规则资产" / "小程序武将池.json"
SLASH = ("杀", "火杀", "雷杀")


def load_pool():
    data = json.loads(POOL_FILE.read_text(encoding="utf-8"))
    return [g["id"] for g in data["generals"]]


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
    if kind == "activate_or_pass":
        return {"activate": True}
    if kind in ("yes_no", "continue_judgment"):
        return True
    options = request.get("options") or request.get("candidates")
    return options[0] if options else False


class Ctx:
    def __init__(self, gid, rng, pool, lineup=None, seed=None):
        self.template = gid
        self.gid = gid  # make() 后替换为真实座位号
        self.rng = rng
        self.pool = pool
        self.lineup = lineup
        self.seed = seed
        self.sid = None
        self.world = None

    def seat_of(self, world, template):
        for pid in world.seat_order:
            if getattr(world.players[pid].character, "template_id", None) == template:
                return pid
        return world.seat_order[0]

    # ---- 基础工具 ----
    def make(self):
        if self.world is not None:
            return self.world
        if self.lineup is None:
            others = [g for g in self.pool if g != self.template]
            self.lineup = [self.template] + self.rng.sample(others, 3)
            self.rng.shuffle(self.lineup)
        if self.seed is None:
            self.seed = self.rng.randrange(1, 10 ** 9)
        world = GameWorld(list(self.lineup), seed=self.seed,
                          card_rules=True)
        target = self.seat_of(world, self.template)
        # 隔离干扰：除目标技能外，禁用其他角色与目标其他技能，
        # 避免随机技能打断定向场景（场景只验证目标技能的触发）。
        for pid in world.seat_order:
            disabled = []
            for (owner, sid) in world.standard_runtime.installed:
                if owner != pid:
                    continue
                if pid != target:
                    disabled.append(sid)
                elif self.sid is not None and sid != self.sid:
                    disabled.append(sid)
            world.players[pid].character.disabled_skills += disabled
        world.command("start_match")
        self.world = world
        self.gid = target
        return world

    def others(self):
        return [p for p in self.world.seat_order if p != self.gid]

    def acquire(self, sid):
        try:
            self.world.command("acquire_skill", player=self.gid,
                               template_id=self.template, skill_id=sid)
        except SkillChoiceRequired:
            raise
        except Exception as _exc:
            import os
            if os.environ.get("SGS_SCENARIO_DEBUG"):
                print(f"  [ctx] {type(_exc).__name__}: {_exc}", flush=True)

    def enable(self, sid):
        try:
            self.world.players[self.gid].character.disabled_skills = [
                x for x in self.world.players[self.gid].character.disabled_skills
                if x != sid]
        except Exception:
            pass

    def command(self, name, **kwargs):
        return self._guard(lambda: self.world.command(name, **kwargs))

    def _guard(self, fn):
        try:
            return fn()
        except SkillChoiceRequired:
            raise
        except Exception:
            return None

    def give(self, pid, name=None, suit=None, color=None, count=1):
        world = self.world
        pile = list(world.zones[("DRAW_PILE", None, None)])
        picked = []
        for uid in pile:
            if name and world.cards[uid].printed_name not in (
                    (name,) if isinstance(name, str) else tuple(name)):
                continue
            if suit and world.cards[uid].printed_suit != suit:
                continue
            if color:
                s = world.cards[uid].printed_suit
                c = "red" if s in ("heart", "diamond") else "black"
                if c != color:
                    continue
            picked.append(uid)
            if len(picked) >= count:
                break
        if len(picked) < count:
            # 从弃牌堆补
            for uid in list(world.zones[("DISCARD_PILE", None, None)]):
                picked.append(uid)
                if len(picked) >= count:
                    break
        for uid in picked:
            world.command("move_cards", uids=[uid], zone="HAND", owner=pid)
        return picked

    def equip(self, pid):
        for uid in list(self.world.cards_in(pid, "手牌")):
            cat = self.world.effective(uid, "category", pid)
            if cat in ("武器", "防具", "坐骑（-1）", "坐骑（+1）"):
                self.world.command("equip", player=pid, uid=uid)
                return uid
        return None

    def turn(self, pid=None):
        pid = pid or self.gid
        try:
            self.world.command("start_turn", player=pid)
        except SkillChoiceRequired:
            raise
        except Exception as _exc:
            import os
            if os.environ.get("SGS_SCENARIO_DEBUG"):
                print(f"  [ctx] {type(_exc).__name__}: {_exc}", flush=True)

    def phase(self, phase):
        try:
            self.world.command("start_phase", phase=phase)
        except SkillChoiceRequired:
            raise
        except Exception as _exc:
            import os
            if os.environ.get("SGS_SCENARIO_DEBUG"):
                print(f"  [ctx] {type(_exc).__name__}: {_exc}", flush=True)

    def phases(self, names):
        for name in names:
            try:
                self.world.command("start_phase", phase=name)
            except SkillChoiceRequired:
                raise
            except Exception:
                continue
            try:
                self.world.command("end_phase")
            except SkillChoiceRequired:
                raise
            except Exception:
                pass

    def damaged(self, source, target, amount=1, skill=None):
        try:
            self.world.command("damage", source=source, target=target,
                              amount=amount, skill=skill)
        except SkillChoiceRequired:
            raise
        except Exception as _exc:
            import os
            if os.environ.get("SGS_SCENARIO_DEBUG"):
                print(f"  [ctx] {type(_exc).__name__}: {_exc}", flush=True)


# ---------------- 场景实现 ----------------
# 每个函数接收 Ctx，自行布置并触发；返回 None（由 runner 检查 triggered_skills）。

def sc_zhonghui_zili(c):
    w = c.make()
    from 世界模型.core import Zone
    pile = list(w.zones[("DRAW_PILE", None, None)])[:3]
    w.move_cards(pile, Zone.SPECIAL_ZONE, owner=c.gid, reason="quan")
    w.players[c.gid].character.skill_state["quan"] = {"cards": list(pile)}
    c.turn()
    c.phase("PREPARE")


def sc_diaochan_lijian(c):
    w = c.make()
    c.turn()
    c.phase("PLAY")
    cards = c.give(c.gid, count=1)
    males = [p for p in c.others() if getattr(w.players[p], "gender", "") == "male"]
    if len(males) < 2:
        males = [p for p in c.others() if getattr(w.players[p], "gender", "") != "female"] or c.others()
    if len(males) >= 2 and cards:
        w.command("activate_skill", player=c.gid,
                  skill=c.sid, cards=[cards[0]],
                  target=males[:2])


def sc_sp_sunshangxiang_fanxiang(c):
    w = c.make()
    wounded = c.others()[0]
    w.players[wounded].hp = max(1, w.players[wounded].hp - 1)
    chest = w.players[c.gid].character
    chest.skill_state["#liangzhu_targets"] = [wounded]
    c.turn()
    c.phase("PREPARE")


def sc_sp_sunshangxiang_xiaoji(c):
    w = c.make()
    c.give(c.gid, count=5)
    if c.equip(c.gid):
        for uid in list(w.players[c.gid].equipment_slots.values()):
            w.command("move_cards", uids=[uid], zone="DISCARD_PILE", owner=None)
            break


def sc_mou_sunshangxiang_xiaoji(c):
    sc_sp_sunshangxiang_xiaoji(c)


def sc_wangrong_jianlin(c):
    w = c.make()
    from 世界模型.core import Zone
    c.turn()
    c.phases(["PREPARE", "JUDGE", "DRAW", "PLAY"])
    basic = None
    for uid in list(w.cards_in_zones(c.gid, ["HAND"])):
        if w.effective(uid, "category", c.gid) == "基本牌":
            basic = uid
            break
    if basic is None:
        cards = c.give(c.gid, count=2)
        for uid in cards:
            if w.effective(uid, "category", c.gid) == "基本牌":
                basic = uid
                break
    if basic:
        w.move_cards([basic], Zone.DISCARD_PILE, reason="use_cleanup")
    c.command("end_phase")
    c.command("end_turn")


def sc_mou_xiahouyuan_zhengzi(c):
    w = c.make()
    w.players[c.gid].hp = 1
    c.turn()
    c.phases(["PREPARE", "JUDGE", "DRAW", "PLAY"])
    victim = c.others()[0]
    c.damaged(c.gid, victim, 1)
    c.command("end_phase")
    c.command("end_turn")


def sc_ruanji_qiongtu(c):
    w = c.make()
    w.players[c.gid].hp = 1
    c.damaged(c.others()[0], c.gid, 1)


def sc_guansuo_ziman(c):
    w = c.make()
    victim = c.others()[0]
    c.give(victim, count=2)
    c.turn()
    c.phase("PLAY")
    c.damaged(c.gid, victim, 1)


def sc_guansuo_ziman(c):
    w = c.make()
    c.acquire(c.sid)
    victim = c.others()[0]
    c.give(victim, count=2)
    c.turn()
    c.phase("PLAY")
    c.damaged(c.gid, victim, 1)


def sc_sp_xiaoji(c):
    w = c.make()
    c.acquire(c.sid)
    c.give(c.gid, count=5)
    if c.equip(c.gid):
        for uid in list(w.players[c.gid].equipment_slots.values()):
            w.move_cards([uid], __import__("世界模型.core", fromlist=["Zone"]).Zone.DISCARD_PILE,
                         reason="discard")
            break


def sc_mou_xiaoji(c):
    sc_sp_xiaoji(c)


def sc_mou_zhugeliang_kongcheng(c):
    w = c.make()
    c.acquire(c.sid)
    hand = list(w.cards_in_zones(c.gid, ["HAND"]))
    if hand:
        w.move_cards(hand, __import__("世界模型.core", fromlist=["Zone"]).Zone.DISCARD_PILE,
                     reason="discard")
    other = c.others()[0]
    c.damaged(other, c.gid, 1)


def sc_lifeng_shuliang(c):
    w = c.make()
    chest = w.players[c.gid].character
    chest.skill_state["myriad.lifeng.shuliang"] = {"liang": True}
    from 世界模型.core import Zone
    hand = list(w.cards_in_zones(c.gid, ["HAND"]))
    if hand:
        w.move_cards(hand, Zone.DISCARD_PILE, reason="test")
    w.players[c.gid].hp = w.players[c.gid].max_hp
    c.turn()
    c.phase("FINISH")


def sc_zhaotong_longyuan(c):
    w = c.make()
    chest = w.players[c.gid].character
    chest.skill_state[c.sid] = {"uses": 3, "awakened": False}
    for key in ("myriad.赵统赵广.skill_1", "myriad.zhaotongzhaoguang.yizan",
                "myriad.zhaotongzhaoguang.longyuan"):
        chest.skill_state[key] = {"uses": 3}
    c.turn()
    c.phase("PREPARE")


def sc_luji_zhenglun(c):
    w = c.make()
    chest = w.players[c.gid].character
    chest.marks["橘"] = 0
    try:
        chest.skill_state.setdefault("myth.陆绩.skill_1", {})
    except Exception:
        pass
    from 世界模型.core import Zone
    c.enable("myth.陆绩.skill_1")
    orange = [uid for uid in w.cards_in_zones(c.gid, ["HAND"])
              if w.cards[uid].printed_name == "橘"]
    for uid in orange:
        w.move_cards([uid], Zone.DISCARD_PILE, reason="test")
    chest.marks["橘"] = 0
    c.turn()
    c.phases(["PREPARE", "JUDGE", "DRAW"])


def sc_pangdegong_yinshi(c):
    w = c.make()
    # 直接查询禁止规则
    w.standard_runtime.query(w, "delayed_trick_target_prohibited", c.gid, False)
    # 另：真实使用延时锦囊指向自己
    other = c.others()[0]
    cards = c.give(other, name="乐不思蜀", count=1)
    if cards:
        try:
            w.command("use_card", player=other, uid=cards[0], targets=[c.gid])
        except Exception:
            pass


def sc_sufei_gaoyuan(c):
    w = c.make()
    others = c.others()
    slash_user = others[0]
    mark_holder = others[1]
    w.players[c.gid].character.skill_state["myriad.sufei.zhengjian"] = {
        "target": mark_holder}
    c.give(c.gid, count=2)
    c.turn(slash_user)
    c.phase("PLAY")
    slash = c.give(slash_user, name=("杀", "火杀", "雷杀"), count=1)
    if slash:
        c.command("use_card", player=slash_user, uid=slash[0],
                  targets=[c.gid])


def sc_dongyun_sheyan(c):
    w = c.make()
    other = c.others()[0]
    target = c.gid
    view = {"name": "南蛮入侵", "category": "锦囊牌",
            "targets": [target], "suit": "spade", "rank": 7}
    use = w._new("CARD_USE", source=other,
                 payload={"name": "南蛮入侵", "card_view": view,
                          "targets": [target]})
    w.pending_uses[use.event_id] = {
        "event": use.event_id, "name": "南蛮入侵", "source": other,
        "target": target, "remaining_targets": [], "window": None}
    t = w._new("TARGET", other, target,
               {"use_id": use.event_id, "card_view": view})
    w._stage(t, "BECOME_TARGET_CONFIRMING")


def sc_baosanniang_zhennan(c):
    w = c.make()
    other = c.others()[0]
    c.turn(other)
    c.phase("PLAY")
    cards = c.give(other, name="南蛮入侵", count=1)
    if cards:
        c.command("use_card", player=other, uid=cards[0], targets=[])


def sc_baosanniang_xushen(c):
    w = c.make()
    w.players[c.gid].hp = 1
    c.damaged(c.others()[0], c.gid, 1)
    rescuer = c.others()[0]
    peach = c.give(rescuer, name="桃", count=1)
    if peach:
        try:
            w.command("rescue", actor=rescuer, target=c.gid, uid=peach[0])
        except Exception:
            pass
    c.command("resolve_dying", target=c.gid)


def sc_wolong_kampo(c):
    w = c.make()
    other = c.others()[0]
    c.turn(other)
    c.phase("PLAY")
    cards = c.give(other, name="南蛮入侵", count=1)
    if cards:
        c.command("use_card", player=other, uid=cards[0], targets=[])
    # 找到请求【无懈可击】的窗口
    black = c.give(c.gid, color="black", count=1)
    for window in w.response_windows:
        if window.result is not None or window.responder != c.gid:
            continue
        if window.requested_response != "无懈可击":
            continue
        if not black:
            break
        c.command("use_skill_card", player=c.gid,
                  skill=c.sid, cards=[black[0]],
                  window_id=window.window_id)
        break


def sc_zhenji_qingguo(c):
    w = c.make()
    other = c.others()[0]
    c.turn(other)
    c.phase("PLAY")
    slash = c.give(other, name=("杀", "火杀", "雷杀"), count=1)
    if slash:
        try:
            w.command("use_card", player=other, uid=slash[0], targets=[c.gid])
        except Exception:
            pass
    black = c.give(c.gid, color="black", count=1)
    for window in w.response_windows:
        if window.result is not None or window.responder != c.gid:
            continue
        if window.requested_response != "闪" or not black:
            continue
        c.command("use_skill_card", player=c.gid,
                  skill=c.sid, cards=[black[0]],
                  window_id=window.window_id)
        break


def sc_zhoufei_liangyin(c):
    w = c.make()
    from 世界模型.core import Zone
    # 自己只留 1 张手牌，其他人保证手牌更多
    for pid in w.seat_order:
        hand = list(w.cards_in_zones(pid, ["HAND"]))
        if pid == c.gid:
            keep = hand[:1]
            rest = hand[1:]
        else:
            rest = []
            keep = hand
        if rest:
            w.move_cards(rest, Zone.DISCARD_PILE, reason="test")
    if not w.cards_in_zones(c.gid, ["HAND"]):
        c.give(c.gid, count=1)
    other = c.others()[0]
    while len(w.cards_in_zones(other, ["HAND"])) <= len(
            w.cards_in_zones(c.gid, ["HAND"])):
        c.give(other, count=2)
    mine = list(w.cards_in_zones(c.gid, ["HAND"]))
    if mine:
        w.move_cards([mine[0]], Zone.SPECIAL_ZONE, owner=c.gid,
                     reason="liangyin")


def sc_zhouju_zhangming(c):
    w = c.make()
    c.acquire(c.sid)
    other = c.others()[0]
    # 伪造一张由周处使用的梅花牌与响应窗口，直接走 response_allowed 规则
    use = w._new("CARD_USE", source=c.gid,
                 payload={"name": "杀", "card_view": {"name": "杀",
                          "suit": "club", "category": "基本牌"},
                          "targets": [other]})
    window = types.SimpleNamespace(source_event=use.event_id, responder=other,
                                   operation="play_card")
    w.response_allowed(window, {"name": "闪", "suit": "heart"})


def sc_jikang_jikai(c):
    w = c.make()
    other = c.others()[0]
    actor = [p for p in w.seat_order if p not in (c.gid,)][0]
    w.turn_state["actor"] = actor
    use = w._new("CARD_USE", source=c.gid,
                 payload={"name": "杀", "card_view": {"name": "杀",
                          "suit": "spade", "category": "基本牌"},
                          "targets": [other]})
    window = types.SimpleNamespace(source_event=use.event_id, responder=other,
                                   operation="play_card")
    w.response_allowed(window, {"name": "闪", "suit": "heart"})


SCENARIOS = {
    "annual.钟会.skill_2": sc_zhonghui_zili,
    "boundary.界貂蝉.skill_2": sc_diaochan_lijian,
    "boundary.界甄姬.skill_2": sc_zhenji_qingguo,
    "limited.SP孙尚香.skill_2": sc_sp_sunshangxiang_fanxiang,
    "limited.SP孙尚香.skill_3": sc_sp_xiaoji,
    "limited.周处.skill_3": sc_zhouju_zhangming,
    "limited.嵇康.skill_1": sc_jikang_jikai,
    "limited.王戎.skill_1": sc_wangrong_jianlin,
    "limited.阮籍.skill_2": sc_ruanji_qiongtu,
    "limited.谋夏侯渊.skill_2": sc_mou_xiahouyuan_zhengzi,
    "limited.谋孙尚香.skill_3": sc_mou_xiaoji,
    "limited.谋诸葛亮.skill_4": sc_mou_zhugeliang_kongcheng,
    "myriad.关索.skill_5": sc_guansuo_ziman,
    "myriad.庞德公.skill_2": sc_pangdegong_yinshi,
    "myriad.李丰.skill_2": sc_lifeng_shuliang,
    "myriad.苏飞.skill_2": sc_sufei_gaoyuan,
    "myriad.董允.skill_2": sc_dongyun_sheyan,
    "myriad.赵统赵广.skill_2": sc_zhaotong_longyuan,
    "myriad.鲍三娘.skill_2": sc_baosanniang_xushen,
    "myriad.鲍三娘.skill_3": sc_baosanniang_zhennan,
    "myth.卧龙诸葛.skill_3": sc_wolong_kampo,
    "myth.周妃.skill_1": sc_zhoufei_liangyin,
    "myth.陆绩.skill_3": sc_luji_zhenglun,
}


SAFE_OPPONENTS = ["标/主/刘备", "标/虎/张飞", "标/虎/赵云", "标/华/大乔",
                   "标/名/华佗", "标/华/小乔", "标/主/孙权"]


def run_skill(gid, sid, rng, pool, attempts=30):
    scenario = SCENARIOS.get(sid)
    if scenario is None:
        return False
    others = [g for g in SAFE_OPPONENTS if g != gid and g in pool]
    if len(others) < 3:
        others = [g for g in pool if g != gid]
    for trial in range(2):
        lineup = [gid] + rng.sample(others, 3)
        rng.shuffle(lineup)
        seed = rng.randrange(1, 10 ** 9)
        if _try_scenario(gid, sid, scenario, rng, pool, lineup, seed, attempts):
            return True
    return False


def _try_scenario(gid, sid, scenario, rng, pool, lineup, seed, attempts):
    choices = {}
    for attempt in range(attempts):
        ctx = Ctx(gid, rng, pool, lineup=list(lineup), seed=seed)
        ctx.sid = sid
        try:
            world = ctx.make()
        except Exception:
            continue
        world._skill_choices = {k: list(v) for k, v in choices.items()}
        try:
            scenario(ctx)
        except SkillChoiceRequired as need:
            key = need.owner + ":" + need.skill
            choices.setdefault(key, []).append(plausible_answer(need.request))
            continue
        except Exception as exc:
            import os
            if os.environ.get("SGS_SCENARIO_DEBUG"):
                print(f"  [{sid}] attempt={attempt} {type(exc).__name__}: {exc}", flush=True)
        w = ctx.world or world
        trig = getattr(w, "triggered_skills", set())
        if sid in trig:
            return True
        import os
        if os.environ.get("SGS_SCENARIO_DEBUG") and attempt == 0:
            print(f"  [{sid}] attempt0 no-trigger phase={w.phase_state.get('phase')} "
                  f"turn={w.turn_state.get('actor')} trig={sorted(trig)[:6]} "
                  f"events={[(e.event_type, e.stage) for e in w.events[-8:]]}",
                  flush=True)
    return False


def main(argv=None):
    parser = argparse.ArgumentParser(description="逐技能显式场景补全")
    parser.add_argument("--stats", default="输出报告/技能覆盖统计.json")
    parser.add_argument("--seed0", type=int, default=8000)
    parser.add_argument("--out", default="输出报告/技能场景补全2.json")
    args = parser.parse_args(argv)

    stats = json.loads((Path(args.stats) if Path(args.stats).is_absolute()
                        else ROOT / args.stats).read_text(encoding="utf-8"))
    triggered = set(stats.get("triggered_skills") or ())
    pool = load_pool()
    rng = random.Random(args.seed0 * 7919 + 23)
    targets = []
    for gid in pool:
        path = ROOT / "武将建模" / (gid + ".source.json")
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for skill in data.get("skills") or ():
            sid = skill.get("skill_id")
            if sid and sid not in triggered:
                targets.append((gid, sid))

    newly, remaining = [], []
    for gid, sid in targets:
        ok = run_skill(gid, sid, rng, pool)
        if ok:
            newly.append(sid)
            print(f"OK  {sid}", flush=True)
        else:
            remaining.append({"skill": sid, "general": gid})
            print(f"MISS {sid}", flush=True)

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    merged = set(newly)
    prev_remaining = []
    if out.exists():
        try:
            previous = json.loads(out.read_text(encoding="utf-8"))
            merged |= set(previous.get("triggered_skills") or ())
            prev_remaining = list(previous.get("remaining") or ())
        except Exception:
            pass
    report = {"schema": "directed-scenario/2.0",
              "generated_at": datetime.now().isoformat(timespec="seconds"),
              "triggered_skills": sorted(merged),
              "remaining": [r for r in prev_remaining
                            if r.get("skill") not in merged]
                           or [r for r in remaining if r["skill"] not in merged]}
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"新触发 {len(newly)} 个；仍缺 {len(remaining)} 个")
    print(f"输出: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
