"""影子对局（shadow match）原型：以 ltk 模拟世界为准 + 识别事实动态校正。

读一局实机录制：
  - `observations.jsonl`：逐帧识别观察（state_sync 可观察状态 / turn_context / 我方手牌 / board）
  - `逐条日志.txt`：识别侧已产出的事件日志（阶段/回合/出牌/响应/装备/伤害/摸牌/判定/阵亡）

做：
  1) 按识别到的四座武将建 ltk 2v2 模拟局（模拟器内部有完整牌，但对外只暴露“已知牌 + 未知槽数量”）；
  2) 按时间顺序：识别事实 → set_state(patch) 校正 / confirmed_play 喂公开出牌 → ltk 自行结算；
  3) 模拟器日志（ltk 房间广播 GameLog/Animate）导出为结构化事件：发动者、技能名、费用、目标、
     结果（战报 type/arg），并标注 SIM/CONFIRMED/CORRECTED；
  4) 每个识别状态帧与模拟状态逐字段对比（HP/手牌数/装备/判定/回合/阶段），统计校正前漂移与
     校正后一致率；输出“无法唯一落位”的隐藏信息条目（不猜）。

输出：`ltk引擎/reports/shadow_match_<会话>.md`（+ 同名 .json 原始统计）
用法：python -X utf8 ltk引擎/shadow_match.py [--session 230219|234122|all] [--max-events N]
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import traceback
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ltk引擎.client import LtkOracleClient, LtkError  # noqa: E402

RECORDS = ROOT / "对局记录"
REPORTS = ROOT / "ltk引擎" / "reports"
MAPPING = ROOT / "脚本" / "freekill_probe" / "out" / "general_pool_mapping.json"

BASE_PACKAGES = ["gamemode", "utility", "shzl"]
SUIT_SYMBOL = {"♠": "spade", "♥": "heart", "♣": "club", "♦": "diamond"}
RANK_TEXT = {"A": 1, "J": 11, "Q": 12, "K": 13}
SUIT_NUM = {"spade": 1, "club": 2, "heart": 3, "diamond": 4}
SEAT_OF_POS = None  # 由 own_seat_number 动态推导

GOLDEN_DECK = ROOT / "卡牌数据" / "golden_2v2.json"
RESPONSE_REQUESTS = {"AskForResponseCard"}
REDIRECT_SKILLS = {"流离", "天香", "铁索连环"}


def load_golden_deck():
    """卡牌数据/golden_2v2.json → ltk new_match 的牌堆规格 [{name,suit,number}]（160 张）。"""
    if not GOLDEN_DECK.exists():
        return None
    try:
        data = json.loads(GOLDEN_DECK.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    deck = []
    for c in data.get("copies") or []:
        name = c.get("printed_name")
        suit = c.get("printed_suit")
        rank = c.get("printed_rank")
        if name and suit and rank:
            deck.append({"name": name, "suit": suit, "number": int(rank)})
    return deck or None


DEFAULT_SESSIONS = {
    "230219": "实机识屏_20261127_230219",   # 4号位·界典韦（强袭）
    "234122": "实机识屏_20261127_234122",   # 3号位·神关羽 / 黄月英 / 周瑜 / 陆逊
}


# ----------------------------------------------------------------------------- utils
def parse_card_face(text: str):
    """'杀♦6' / '无懈可击♥A' / '火攻♦Q' → {'name','suit','number'}；失败返回 None。"""
    if not text:
        return None
    m = re.match(r"^(.*?)([♠♥♣♦])(A|2|3|4|5|6|7|8|9|10|J|Q|K)$", text.strip())
    if not m:
        return None
    name, sym, rank = m.group(1), m.group(2), m.group(3)
    number = RANK_TEXT.get(rank) or int(rank)
    return {"name": name, "suit": SUIT_SYMBOL[sym], "number": number}


def parse_clock(text: str):
    m = re.match(r"^(\d{1,2}):(\d{2}):(\d{2})$", text.strip())
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def parse_iso_utc(s: str):
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def norm_suit(v):
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        if v in SUIT_NUM:
            return SUIT_NUM[v]
        if v.isdigit():
            return int(v)
    return None


INTERNAL_SKILL_IDS = {
    # FreeKill standard/aux_skills_dir 与 utility/aux_skills 的内部 UI/规则技能（不是武将技能）
    "discard_skill", "choose_cards_skill", "choose_players_skill", "choose_players_to_move_card_in_board",
    "distribution_select_skill", "ex__choose_skill", "game_rule", "max_cards_skill",
    "reveal_prohibited", "reveal_skill", "spin_skill", "uncompulsory_invalidity",
    "userealcard_skill", "virtual_viewas", "add_and_cancel_target", "choose_cards_mutlipat_skill",
    "connected_cards_rule", "global_slash_targetmod", "premeditate_rule", "realcard_viewas",
    "ren_pile_trigger", "use_card_recorder", "this_turn_discarded_recorder", "zhengsu_recorder",
}
INTERNAL_SKILL_ZH = {"弃牌", "选牌", "选择角色", "选将", "游戏规则", "摸牌规则", "添加目标", "取消目标", "视为牌"}


def classify_skill(skill_id, skill_zh, info):
    """把模拟器技能事件分成 general(武将技) / card_skill(牌/装备技) / ui_skill(内部 UI) / unknown。"""
    sid = (skill_id or "").lstrip("#")
    owned = {sk.get("id") for sk in (info or {}).get("skills") or []}
    if (skill_id or "").startswith("#"):
        return "card_skill"
    if sid in owned:
        return "general"
    if sid in INTERNAL_SKILL_IDS or (skill_zh or "") in INTERNAL_SKILL_ZH:
        return "ui_skill"
    return "unknown_skill"


def same_face(a, b):
    if not a or not b:
        return False
    if a.get("name") != b.get("name"):
        return False
    if a.get("number") and b.get("number") and a["number"] != b["number"]:
        return False
    if a.get("suit") and b.get("suit") and a["suit"] != b["suit"]:
        return False
    return True


def infer_missing_targets(events):
    """识别日志的“使用【X】（目标待确认）”没有目标：用后续 伤害/失去手牌/判定区 事件反推唯一目标。"""
    stats = {"missing_before": 0, "inferred": 0, "ambiguous": 0, "still_missing": 0,
             "by_kind": Counter()}
    for i, ev in enumerate(events):
        if ev.kind != "use_card" or not ev.card or not ev.seat or ev.target_seat:
            continue
        stats["missing_before"] += 1
        cands = {}
        for nxt in events[i + 1:i + 10]:
            if ev.clock is not None and nxt.clock is not None and nxt.clock - ev.clock > 15:
                break
            if nxt.target_seat != ev.seat or not same_face(nxt.target_card, ev.card):
                continue
            if nxt.kind == "damage":
                cands.setdefault(nxt.seat, "damage")
            elif nxt.kind == "lose_hand":
                cands.setdefault(nxt.seat, "lose_hand")
            elif nxt.kind == "judge_zone":
                cands.setdefault(nxt.seat, "judge_zone")
        name = (ev.card or {}).get("name")
        if len(cands) == 1:
            target, src = next(iter(cands.items()))
            ev.target_seat = target
            ev.target_source = f"inferred_from_{src}"
            stats["inferred"] += 1
            stats["by_kind"][src] += 1
        elif len(cands) > 1:
            ev.ambiguous_targets = sorted(cands)
            stats["ambiguous"] += 1
            stats["still_missing"] += 1
        elif name in SELF_TARGET_CARDS:
            ev.target_seat = ev.seat
            ev.target_source = "self_default"
            stats["inferred"] += 1
            stats["by_kind"]["self_default"] += 1
        elif name in ALL_TARGET_CARDS:
            ev.target_source = "all_targets"
            stats["inferred"] += 1
            stats["by_kind"]["all_targets"] += 1
        else:
            stats["still_missing"] += 1
    for ev in events:
        name = (ev.card or {}).get("name")
        ev.feedable = bool(ev.kind in PLAYABLE_USES and ev.card and ev.seat
                           and (ev.kind != "use_card" or ev.target_seat is not None
                                or name in ALL_TARGET_CARDS))
    return stats


# ------------------------------------------------------------------- 识别事件解析
class RecEvent:
    __slots__ = ("seq", "clock", "time", "round", "phase", "kind", "seat", "general",
                 "card", "target_seat", "target_general", "count", "damage", "nature", "text", "raw", "feedable",
                 "target_card", "target_source", "ambiguous_targets", "merged",
                 "rec_seat", "rec_target_seat", "skill", "cost_cards", "target_original",
                 "redirect_skill", "engine_modelled")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    def __repr__(self):
        return f"<RecEvent {self.kind} seat={self.seat} card={self.card} t={self.time}>"


def parse_recognized_lines(lines, start_seq=0, prev_clock=0):
    """把逐条日志的文本行解析成识别事件（live tail 与整局回放共用）。

    start_seq / prev_clock 用于 live 模式下逐行增量解析：序号连续、时间单调钳制。
    返回 (events, prev_clock)。
    """
    events = []
    prev_clock = prev_clock or 0
    for i, line in enumerate(lines):
        m = re.match(r"^(\d{1,2}:\d{2}:\d{2})\s+\[([^\]]*)\]\s+(.*)$", line)
        if not m:
            continue
        clock = parse_clock(m.group(1))
        bracket = m.group(2)
        body = m.group(3).strip()
        # 日志里偶发 23:xx（应为 15:xx）的时间异常：按出现顺序钳制，保证单调
        if clock is None or clock < prev_clock:
            clock = prev_clock + 1
        prev_clock = clock
        phase_m = re.search(r"·([^·\]]+阶段|出牌阶段|判定阶段|摸牌阶段|弃牌阶段|结束阶段|准备阶段)", bracket)
        phase_txt = phase_m.group(1) if phase_m else bracket
        round_m = re.match(r"^第(\d+)轮", bracket)
        rnd = int(round_m.group(1)) if round_m else None
        ev = RecEvent(seq=start_seq + i, clock=clock, time=None, round=rnd, phase=phase_txt, kind="other",
                      seat=None, general=None, card=None, target_seat=None, target_general=None,
                      count=None, damage=None, nature=None, text=body, raw=line)
        seat_m = re.match(r"^(\d)号位(?:·([^\s（(]+))?", body)
        if body == "游戏开始":
            ev.kind = "game_start"
        elif "忽略疑似重复实体牌" in body:
            ev.kind = "ignored_duplicate"
        elif re.search(r"的回合开始", body) and seat_m:
            ev.kind, ev.seat, ev.general = "turn_start", int(seat_m.group(1)), seat_m.group(2)
        elif body.startswith("技能【") and "目标从" in body:
            rm = re.match(r"^技能【([^】]+)】将【([^】]+)】目标从\s*(\d)号位(?:·([^\s（(]+))?"
                          r"\s*转移给\s*(\d)号位(?:·([^\s（(]+))?[（(]弃置\s*([^）)]+)[）)]", body)
            if rm and rm.group(1) in REDIRECT_SKILLS:
                ev.kind, ev.skill = "redirect", rm.group(1)
                ev.card = parse_card_face(rm.group(2))
                ev.target_original = int(rm.group(3))
                ev.target_seat = int(rm.group(5))
                ev.target_general = rm.group(6)
                cost = parse_card_face(rm.group(7).strip())
                # 硬约束：费用必须非空且已确认（‘?’/未识别 不生成 REDIRECT）
                if ev.card and cost and cost.get("name") and cost.get("name") not in ("?", "未识别"):
                    ev.cost_cards = [cost]
                    ev.target_source = "RECOGNITION_REDIRECT"
                    ev.redirect_skill = rm.group(1)
                else:
                    ev.kind, ev.skill = "other", None
        elif seat_m and "发动技能【" in body:
            sm0 = re.search(r"发动技能【([^】]+)】", body)
            ev.kind, ev.seat, ev.general = "skill_candidate", int(seat_m.group(1)), seat_m.group(2)
            ev.skill = sm0.group(1) if sm0 else None
        elif body.startswith("技能【") and "选择中的牌：" in body:
            sm = re.match(r"^技能【([^】]+)】选择中的牌：([^（(]+)", body)
            if sm:
                ev.kind, ev.skill = "skill_cost", sm.group(1)
                ev.card = parse_card_face(sm.group(2).strip())
        elif body.startswith("更正："):
            rest = body[3:].strip()
            mu = re.match(r"^(\d)号位(?:·([^\s（(]+))?\s*对\s*(\d)号位(?:·([^\s（(]+))?\s*使用【([^】]+)】", rest)
            mr = re.match(r"^(\d)号位(?:·([^\s（(]+))?\s*展示【([^】]+)】响应\s*(\d)号位(?:·([^\s（(]+))?\s*的【([^】]+)】", rest)
            if mu:
                ev.kind = "correction_use"
                ev.seat = int(mu.group(1))
                ev.general = mu.group(2)
                ev.target_seat = int(mu.group(3))
                ev.target_general = mu.group(4)
                ev.card = parse_card_face(mu.group(5))
            elif mr:
                ev.kind = "correction_respond"
                ev.seat = int(mr.group(1))
                ev.general = mr.group(2)
                ev.card = parse_card_face(mr.group(3))
                ev.target_seat = int(mr.group(4))
                ev.target_general = mr.group(5)
                ev.target_card = parse_card_face(mr.group(6))
        elif seat_m and " 装备【" in body:
            cm = re.search(r"装备【([^】]+)】", body)
            ev.kind, ev.seat, ev.general = "equip", int(seat_m.group(1)), seat_m.group(2)
            ev.card = parse_card_face(cm.group(1)) if cm else None
        elif seat_m and " 使用【" in body:
            cm = re.search(r"使用【([^】]+)】", body)
            tm = re.search(r"对\s*(\d)号位(?:·([^\s（(]+))?\s*使用", body)
            ev.kind, ev.seat, ev.general = "use_card", int(seat_m.group(1)), seat_m.group(2)
            ev.card = parse_card_face(cm.group(1)) if cm else None
            if tm:
                ev.target_seat, ev.target_general = int(tm.group(1)), tm.group(2)
        elif seat_m and "打出【" in body and "响应" in body:
            cm = re.search(r"打出【([^】]+)】", body)
            rm = re.search(r"响应\s*(\d)号位(?:·([^\s（(]+))?", body)
            ev.kind, ev.seat, ev.general = "respond", int(seat_m.group(1)), seat_m.group(2)
            ev.card = parse_card_face(cm.group(1)) if cm else None
            if rm:
                ev.target_seat, ev.target_general = int(rm.group(1)), rm.group(2)
            tm = re.search(r"的【([^】]+)】", body)
            ev.target_card = parse_card_face(tm.group(1)) if tm else None
        elif seat_m and "受到" in body:
            dm = re.search(r"受到(\d+)点(雷电|火焰)?伤害", body)
            fm = re.search(r"来自\s*(\d)号位(?:·([^\s（(]+))?", body)
            ev.kind, ev.seat = "damage", int(seat_m.group(1))
            ev.general = seat_m.group(2)
            ev.damage = int(dm.group(1)) if dm else None
            ev.nature = dm.group(2) if dm else None
            if fm:
                ev.target_seat, ev.target_general = int(fm.group(1)), fm.group(2)
            tm = re.search(r"的【([^】]+)】", body)
            ev.target_card = parse_card_face(tm.group(1)) if tm else None
        elif seat_m and "回复" in body and "体力" in body:
            hm = re.search(r"回复(\d+)点体力", body)
            ev.kind, ev.seat, ev.general = "heal", int(seat_m.group(1)), seat_m.group(2)
            ev.count = int(hm.group(1)) if hm else None
        elif seat_m and "摸了" in body:
            dm = re.search(r"摸了(\d+)张牌", body)
            ev.kind, ev.seat, ev.general = "draw", int(seat_m.group(1)), seat_m.group(2)
            ev.count = int(dm.group(1)) if dm else None
        elif seat_m and "弃置【" in body:
            cm = re.search(r"弃置【([^】]+)】", body)
            ev.kind, ev.seat, ev.general = "discard", int(seat_m.group(1)), seat_m.group(2)
            ev.card = parse_card_face(cm.group(1)) if cm else None
        elif seat_m and "阵亡" in body:
            ev.kind, ev.seat, ev.general = "death", int(seat_m.group(1)), seat_m.group(2)
        elif seat_m and "失去" in body and "手牌" in body:
            lm = re.search(r"失去(\d+)张手牌", body)
            ev.kind, ev.seat, ev.general = "lose_hand", int(seat_m.group(1)), seat_m.group(2)
            ev.count = int(lm.group(1)) if lm else None
            tm = re.search(r"的【([^】]+)】", body)
            ev.target_card = parse_card_face(tm.group(1)) if tm else None
            fm = re.search(r"（(\d)号位", body)
            if fm:
                ev.target_seat = int(fm.group(1))
        elif seat_m and "获得" in body:
            gm = re.search(r"获得(\d+)张牌", body)
            ev.kind, ev.seat, ev.general = "gain", int(seat_m.group(1)), seat_m.group(2)
            ev.count = int(gm.group(1)) if gm else None
        elif "判定" in body and "→" in body:
            cm = re.search(r"→\s*(\S+)$", body)
            ev.kind = "judge"
            ev.card = parse_card_face(cm.group(1)) if cm else None
        elif seat_m and "判定区出现【" in body:
            cm = re.search(r"判定区出现【([^】]+)】", body)
            ev.kind, ev.seat, ev.general = "judge_zone", int(seat_m.group(1)), seat_m.group(2)
            ev.card = parse_card_face(cm.group(1)) if cm else None
            tm = re.search(r"推断：(\d)号位", body)
            if tm:
                ev.target_seat = int(tm.group(1))
        elif seat_m and re.match(r"^\d号位\s*·", body) and "阶段" in body:
            ev.kind, ev.seat, ev.general = "phase", int(seat_m.group(1)), seat_m.group(2)
        elif seat_m:
            ev.kind, ev.seat, ev.general = "other_seat", int(seat_m.group(1)), seat_m.group(2)
        events.append(ev)
    # 合成“技能转移”事件：更正后的最终目标 + 之前出现过的技能/费用行
    # 只保留识别规范转移行（技能白名单 + 费用已确认 + 牌面可解析）；
    # 不用“技能提示+选牌+更正”拼凑 redirect（历史版本曾误把国色等普通更正配成转移）。
    out = []
    last_uses = {}
    for ev in events:
        if ev.kind == "use_card" and ev.card:
            last_uses[face_key(ev.card)] = ev
        if ev.kind == "redirect":
            if not ev.seat and ev.card:
                base = last_uses.get(face_key(ev.card))
                if base:
                    ev.seat, ev.general = base.seat, base.general
            # 牌面必须与同名牌使用事件匹配；匹配不到则丢弃 redirect
            if ev.card and ev.cost_cards and face_key(ev.card) in last_uses:
                out.append(ev)
            continue
        if ev.kind in ("skill_invoke", "skill_cost"):
            continue  # 仅作参考，不再据此合成 REDIRECT
        out.append(ev)
    events = out
    # 标注可直接喂给模拟器的“带目标出牌”
    for ev in events:
        if ev.kind == "use_card":
            ev.feedable = bool(ev.card and ev.target_seat and ev.seat)
        else:
            ev.feedable = False
    return events, prev_clock


def parse_recognized_log(session_dir: Path):
    """读整局 逐条日志.txt → (事件列表, 原始文本行)。"""
    raw = (session_dir / "逐条日志.txt").read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gb18030", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    events, _ = parse_recognized_lines(lines)
    # 标注可直接喂给模拟器的“带目标出牌”
    for ev in events:
        if ev.kind == "use_card":
            ev.feedable = bool(ev.card and ev.target_seat and ev.seat)
        else:
            ev.feedable = False
    return events, lines


# --------------------------------------------------------------------- 观察帧解析
def parse_observations(session_dir: Path, log_seat_general: dict):
    """流式扫 observations.jsonl，抽取：座次-武将映射、状态帧（anchor）、我方已知手牌。"""
    obs_path = session_dir / "observations.jsonl"
    frames = []
    world_to_seat = {}
    seat_template = {}
    own_seat_number = None
    own_hand_samples = []
    identity_frames = 0
    with obs_path.open(encoding="utf-8") as f:
        for idx, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue
            t = parse_iso_utc(o.get("observed_at") or "")
            ws = o.get("world_session") or {}
            if ws.get("own_seat_number"):
                own_seat_number = ws["own_seat_number"]
            identity = ws.get("identity") or {}
            seat_map = ws.get("seat_map") or {}
            if identity and seat_map:
                identity_frames += 1
                for world_p, info in identity.items():
                    label = seat_map.get(world_p)
                    m = re.match(r"P(\d+)$", label or "")
                    if not m:
                        continue
                    seat = int(m.group(1))
                    world_to_seat[world_p] = seat
                    if info.get("template_id"):
                        seat_template[seat] = info["template_id"]
            if o.get("own_seat") and own_seat_number is None:
                v = o["own_seat"]
                m = re.match(r"P(\d+)$", v) if isinstance(v, str) else None
                if m:
                    own_seat_number = int(m.group(1))
                elif isinstance(v, int):
                    own_seat_number = v
                elif isinstance(v, str) and v.isdigit():
                    own_seat_number = int(v)
            ss = o.get("state_sync") or {}
            observ = ss.get("observable_state") or {}
            players = observ.get("players") or {}
            stage = o.get("stage")
            tc = o.get("turn_context") or {}
            # 我方手牌（识别确认的牌面）
            if stage in ("MULLIGAN", "PLAY", "DISCARD_SELECTION") and o.get("hand"):
                faces = []
                complete = bool(o.get("hand_complete"))
                for c in o["hand"]:
                    if c.get("name") and c.get("status", "").startswith("RECOG"):
                        faces.append({"name": c["name"], "suit": norm_suit(c.get("suit")),
                                      "number": c.get("rank") or c.get("number")})
                if faces:
                    own_hand_samples.append({"frame": idx, "time": t, "stage": stage,
                                             "faces": faces, "complete": complete})
            if not players:
                continue
            # 通过 general_id 末段中文名对齐到座次（seat_general 由识别日志给出，最可靠）
            name_to_seat = {}
            for seat, gname in log_seat_general.items():
                name_to_seat.setdefault(gname, seat)
            frame_players = {}
            for world_p, p in players.items():
                seat = world_to_seat.get(world_p)
                gid = p.get("general_id") or ""
                gname = gid.split("/")[-1] if gid else None
                if seat is None and gname:
                    seat = name_to_seat.get(gname)
                if seat is None:
                    continue
                equip = []
                for e in p.get("equipment") or []:
                    equip.append({"name": e.get("name"), "suit": norm_suit(e.get("suit")),
                                  "number": e.get("rank") or e.get("number"), "slot": e.get("slot")})
                judge = []
                for e in p.get("judge_zone") or []:
                    judge.append({"name": e.get("name"), "suit": norm_suit(e.get("suit")),
                                  "number": e.get("rank") or e.get("number")})
                frame_players[seat] = {
                    "general": gname or gid or None,
                    "hp": p.get("hp"), "max_hp": p.get("max_hp"), "hp_known": p.get("hp_known"),
                    "hand_count": p.get("hand_count"),
                    "alive": (None if "alive" in (p.get("unknown_fields") or []) else p.get("alive", True)),
                    "equipment": equip, "judge": judge,
                    "unknown_fields": p.get("unknown_fields") or [],
                }
            if len(frame_players) < 2:
                continue
            frames.append({
                "frame": idx, "time": t, "stage": stage, "stage_zh": o.get("stage_zh"),
                "players": frame_players, "turn_context": tc,
                "own_hand_count_badge": o.get("own_hand_count_badge"),
                "own_max_hp": o.get("own_max_hp"),
            })
    return {
        "frames": frames,
        "world_to_seat": world_to_seat,
        "seat_template": seat_template,
        "own_seat_number": own_seat_number,
        "own_hand_samples": own_hand_samples,
        "identity_frames": identity_frames,
    }


def merge_correction_lines(events):
    """逐条日志的“更正：X 对 Y 使用【card】/ 展示【card】响应…”→ 回填缺目标事件或合成为事件。

    rec-analyst 实测合并后目标可喂率 50%→94.5%；这里按 演员+牌面+时间窗（顺序邻近）匹配。
    """
    out, pending = [], []
    merged = 0
    synth = 0
    for ev in events:
        if ev.kind == "use_card" and ev.card and not ev.target_seat:
            pending.append(ev)
            out.append(ev)
            continue
        if ev.kind == "correction_use" and ev.card:
            hit = None
            for cand in reversed(pending):
                if cand.seat == ev.seat and same_face(cand.card, ev.card):
                    hit = cand
                    break
                if ev.clock is not None and cand.clock is not None and ev.clock - cand.clock > 45:
                    break
            if hit:
                hit.target_seat = ev.target_seat
                hit.target_general = ev.target_general
                hit.target_source = "correction_line"
                hit.merged = True
                pending.remove(hit)
                merged += 1
            else:
                synth_ev = RecEvent(seq=ev.seq, clock=ev.clock, time=ev.time, round=ev.round,
                                    phase=ev.phase, kind="use_card", seat=ev.seat, general=ev.general,
                                    card=ev.card, target_seat=ev.target_seat, target_general=ev.target_general,
                                    count=None, damage=None, nature=None, text=ev.text, raw=ev.raw,
                                    feedable=True, target_card=None, target_source="correction_line",
                                    ambiguous_targets=None)
                out.append(synth_ev)
                synth += 1
            continue
        if ev.kind == "correction_respond":
            # 响应更正：把“响应谁/响应什么牌”补到最近一条响应事件上（叙事用）
            for cand in reversed(out):
                if cand.kind == "respond" and cand.seat == ev.seat:
                    cand.target_seat = ev.target_seat
                    cand.target_card = ev.target_card
                    cand.target_source = "correction_line"
                    break
            merged += 1
            continue
        out.append(ev)
    return out, {"merged": merged, "synthesized": synth}


def derive_seat_general(events, obs_info):
    """座次→武将中文名：优先识别日志，其次 world_session.identity 模板末段。"""
    seat_general = {}
    for ev in events:
        if ev.seat and ev.general and ev.seat not in seat_general:
            g = ev.general
            if g and not g.startswith("（"):
                seat_general[int(ev.seat)] = g
    for seat, tmpl in (obs_info.get("seat_template") or {}).items():
        if seat not in seat_general and tmpl:
            seat_general[seat] = tmpl.split("/")[-1]
    return seat_general


# ------------------------------------------------------------------ 武将映射/加载
def load_mapping():
    data = json.loads(MAPPING.read_text(encoding="utf8"))
    by_template, by_name = {}, defaultdict(list)
    for row in data.get("fk_pool") or []:
        tid = row.get("our_template_id")
        name = row.get("our_name")
        fk_pkg = row.get("fk_package") or ""
        repo = row.get("repo") or ""
        ext = fk_pkg.split("/")[0] if (fk_pkg and repo == "FreeKill扩展") else None
        item = {"fk_id": row.get("fk_id"), "fk_name": row.get("fk_name"), "ext": ext,
                "fk_package": fk_pkg, "template": tid, "our_name": name}
        if tid:
            by_template.setdefault(tid, item)
        if name:
            by_name[name].append(item)
    return by_template, by_name


def resolve_generals(seat_general, seat_template, by_template, by_name):
    """返回 (seat→{name,template,fk_id,ext,note}, 需要加载的扩展列表)。"""
    resolved, exts = {}, set()
    for seat in range(1, 5):
        name = seat_general.get(seat)
        tmpl = (seat_template or {}).get(seat)
        item = by_template.get(tmpl) if tmpl else None
        if not item and name:
            cands = by_name.get(name) or []
            # 优先已默认加载的核心/扩展包，其次任意
            def rank(c):
                return 0 if c["ext"] is None or c["ext"] in ("shzl", "gamemode", "utility") else 1
            cands = sorted(cands, key=rank)
            item = cands[0] if cands else None
        if item:
            resolved[seat] = {"name": name or item["our_name"], "template": tmpl, "fk_id": item["fk_id"],
                              "ext": item["ext"], "fk_name": item["fk_name"], "note": "mapping"}
            if item["ext"]:
                exts.add(item["ext"])
        else:
            resolved[seat] = {"name": name, "template": tmpl, "fk_id": None, "ext": None,
                              "fk_name": None, "note": "unresolved"}
    return resolved, sorted(exts)


def build_client(exts):
    packages = list(BASE_PACKAGES) + [e for e in exts if e not in BASE_PACKAGES]
    env = {"FK_PACKAGES": ",".join(packages)}
    return LtkOracleClient(extra_env=env), env["FK_PACKAGES"]


def verify_generals(client, resolved):
    """用 list_generals 校验 fk_id 是否已加载；缺失时按中文名回退并记录保真度损失。"""
    gens = {g["id"]: g for g in client.call("list_generals")["result"]["generals"]}
    name_map = defaultdict(list)
    for g in gens.values():
        name_map[g["name"]].append(g)
    for seat, info in resolved.items():
        if info["fk_id"] in gens:
            info["loaded"] = True
            info["skills"] = gens[info["fk_id"]]["skills"]
            continue
        fallback = None
        cands = name_map.get(info["name"] or "", [])
        if cands:
            cands = sorted(cands, key=lambda g: 0 if g["id"] in gens else 1)
            fallback = cands[0]
        if fallback:
            info["fk_id"] = fallback["id"]
            info["skills"] = fallback["skills"]
            info["loaded"] = True
            info["note"] = f"fallback_by_name(原 {info['fk_name']} 未加载)"
        else:
            info["loaded"] = False
            info["skills"] = []
            info["note"] = "未找到可加载武将"
    return gens


# ------------------------------------------------------------------------ 对局驱动
PLAYABLE_USES = {"use_card", "respond", "equip"}
# 允许/默认对自己使用的牌：识别缺目标时默认目标=自己（桃/酒/无中生有/铁索连环/闪电）
SELF_TARGET_CARDS = {"桃", "酒", "无中生有", "铁索连环", "闪电"}
# 不指定目标、对全体/按规则结算的牌：缺目标时按“无显式目标”处理仍可喂
ALL_TARGET_CARDS = {"南蛮入侵", "万箭齐发", "五谷丰登", "桃园结义", "无懈可击"}
# 响应牌：出现在 #UseCard 里且无目标时报“打出响应”而非“使用”
RESPONSE_CARD_NAMES = {"闪", "无懈可击"}


def face_key(card):
    if not card:
        return None
    suit = card.get("suit")
    return f"{card.get('name')}|{suit}|{card.get('number')}"


def equip_key(items):
    return tuple(sorted((e.get("name") or "") for e in (items or [])))


class ShadowRun:
    def __init__(self, client, session_name, resolved, events, obs, own_seat,
                 probe_skills=None, probe_seat=None):
        self.c = client
        self.session_name = session_name
        self.resolved = resolved
        self.events = events
        self.obs = obs
        self.own_seat = own_seat
        def anchor_ok(f):
            if not f.get("time"):
                return False
            known = sum(1 for p in (f.get("players") or {}).values() if p.get("hand_count") is not None)
            return known >= 2
        self.anchors = [f for f in obs["frames"] if anchor_ok(f)]
        self.anchors.sort(key=lambda f: f["time"])
        self.stat = {
            "confirmed_play_ok": 0, "confirmed_play_fallback": 0,
            "landed": Counter(), "events_observed": Counter(),
            "drift": Counter(), "drift_total": Counter(),
            "after": Counter(), "after_total": Counter(),
            "hand_before": Counter(), "hand_after": Counter(),
            "anchors": 0, "set_state_calls": 0, "anchor_errors": 0,
            "event_errors": 0, "advance_steps": 0,
            "event_notes": [], "skill_evidence": [],
            "engine_draw_calls": 0, "engine_draw_matched": 0, "engine_draw_mismatch": 0,
            "engine_draw_results": [],
        }
        # 回放模式同样需要这些状态（此前只在 LiveShadow 初始化，
        # 导致 replay 一遇到“出牌缺目标”就 AttributeError）。
        self.deferred_use = []
        self.correction_index = []
        self.mismatch_streak = 0
        self.last_rec_turn = None
        self.last_rec_phase = None
        self.subrequests = {}

    # -- 状态读取/比较 ------------------------------------------------------
    def observe(self):
        return self.c.observe(full=True)["state"]

    def observed_fields(self, anchor):
        """识别帧 → {seat: fields}（只保留识别给出的字段）。"""
        out = {}
        for seat, p in (anchor.get("players") or {}).items():
            seat = int(seat)
            out[seat] = {
                "hp": p.get("hp"), "max_hp": p.get("max_hp"),
                "hand_count": p.get("hand_count"), "alive": p.get("alive"),
                "equipment": equip_key(p.get("equipment")),
                "judge": equip_key(p.get("judge")),
            }
        return out

    def sim_fields(self, state):
        out = {}
        for p in state.get("players") or []:
            seat = int(p["seat"])
            out[seat] = {
                "hp": p.get("hp"), "max_hp": p.get("max_hp"),
                "hand_count": p.get("hand_count"), "alive": p.get("alive"),
                "equipment": equip_key(p.get("equipment")),
                "judge": equip_key(p.get("judge")),
            }
        return out

    def compare(self, observed, sim, tag):
        stat = self.stat
        for seat, want in observed.items():
            got = sim.get(seat) or {}
            for field, w in want.items():
                if w is None:
                    continue
                g = got.get(field)
                if isinstance(w, tuple):
                    ok = tuple(sorted(g or ())) == w
                elif isinstance(w, list):
                    ok = sorted(g or []) == sorted(w)
                elif isinstance(w, bool):
                    ok = bool(g) == w
                else:
                    ok = g == w
                stat[tag + "_total"][field] += 1
                if ok:
                    stat[tag][field] += 1
                if tag == "hand_before" and field == "hand_count":
                    pass

    def turn_phase(self, anchor):
        tc = anchor.get("turn_context") or {}
        turn_seat = None
        world_p = tc.get("current_turn_player")
        if world_p:
            turn_seat = self.obs["world_to_seat"].get(world_p)
        stage = anchor.get("stage") or ""
        phase = {"PLAY": "PLAY", "DISCARD_SELECTION": "DISCARD", "PROMOT": "PREPARE",
                 "MULLIGAN": None, "SKILL_PROMPT": "PLAY"}.get(stage)
        return turn_seat, phase

    def build_anchor_patch(self, anchor):
        observed = self.observed_fields(anchor)
        patch = {"evidence_frame": anchor["frame"], "players": {}, "equip": {}, "judge": {}}
        for seat, f in observed.items():
            entry = {}
            if f["hp"] is not None:
                entry["hp"] = f["hp"]
            if f["max_hp"] is not None:
                entry["max_hp"] = f["max_hp"]
            if f["alive"] is not None:
                entry["alive"] = f["alive"]
            if entry:
                patch["players"][str(seat)] = entry
            if f["hand_count"] is not None:
                patch.setdefault("hand_count", {})[str(seat)] = f["hand_count"]
            if f["equipment"] is not None:
                patch["equip"][str(seat)] = [{"name": n} for n in f["equipment"] if n]
            if f["judge"] is not None:
                patch["judge"][str(seat)] = [{"name": n} for n in f["judge"] if n]
        turn_seat, phase = self.turn_phase(anchor)
        if turn_seat:
            patch["turn"] = turn_seat
        if phase:
            patch["phase"] = phase
        return patch

    def apply_anchor(self, anchor, compare=True):
        stat = self.stat
        stat["anchors"] += 1
        observed = self.observed_fields(anchor)
        try:
            state = self.observe()
        except LtkError as exc:
            stat["anchor_errors"] += 1
            stat["event_notes"].append({"kind": "observe_failed", "frame": anchor["frame"], "error": str(exc)})
            return
        if compare:
            self.compare(observed, self.sim_fields(state), "drift")
            # 手牌数专项
            for seat, want in observed.items():
                if want["hand_count"] is None:
                    continue
                got = self.sim_fields(state).get(seat, {}).get("hand_count")
                stat["hand_before"]["total"] += 1
                if got == want["hand_count"]:
                    stat["hand_before"]["ok"] += 1
        patch = self.build_anchor_patch(anchor)
        if not any(k in patch for k in ("players", "hand_count", "equip", "judge", "turn", "phase")):
            return
        try:
            res = self.c.call("set_state", patch=patch)["result"]
            stat["set_state_calls"] += 1
        except LtkError as exc:
            stat["anchor_errors"] += 1
            stat["event_notes"].append({"kind": "set_state_failed", "frame": anchor["frame"], "error": str(exc)})
            return
        state2 = self.observe()
        if compare:
            self.compare(observed, self.sim_fields(state2), "after")
            for seat, want in observed.items():
                if want["hand_count"] is None:
                    continue
                got = self.sim_fields(state2).get(seat, {}).get("hand_count")
                stat["hand_after"]["total"] += 1
                if got == want["hand_count"]:
                    stat["hand_after"]["ok"] += 1
        return res

    # -- 推进 --------------------------------------------------------------
    def probe_pending(self):
        for seat in range(1, 5):
            try:
                la = self.c.legal_actions(seat=seat)
            except LtkError:
                continue
            if la.get("pending"):
                return seat, la
        return None, None

    def advance(self, prefer_seat=None, max_steps=8):
        """用 AI 推进模拟，直到 prefer_seat 出现待决策请求或达到步数上限。"""
        stat = self.stat
        for _ in range(max_steps):
            seat, la = self.probe_pending()
            if seat is None:
                return None, None
            if prefer_seat is None or seat == prefer_seat:
                return seat, la
            try:
                self.c.apply(seat=seat, action={"kind": "ai"})
                stat["advance_steps"] += 1
            except LtkError as exc:
                stat["event_errors"] += 1
                stat["event_notes"].append({"kind": "advance_failed", "seat": seat, "error": str(exc)})
                return None, None
        return None, None

    # -- 事件 --------------------------------------------------------------
    def process_event(self, ev):
        stat = self.stat
        stat["events_observed"][ev.kind] += 1
        if ev.kind == "turn_start" and ev.seat:
            self.safe_set_state({"evidence_frame": ev.seq, "turn": ev.seat})
        elif ev.kind == "phase" and ev.seat:
            phase = None
            for key in ("准备阶段", "判定阶段", "摸牌阶段", "出牌阶段", "弃牌阶段", "结束阶段"):
                if key in ev.phase or key in ev.text:
                    phase = {"准备阶段": "PREPARE", "判定阶段": "JUDGE", "摸牌阶段": "DRAW",
                             "出牌阶段": "PLAY", "弃牌阶段": "DISCARD", "结束阶段": "FINISH"}[key]
                    break
            if phase:
                self.safe_set_state({"evidence_frame": ev.seq, "turn": ev.seat, "phase": phase})
        elif ev.kind == "draw" and ev.seat and ev.count:
            # 识别“摸了 N 张”：改走引擎 draw 流程（fk.DrawNCards 触发 → room:drawCards），
            # 让摸牌类技能（周瑜英姿等）在模拟器里真正触发；引擎摸牌数与识别不一致时才回退手牌数校正
            base = 2 if ev.count >= 2 else ev.count
            try:
                res = self.c.call("engine_draw", seat=ev.seat, n=base, evidence_frame=ev.seq)["result"]
            except LtkError as exc:
                stat["engine_draw_calls"] += 1
                stat["engine_draw_mismatch"] += 1
                stat["event_notes"].append({"kind": "engine_draw_failed", "seat": ev.seat,
                                            "count": ev.count, "error": str(exc)})
                return
            stat["engine_draw_calls"] += 1
            rec = {"seat": ev.seat, "recognition_count": ev.count, "base": base,
                   "engine_n": res.get("engine_n"), "drew": res.get("drew"),
                   "matched": res.get("drew") == ev.count, "auto_answered": res.get("auto_answered"),
                   "frame": ev.seq}
            stat["engine_draw_results"].append(rec)
            if rec["matched"]:
                stat["engine_draw_matched"] += 1
            else:
                stat["engine_draw_mismatch"] += 1
                stat["event_notes"].append({"kind": "engine_draw_mismatch", **rec})
        elif ev.kind == "skill_candidate":
            self.stats["skill_candidate_skipped"] += 1
            return
        elif ev.kind == "redirect":
            self.stats["event_redirect"] += 1
            info = {"skill": ev.redirect_skill or ev.skill, "owner": ev.target_original,
                    "cost_cards": ev.cost_cards or []}
            reject = None
            if info["skill"] not in REDIRECT_SKILLS:
                reject = "skill_not_whitelisted"
            elif not ev.cost_cards or not (ev.cost_cards[0] or {}).get("name") \
                    or (ev.cost_cards[0] or {}).get("name") == "?":
                reject = "cost_unconfirmed"
            if reject:
                self.stats[f"redirect_rejected:{reject}"] += 1
                self.stats["redirect_rejected"] += 1
                return
            hit = None
            for d in reversed(self.deferred_use):
                base = d["ev"]
                if same_face(base.card, ev.card):
                    hit = d
                    break
            if hit:
                self.deferred_use.remove(hit)
                base = hit["ev"]
            else:
                base = RecEvent(seq=ev.seq, clock=ev.clock, time=ev.time, round=ev.round,
                                phase=ev.phase, kind="use_card", seat=ev.seat, general=ev.general,
                                card=ev.card, target_seat=None, target_general=None, count=None,
                                damage=None, nature=None, text=ev.text, raw=ev.raw, feedable=True,
                                target_card=None, target_source="RECOGNITION_REDIRECT",
                                ambiguous_targets=None, rec_seat=getattr(ev, "rec_seat", None))
            base.target_seat = ev.target_seat
            base.rec_target_seat = self._disp_seat(ev.target_seat) if ev.target_seat else None
            if self._try_redirect(base, info):
                self.consumed_redirects.add((getattr(base, "rec_seat", base.seat),
                                             face_key(base.card), base.rec_target_seat))
        elif ev.kind == "damage" and ev.seat:
            lr = getattr(self, "last_redirect", None)
            if lr:
                lr["left"] = lr.get("left", 40) - 1
                if lr["left"] <= 0:
                    lr = None
                    self.last_redirect = None
            if lr and lr.get("final_rec") == self._disp_seat(ev.seat):
                nature = ev.nature or "普通"
                self._write_narrative(
                    f"{self.current_clock_str} [SIM] 结算（识别确认）：{self._disp(ev.seat)} 受到{ev.damage or '?'}点"
                    f"{nature}伤害（来自 {self._disp(lr.get('actor'))} 的【{(lr.get('card') or {}).get('name')}】；"
                    f"ENGINE_MODELLED=false；证据帧={ev.seq}）")
                self.stats["redirect_result_lines"] += 1
                self.last_redirect = None
        elif ev.kind == "death" and ev.seat:
            self.safe_set_state({"evidence_frame": ev.seq,
                                 "players": {str(ev.seat): {"hp": 0, "alive": False}}})
        elif ev.kind == "correction_use":
            self.stats["event_correction_use"] += 1
            self._try_deferred_correction(ev)
        elif ev.kind == "correction_respond":
            self.stats["event_correction_respond"] += 1
            self.pending_respond = {"seat": ev.seat, "source": ev.target_seat,
                                    "card": (ev.target_card or {}).get("name")}
            self.stats["correction_merged"] += 1
        elif ev.kind in PLAYABLE_USES and ev.seat and ev.card:
            if ev.kind == "use_card" and not ev.target_seat \
                    and (ev.card or {}).get("name") not in SELF_TARGET_CARDS \
                    and (ev.card or {}).get("name") not in ALL_TARGET_CARDS:
                self.deferred_use.append({"ev": ev, "line": self.line_seq, "at": time.monotonic()})
                return
            self.feed_play(ev)

    def safe_set_state(self, patch):
        try:
            self.c.call("set_state", patch=patch)
            self.stat["set_state_calls"] += 1
        except LtkError as exc:
            self.stat["anchor_errors"] += 1
            self.stat["event_notes"].append({"kind": "set_state_failed", "error": str(exc), "patch": patch})
        except Exception as exc:  # noqa: BLE001
            self.stat["anchor_errors"] += 1
            self.stat["event_notes"].append({"kind": "set_state_failed", "error": str(exc)})

    def feed_play(self, ev):
        stat = self.stat
        if ev.kind == "use_card" and not ev.target_seat:
            stat["event_notes"].append({"kind": "use_without_target", "seat": ev.seat,
                                        "card": face_key(ev.card), "frame": ev.seq})
            return
        seat, la = self.advance(prefer_seat=ev.seat, max_steps=14)
        if seat != ev.seat or not la:
            stat["event_notes"].append({"kind": "no_boundary_for_recorded_play", "seat": ev.seat,
                                        "card": face_key(ev.card), "frame": ev.seq})
            return
        if la.get("command") not in ("PlayCard", "AskForUseCard"):
            # 非出牌请求：先用 AI 消化，再尝试一次
            try:
                self.c.apply(seat=seat, action={"kind": "ai"})
                stat["advance_steps"] += 1
            except LtkError:
                pass
            seat2, la2 = self.advance(prefer_seat=ev.seat, max_steps=4)
            if seat2 != ev.seat or not la2 or la2.get("command") not in ("PlayCard", "AskForUseCard"):
                stat["event_notes"].append({"kind": "request_not_play", "seat": ev.seat,
                                            "command": (la2 or {}).get("command"), "frame": ev.seq})
                return
            la = la2
        targets = [ev.target_seat] if ev.target_seat else []
        try:
            res = self.c.call("confirmed_play", seat=ev.seat, card=ev.card, targets=targets,
                              evidence_frame=ev.seq)["result"]
        except LtkError as exc:
            stat["event_errors"] += 1
            stat["event_notes"].append({"kind": "confirmed_play_error", "seat": ev.seat,
                                        "card": face_key(ev.card), "error": str(exc)})
            return
        if res.get("ok"):
            stat["confirmed_play_ok"] += 1
            stat["landed"][res.get("landed") or "?"] += 1
        else:
            stat["confirmed_play_fallback"] += 1
            stat["event_notes"].append({"kind": "confirmed_play_rejected", "seat": ev.seat,
                                        "card": face_key(ev.card), "error": res.get("error"),
                                        "command": res.get("command"), "frame": ev.seq})
            # 退回 AI 决策，保持模拟推进
            try:
                self.c.apply(seat=ev.seat, action={"kind": "ai"})
                stat["advance_steps"] += 1
            except LtkError:
                pass

    # -- 主循环 ------------------------------------------------------------
    def run(self):
        stat = self.stat
        # 开局：识别武将顺序建局 + 首个 anchor 校正 + reveal 我方已知手牌
        gen_ids = [self.resolved[s]["fk_id"] for s in range(1, 5)]
        nm = self.c.new_match(seed=1, generals=gen_ids)
        stat["new_match"] = {k: nm.get(k) for k in ("ok", "phase", "boundary", "hand_counts")}
        stat["generals_actual"] = [{k: g.get(k) for k in ("seat", "general", "general_name", "hp", "max_hp")}
                                   for g in (nm.get("generals") or [])]
        imp = self.c.import_full_state({
            "generals_by_seat": {str(s): gen_ids[s - 1] for s in range(1, 5)},
            "hp_by_seat": {},
        })
        stat["import"] = {"ok": imp.get("ok"), "diffs": imp.get("diffs"), "patches": imp.get("patches")}
        # 我方已知手牌（首个完整识别帧）
        if self.own_seat and self.obs.get("own_hand_samples"):
            sample = next((s for s in self.obs["own_hand_samples"] if s.get("complete")), self.obs["own_hand_samples"][0])
            self.safe_set_state({"evidence_frame": sample["frame"],
                                 "reveal": {str(self.own_seat): sample["faces"]}})
            stat["own_hand_revealed"] = len(sample["faces"])
        if self.anchors:
            self.apply_anchor(self.anchors[0], compare=False)
        # 事件循环：识别事件按时间顺序，事件前套用最近 anchor 校正
        ai = 0
        for ev in self.events:
            # 事件绝对时间：以会话日期 + 日志当天秒数（UTC+8）→ UTC epoch；失败则按顺序处理 anchor
            if ev.time is None:
                ev.time = 0
            while ai + 1 < len(self.anchors) and self.anchors[ai + 1]["time"] <= (ev.time or 0):
                ai += 1
                self.apply_anchor(self.anchors[ai])
            self.process_event(ev)
        # 末尾：应用剩余关键 anchor（每 3 帧抽样，控制耗时）
        for k in range(ai + 1, len(self.anchors), 3):
            self.apply_anchor(self.anchors[k])
        if self.anchors:
            self.apply_anchor(self.anchors[-1])
        stat["events_total"] = len(self.events)
        return stat


# ------------------------------------------------------------------- 会话装配
def session_epoch_base(session_dir: Path):
    """用会话目录名里的时间戳作为日志时区的基准日期（日志时间为 UTC+8）。"""
    m = re.search(r"_(\d{8})_(\d{6})$", session_dir.name)
    if not m:
        return None
    dt = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    return dt


def build_session(session_key: str, session_name: str, max_events=None):
    session_dir = RECORDS / session_name
    by_template, by_name = load_mapping()
    events, raw_lines = parse_recognized_log(session_dir)
    log_seat_general = {}
    for ev in events:
        if ev.seat and ev.general and ev.seat not in log_seat_general:
            log_seat_general[int(ev.seat)] = ev.general
    events, correction_merge = merge_correction_lines(events)
    target_inference = infer_missing_targets(events)
    obs_info = parse_observations(session_dir, log_seat_general)
    seat_general = derive_seat_general(events, obs_info)
    resolved, exts = resolve_generals(seat_general, obs_info.get("seat_template"), by_template, by_name)
    client, packages = build_client(exts)
    gens = verify_generals(client, resolved)
    own_seat = obs_info.get("own_seat_number")
    if not own_seat and obs_info.get("world_to_seat"):
        own_seat = sorted(obs_info["world_to_seat"].values())[-1]  # 兜底：仅用于排序展示
    # 给识别事件补绝对时间（UTC epoch）
    base = session_epoch_base(session_dir)
    if base:
        tz = timezone(timedelta(hours=8))
        for ev in events:
            ev.time = (base.replace(tzinfo=tz) + timedelta(seconds=ev.clock or 0)).timestamp()
    if max_events:
        events = events[:max_events]
    meta = {
        "key": session_key, "session_name": session_name, "dir": str(session_dir),
        "seat_general": seat_general, "resolved": resolved, "extensions": exts,
        "fk_packages_env": packages, "own_seat": own_seat,
        "anchors": len(obs_info["frames"]), "events": len(events),
        "identity_frames": obs_info.get("identity_frames"),
        "own_hand_samples": len(obs_info.get("own_hand_samples") or []),
        "fk_general_count": len(gens),
        "log_lines": len(raw_lines),
        "skill_lines_in_recording": sum(1 for ln in raw_lines if any(k in ln for k in ("技能", "发动"))),
        "duplicate_ignored": sum(1 for e in events if e.kind == "ignored_duplicate"),
        "target_inference": dict(target_inference, by_kind=dict(target_inference["by_kind"])),
        "correction_merge": correction_merge,
    }
    return client, events, obs_info, meta


def _card_name(card):
    if isinstance(card, dict):
        return card.get("name")
    if isinstance(card, list):
        for x in card:
            if isinstance(x, dict) and x.get("name"):
                return x.get("name")
    return None


def _card_brief(card):
    if isinstance(card, dict):
        return card
    if isinstance(card, list):
        for x in card:
            if isinstance(x, dict) and x.get("name"):
                return x
    return {}


def _fmt_clock(sec):
    if sec is None:
        return "??:??:??"
    return f"{int(sec)//3600%24:02d}:{int(sec)//60%60:02d}:{int(sec)%60:02d}"


def _pid_seat(pid, pid_to_seat):
    if pid is None:
        return "?"
    return pid_to_seat.get(pid, pid)


def _effect_text(effects, pid_to_seat):
    out = []
    for e in effects or []:
        t = e.get("type")
        if t in ("#Damage", "#DamageWithNoFrom"):
            victim = _pid_seat(e.get("from"), pid_to_seat)
            srcs = e.get("to") or []
            src = ",".join(f"{_pid_seat(x, pid_to_seat)}号位" for x in srcs) or "无来源"
            nature = {"normal_damage": "普通", "fire_damage": "火焰", "thunder_damage": "雷电",
                      "ice_damage": "冰"}.get(e.get("arg2") or "", e.get("arg2") or "")
            out.append(f"{victim}号位受到{e.get('arg')}点{nature}伤害(来源 {src})")
        elif t in ("#LoseHP", "#LoseHp"):
            out.append(f"{_pid_seat(e.get('from'), pid_to_seat)}号位失去{e.get('arg')}点体力")
        elif t in ("#HealHP", "#RecoverHp"):
            out.append(f"{_pid_seat(e.get('from'), pid_to_seat)}号位回复{e.get('arg')}点体力")
        elif t in ("#EnterDying", "#KillPlayer", "#KillPlayerWithNoKiller"):
            out.append(f"{_pid_seat(e.get('from') or e.get('to'), pid_to_seat)}号位濒死/阵亡")
    return "；".join(out)


def _cost_text(cost, pid_to_seat):
    out = []
    for c in cost or []:
        t = c.get("type")
        if t in ("#LoseHP", "#LoseHp", "#LoseMaxHp", "#LoseMaxHP"):
            out.append(f"失去{c.get('arg')}点体力")
        elif t in ("#DiscardCard", "#DiscardCards"):
            out.append("弃置牌")
        else:
            out.append(str(t))
    return "、".join(out)


def format_skill_line(rec, pid_to_seat=None):
    pid_to_seat = pid_to_seat or {}
    cost = _cost_text(rec.get("cost") or rec.get("cost_window") or [], pid_to_seat) or "—"
    result = _effect_text(rec.get("effects_window") or [], pid_to_seat) or "—"
    return (f"[frame {rec['frame']}][SIM][{rec['skill_class']}] {rec['seat']}号位·{rec['general']} "
            f"发动【{rec['skill_zh']}】 费用={cost} 目标={rec['targets_seat'] or '—'} 结果={result} "
            f"skill={rec['skill']} 归属={rec['attribution']}")


def analyze_events(client, run_stat, resolved, seat_general, events=None):
    """导出模拟事件：技能分类/归属、费用目标结果、实时中文日志流、校正统计。"""
    ev = client.call("export_events", since=0)["result"]
    state = client.observe(full=True)["state"]
    pid_to_seat = {}
    for row in state.get("seat_order") or []:
        pid_to_seat[row["player_id"]] = row["seat"]
    clock_of = {e.seq: e.clock for e in (events or [])}
    skills, simlog, correction_log, confirmed_plays = [], [], [], []
    kinds = Counter()
    for e in ev.get("events") or []:
        kinds[e.get("kind")] += 1
        frame = e.get("evidence_frame")
        seat = pid_to_seat.get(e.get("from") or e.get("player_id"))
        general = seat_general.get(seat) if seat else None
        info = resolved.get(seat or 0) or {}
        if e.get("kind") == "skill":
            skill_class = classify_skill(e.get("skill"), e.get("skill_zh"), info)
            zh_names = {s.get("name") for s in info.get("skills") or []}
            owned = {s.get("id") for s in info.get("skills") or []}
            if skill_class == "general":
                attribution = "ok" if ((e.get("skill") or "").lstrip("#") in owned
                                       or e.get("skill_zh") in zh_names) else "mismatch"
            elif skill_class == "card_skill":
                attribution = "card_skill"
            elif skill_class == "ui_skill":
                attribution = "internal_ui"
            else:
                attribution = "unknown"
            rec = {
                "seq": e.get("seq"), "frame": frame, "seat": seat, "general": general,
                "skill": e.get("skill"), "skill_zh": e.get("skill_zh"), "skill_class": skill_class,
                "targets_seat": [pid_to_seat.get(t, t) for t in (e.get("targets") or [])],
                "cost": e.get("cost") or [], "cost_window": e.get("cost_window") or [],
                "effects_window": e.get("effects_window") or [],
                "attribution": attribution, "source": e.get("source"),
            }
            skills.append(rec)
        elif e.get("kind") == "confirmed_play":
            card = _card_name(e.get("card"))
            confirmed_plays.append({"seq": e.get("seq"), "frame": frame, "seat": seat, "general": general,
                                    "card": card, "targets": e.get("targets"),
                                    "placement": e.get("placement")})
    for c in ev.get("corrections") or []:
        correction_log.append(c)
    pending = ev.get("pending") or []
    raw_skill_count = len(skills)
    # 同一次结算里 ltk 可能对同一技能广播多条（分阶段触发）；按 (frame,发动者,技能,目标) 去重
    dedup, seen = [], {}
    for rec in skills:
        key = (rec["frame"], rec["seat"], rec["skill"])
        if key in seen:
            kept = seen[key]
            for t in rec["targets_seat"] or []:
                if t not in (kept["targets_seat"] or []):
                    kept["targets_seat"] = list(kept["targets_seat"] or []) + [t]
            for cst in rec.get("cost_window") or []:
                kept.setdefault("cost_window", []).append(cst)
            for eff in rec.get("effects_window") or []:
                kept.setdefault("effects_window", []).append(eff)
            continue
        seen[key] = rec
        dedup.append(rec)
    skills = dedup
    # 只把武将技能算入“技能事件/归属统计”；内部 UI 技能与牌技能单列
    general_skills = [r for r in skills if r["skill_class"] == "general"]
    card_skills = [r for r in skills if r["skill_class"] == "card_skill"]
    ui_skills = [r for r in skills if r["skill_class"] == "ui_skill"]
    unknown_skills = [r for r in skills if r["skill_class"] == "unknown_skill"]
    for r in general_skills + card_skills:
        simlog.append(format_skill_line(r, pid_to_seat))
    attribution_cnt = Counter(r["attribution"] for r in general_skills)
    skill_counter = Counter((r["seat"], r["general"], r["skill_zh"] or r["skill"]) for r in general_skills)
    ui_counter = Counter((r["seat"], r["general"], r["skill_zh"] or r["skill"]) for r in ui_skills)
    # 实时日志流样例（归一化中文）
    live_log = []
    timeline = []
    for r in general_skills + card_skills:
        timeline.append((r.get("seq") or 0, "skill", r))
    for r in confirmed_plays:
        timeline.append((r.get("seq") or 0, "confirmed", r))
    # 默认叙事版不写 set_state 校正行（--verbose 时才在 live 日志里显示）
    def _time_key(item):
        t, kind, r = item
        clock = clock_of.get(r.get("frame")) or clock_of.get(t)
        return (0, clock) if clock is not None else (1, t if isinstance(t, (int, float)) else 0)

    timeline.sort(key=_time_key)
    for t, kind, r in timeline:
        clock = clock_of.get(r.get("frame")) or clock_of.get(t) or None
        ts = _fmt_clock(clock) if clock is not None else f"frame={r.get('frame') or t}"
        if kind == "skill":
            cost = _cost_text(r.get("cost_window") or [], pid_to_seat) or "—"
            result = _effect_text(r.get("effects_window") or [], pid_to_seat) or "—"
            live_log.append(f"{ts} [SIM] {r['seat']}号位·{r['general']} 发动【{r['skill_zh']}】"
                            f"（费用={cost}；目标={r['targets_seat'] or '—'}；结果={result}；证据帧={r['frame']}）")
        elif kind == "confirmed":
            live_log.append(f"{ts} [CONFIRMED] {r['seat']}号位·{r['general']} 出牌【{r['card']}】"
                            f"（目标={r['targets'] or '—'}；落位={r['placement']}；证据帧={r['frame']}）")
        else:
            before, after = r.get("before"), r.get("after")
            live_log.append(f"{ts} [CORRECTED] set_state:{r.get('correction')} seat={r.get('seat')}"
                            f"（{json.dumps(before, ensure_ascii=False)} → {json.dumps(after, ensure_ascii=False)}；"
                            f"证据帧={r.get('evidence_frame')}）")
    feedable = sum(1 for e in (events or []) if getattr(e, "feedable", False))
    return {
        "event_kinds": dict(kinds),
        "feedable_events": feedable,
        "feed_ok": run_stat.get("confirmed_play_ok", 0),
        "correction_count": len(correction_log),
        "correction_by_type": dict(Counter(c.get("correction") for c in correction_log)),
        "pending_count": len(pending),
        "pending_by_type": dict(Counter(p.get("correction") for p in pending)),
        "pending_samples": pending[:12],
        "skills": skills,
        "general_skills": general_skills,
        "general_skill_count": len(general_skills),
        "card_skill_count": len(card_skills),
        "ui_skill_count": len(ui_skills),
        "ui_skill_counter": {f"{k[0]}号位·{k[1]} 的【{k[2]}】": v for k, v in ui_counter.items()},
        "unknown_skill_count": len(unknown_skills),
        "unknown_skills": [{"skill": r["skill"], "skill_zh": r["skill_zh"], "seat": r["seat"],
                            "general": r["general"]} for r in unknown_skills[:20]],
        "skill_counter": {f"{k[0]}号位·{k[1]} 的【{k[2]}】": v for k, v in skill_counter.items()},
        "skill_attribution": dict(attribution_cnt),
        "skill_raw_count": raw_skill_count,
        "simlog": simlog,
        "confirmed_plays": confirmed_plays,
        "live_log": live_log,
        "engine_draw": {
            "calls": run_stat.get("engine_draw_calls", 0),
            "matched": run_stat.get("engine_draw_matched", 0),
            "mismatch": run_stat.get("engine_draw_mismatch", 0),
            "results": run_stat.get("engine_draw_results", [])[:20],
        },
        "state_event_seq": ev.get("seq"),
    }


# ------------------------------------------------------------------- 技能证据关联
SKILL_EVIDENCE_RULES = [
    # (中文技能名, 判定识别事实是否暗示该技能：(seat, ev) -> bool)
    ("英姿", lambda seat, ev: ev.kind == "draw" and (ev.count or 0) >= 3),
    ("集智", lambda seat, ev: ev.kind == "use_card" and ev.card and ev.card.get("name") in
     ("无中生有", "过河拆桥", "顺手牵羊", "决斗", "南蛮入侵", "万箭齐发", "桃园结义", "五谷丰登", "无懈可击",
      "火攻", "铁索连环", "兵粮寸断", "乐不思蜀", "闪电")),
    ("裸衣", lambda seat, ev: ev.kind == "draw" and (ev.count or 0) >= 2),
    ("狂骨", lambda seat, ev: ev.kind == "damage" and ev.target_seat == seat),
    ("龙胆", lambda seat, ev: ev.kind == "respond" and ev.card and ev.card.get("name") in ("杀", "闪")),
    ("强袭", lambda seat, ev: ev.kind == "damage" and ev.target_seat == seat),
]


def correlate_skill_evidence(events, resolved, seat_general, skill_events):
    """识别事实里“可被技能解释”的观察 + 模拟器是否给出了对应技能归属。"""
    have = Counter((s["general"], s["skill_zh"]) for s in skill_events if s["attribution"] == "ok")
    out = []
    for seat, info in resolved.items():
        owned = {s.get("name") for s in info.get("skills") or []}
        gname = seat_general.get(seat) or info.get("name")
        for skill, rule in SKILL_EVIDENCE_RULES:
            if skill not in owned:
                continue
            hits = [ev for ev in events if ev.seat == seat and rule(seat, ev)]
            if hits:
                out.append({
                    "seat": seat, "general": gname, "skill": skill,
                    "recognition_hits": len(hits),
                    "sample": [{"kind": ev.kind, "text": ev.text[:80], "time": ev.clock} for ev in hits[:3]],
                    "sim_emitted": have.get((gname, skill), 0) > 0,
                })
    return out


# ------------------------------------------------------------------------- 报告
def pct(ok, total):
    return f"{ok}/{total} = {ok / total * 100:.1f}%" if total else "—"


def render_report(session_key, meta, run_stat, analysis, evidence, extra):
    lines = [
        f"# 影子对局报告：{meta['session_name']}",
        "",
        f"- 录制目录：`{meta['dir']}`",
        f"- 观察帧：{meta['anchors']}；识别事件行：{meta['events']}；识别日志总行：{meta['log_lines']}",
        "- 座次/武将（识别）：" + ("；".join(
            f"{s}号位·{g}" for s, g in sorted(meta["seat_general"].items())) or "—"),
        f"- ltk 载入扩展：`{meta['fk_packages_env']}`（已加载武将 {meta['fk_general_count']}）",
        f"- 模拟器武将解析：" + "；".join(
            f"{s}号位·{info['name']}→`{info.get('fk_id')}`({info.get('note')})"
            for s, info in sorted(meta["resolved"].items())),
        "",
        "## 1. 模拟器能否产出技能事件且归属正确",
        "",
        "识别日志里技能相关行：" + str(meta.get("skill_lines_in_recording", 0)) +
        "（识别侧看不到技能发动/归属，这就是本次要由模拟器补齐的部分）",
        "",
        f"- 模拟器共产出战报/动画事件：{json.dumps(analysis['event_kinds'], ensure_ascii=False)}",
        f"- **武将技能事件**：{analysis['general_skill_count']} 条"
        f"（原始广播 {analysis.get('skill_raw_count', len(analysis['skills']))} 条，同帧同技能去重后）；"
        f"归属判定：{json.dumps(analysis['skill_attribution'], ensure_ascii=False)}",
        f"- 牌/装备技能事件（单列）：{analysis['card_skill_count']} 条；"
        f"**内部 UI 技能已剔除**：{analysis['ui_skill_count']} 条；"
        f"未知技能：{analysis['unknown_skill_count']} 条",
    ]
    if analysis.get("ui_skill_counter"):
        lines.append("- 已剔除的内部 UI 技能（不计入武将技能/归属统计）：")
        for k, v in sorted(analysis["ui_skill_counter"].items(), key=lambda kv: -kv[1]):
            lines.append(f"  - {k} × {v}")
    if analysis.get("unknown_skills"):
        lines.append("- 未知归属技能（如实列出，不猜）：" +
                     json.dumps(analysis["unknown_skills"], ensure_ascii=False))
    if analysis["skill_counter"]:
        lines.append("- 技能事件计数（发动者·技能）：")
        for k, v in sorted(analysis["skill_counter"].items(), key=lambda kv: -kv[1]):
            lines.append(f"  - {k} × {v}")
    if analysis["skills"]:
        lines += ["", "技能事件样例（含发动者/技能/目标/费用/归属/证据帧）：", "```"]
        lines += analysis["simlog"][:60]
        lines += ["```"]
    # 识别事实可被技能解释、模拟器是否补上归属
    lines += ["", "### 识别事实 ↔ 模拟器技能归属关联", ""]
    if evidence:
        lines += ["| 座次 | 武将 | 识别事实暗示的技能 | 识别命中次数 | 模拟器是否产出 | 识别事实样例 |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for e in evidence:
            sample = "；".join(f"{s['kind']}:{s['text']}" for s in e["sample"]) or "—"
            lines.append(f"| {e['seat']} | {e['general']} | {e['skill']} | {e['recognition_hits']} | "
                         f"{'是' if e['sim_emitted'] else '否'} | {sample} |")
    else:
        lines.append("（无）")

    if analysis.get("skill_probe_scene"):
        lines += ["", "### 独立新局技能探针（验证“能产出该技能事件并归属正确”）", "```",
                  json.dumps(analysis["skill_probe_scene"], ensure_ascii=False, indent=1), "```"]
        lines += ["", "> 说明：这是回放之外的独立新局（AI 推进到目标座位出牌窗口后按 SkillButton 主动发动），"
                  "只用于验证 ltk 模拟器的事件产物与归属能力，不代表本次录像里玩家实际发动过该技能。"]

    # 一致率
    def rate(tag):
        total = sum(run_stat[tag + "_total"].values())
        ok = sum(run_stat[tag].values())
        return pct(ok, total)

    lines += [
        "",
        "## 2. 与识别事实的一致率（逐帧字段对比）",
        "",
        f"- anchor 帧数：{run_stat['anchors']}；set_state 调用：{run_stat['set_state_calls']}；"
        f"anchor/事件错误：{run_stat['anchor_errors']}/{run_stat['event_errors']}",
        f"- 校正前（纯模拟漂移）：{rate('drift')}",
        f"- 校正后（喂入识别事实）：{rate('after')}",
        f"- 手牌数专项：校正前 {pct(run_stat['hand_before']['ok'], run_stat['hand_before']['total'])}"
        f"；校正后 {pct(run_stat['hand_after']['ok'], run_stat['hand_after']['total'])}",
        "",
        "字段明细（校正后 / 校正前）：",
        "",
        "| 字段 | 校正后一致 | 校正前一致 |",
        "| --- | --- | --- |",
    ]
    for field in ("hp", "max_hp", "hand_count", "alive", "equipment", "judge"):
        a_ok, a_tot = run_stat["after"].get(field, 0), run_stat["after_total"].get(field, 0)
        d_ok, d_tot = run_stat["drift"].get(field, 0), run_stat["drift_total"].get(field, 0)
        lines.append(f"| {field} | {pct(a_ok, a_tot)} | {pct(d_ok, d_tot)} |")

    # 校正/落位统计
    lines += [
        "",
        "## 3. 校正次数与隐藏信息落位",
        "",
        f"- SIM_CORRECTION 条数：{analysis['correction_count']}；类型分布：{json.dumps(analysis['correction_by_type'], ensure_ascii=False)}",
        f"- 识别事件处理：{json.dumps(run_stat['events_observed'], ensure_ascii=False)}",
        f"- confirmed_play：成功 {run_stat['confirmed_play_ok']}，回退 {run_stat['confirmed_play_fallback']}；"
        f"落位方式：{json.dumps(dict(run_stat['landed']), ensure_ascii=False)}",
        f"- 识别出牌喂养：可喂（有牌面+目标）{analysis.get('feedable_events', 0)} 条，"
        f"成功进结算 {analysis.get('feed_ok', 0)} 条",
        f"- 摸牌引擎化：engine_draw {analysis['engine_draw']['calls']} 次，"
        f"与识别摸牌数一致 {analysis['engine_draw']['matched']} 次，"
        f"不一致回退 {analysis['engine_draw']['mismatch']} 次（明细见下）",
        f"- 识别日志缺目标反推：缺目标 {meta.get('target_inference', {}).get('missing_before', 0)} 条，"
        f"由后续 伤害/失去手牌/判定区 反推出唯一目标 {meta.get('target_inference', {}).get('inferred', 0)} 条"
        f"（{json.dumps(meta.get('target_inference', {}).get('by_kind', {}), ensure_ascii=False)}），"
        f"多义 {meta.get('target_inference', {}).get('ambiguous', 0)} 条，"
        f"仍缺 {meta.get('target_inference', {}).get('still_missing', 0)} 条（识别侧待补目标）",
        f"- 因隐藏信息无法唯一落位（保持未知/待确认）的条目：{analysis['pending_count']}"
        f"；类型：{json.dumps(analysis['pending_by_type'], ensure_ascii=False)}",
    ]
    if analysis["engine_draw"]["results"]:
        lines += ["", "engine_draw 明细（识别数 vs 引擎触发后摸牌数）：", "```",
                  json.dumps(analysis["engine_draw"]["results"], ensure_ascii=False, indent=1), "```"]
    if analysis["pending_samples"]:
        lines += ["", "待确认样例（不猜牌面）：", "```",
                  json.dumps(analysis["pending_samples"], ensure_ascii=False, indent=1), "```"]
    if run_stat["event_notes"]:
        note_kinds = Counter(n.get("kind") for n in run_stat["event_notes"])
        lines += ["", f"事件处理异常/回退（{len(run_stat['event_notes'])} 条，分类 {dict(note_kinds)}）：", "```",
                  json.dumps(run_stat["event_notes"][:20], ensure_ascii=False, indent=1), "```"]

    # 实时日志流样例（归一化中文）
    lines += [
        "",
        "## 4. 实时日志流样例（归一化中文：时间/来源/座位·武将/动作/费用/目标/结果/证据帧）",
        "",
        "```",
    ]
    live = analysis.get("live_log") or []
    lines += live[:60] if live else ["（本次运行未产生可展示的事件）"]
    lines += ["```"]

    # 结论
    lines += [
        "",
        "## 5. 结论：以模拟为准 + 识别校正的最小闭环",
        "",
        "- **能产出技能事件**：ltk 房间广播 `GameLog` 的 `#InvokeSkill/#InvokeSkillTo` 与 `Animate(InvokeSkill)` "
        "被拦截成结构化事件，带发动者(player_id→seat→武将)、技能中文名、目标、可推断费用、效果（伤害/失去体力）、"
        "证据帧；武将技能按武将技能表核对归属。内部 UI 技能（弃牌/选牌等）与牌技能已单列剔除，不混入武将技能统计。",
        "- **校正链路可用**：`set_state` 在任意识别帧覆盖 HP/手牌数/装备/判定/回合/阶段，校正后与识别事实的一致率见上；"
        "`confirmed_play` 把识别到的公开出牌先落位（精确牌面 / 识别补充 / 未知槽待确认）再交给 ltk 结算，"
        "对手手牌与牌堆顺序始终不伪造（未知槽只记数量）。",
        "- **还差什么**：①`confirmed_play` 只能在模拟器正好处于该座位的出牌请求时喂入，否则会因模拟推进节奏不同"
        "出现 `no_boundary_for_recorded_play`；闭环需要在“动作等待窗口”上做更细的对齐（识别侧事件→请求窗口的映射）。"
        "②识别日志的“目标待确认”出牌已用后续 伤害/失去手牌/判定区 反推唯一目标（见 §3），反推不出或多义的仍保持 PENDING、"
        "交回 AI/记录，不猜；这部分需要识别侧补目标。"
        "③识别不出手牌牌面（对手）时，技能/牌序推断只能靠模拟器内部牌序，需在报告中持续标记“模型推断”。"
        "④要反向驱动真实客户端还需动作→UI 点击映射（action_bridge），本原型未接。",
        "",
        "## 6. 原始数据",
        "",
        f"- 新局结果：`{json.dumps(run_stat.get('new_match'), ensure_ascii=False)}`",
        f"- 模拟器实际武将：`{json.dumps(run_stat.get('generals_actual'), ensure_ascii=False)}`",
        f"- 导入/补丁：`{json.dumps(run_stat.get('import'), ensure_ascii=False)[:600]}`",
    ]
    if extra:
        lines += ["", f"- 备注：{json.dumps(extra, ensure_ascii=False)}"]
    return "\n".join(lines) + "\n"


# ===================================================================== live 模式
LIVE_STAGE_PHASE = {"PLAY": "PLAY", "DISCARD_SELECTION": "DISCARD", "MULLIGAN": None,
                    "SKILL_PROMPT": "PLAY", "SELECT_GENERAL": None}

LIVE_LOG_NAME = "模拟引擎日志.txt"
LIVE_JSONL_NAME = "模拟引擎事件.jsonl"
LIVE_ERR_NAME = "模拟引擎错误.log"


def _now_hms():
    return datetime.now().strftime("%H:%M:%S")


def _read_last_jsonl_line(path, max_bytes=600000):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read()
    except OSError:
        return None
    for raw in reversed([x for x in data.split(b"\n") if x.strip()]):
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            continue
    return None


def anchor_from_observation(o, seat_general, frame_no=None):
    """单帧 observation → 与回放用的 anchor 同构（座位号/HP/手牌数/装备/判定/回合/阶段/我方手牌）。"""
    if not o:
        return None
    ss = o.get("state_sync") or {}
    players = (ss.get("observable_state") or {}).get("players") or {}
    if not players:
        return None
    ws = o.get("world_session") or {}
    seat_map = ws.get("seat_map") or {}
    w2s = {}
    for wp, info in (ws.get("identity") or {}).items():
        m = re.match(r"P(\d+)$", seat_map.get(wp) or "")
        if m:
            w2s[wp] = int(m.group(1))
    name_to_seat = {v: k for k, v in seat_general.items()}
    own_seat = ws.get("own_seat_number")
    # 无 world_session 时用 general_id 末段名对齐
    for wp, p in players.items():
        gid = p.get("general_id") or ""
        gname = gid.split("/")[-1] if gid else None
        if wp not in w2s and gname and gname in name_to_seat:
            w2s[wp] = name_to_seat[gname]
    players_out = {}
    for wp, p in players.items():
        seat = w2s.get(wp)
        if seat is None:
            continue
        unknown = p.get("unknown_fields") or []
        players_out[int(seat)] = {
            "hp": p.get("hp"), "max_hp": p.get("max_hp"),
            "hand_count": p.get("hand_count"),
            "alive": None if "alive" in unknown else p.get("alive", True),
            "equipment": [{"name": e.get("name"), "suit": norm_suit(e.get("suit")),
                           "number": e.get("rank") or e.get("number")} for e in p.get("equipment") or []],
            "judge": [{"name": e.get("name"), "suit": norm_suit(e.get("suit")),
                       "number": e.get("rank") or e.get("number")} for e in p.get("judge_zone") or []],
        }
    if len(players_out) < 2:
        return None
    tc = o.get("turn_context") or {}
    world_turn = tc.get("current_turn_player")
    turn = w2s.get(world_turn) if world_turn else None
    if own_seat is None:
        own_seat = ws.get("own_seat") if isinstance(ws.get("own_seat"), int) else None
        if own_seat is None and o.get("own_seat"):
            v = o["own_seat"]
            m = re.match(r"P(\d+)$", v) if isinstance(v, str) else None
            own_seat = int(m.group(1)) if m else (v if isinstance(v, int) else None)
    own_hand = []
    if own_seat and o.get("hand"):
        for c in o["hand"]:
            if c.get("name") and str(c.get("status", "")).startswith("RECOG"):
                own_hand.append({"name": c["name"], "suit": norm_suit(c.get("suit")),
                                 "number": c.get("rank") or c.get("number")})
    return {"frame_num": frame_no or o.get("number"), "players": players_out,
            "turn": turn, "phase": LIVE_STAGE_PHASE.get(o.get("stage") or ""),
            "stage": o.get("stage"), "own_seat": own_seat, "own_hand": own_hand}


def patch_from_anchor(anchor):
    patch = {"evidence_frame": anchor.get("frame_num"), "players": {}, "equip": {}, "judge": {}}
    for seat, p in (anchor.get("players") or {}).items():
        seat = int(seat)
        entry = {}
        if p.get("hp") is not None:
            entry["hp"] = p["hp"]
        if p.get("max_hp") is not None:
            entry["max_hp"] = p["max_hp"]
        if p.get("alive") is not None:
            entry["alive"] = p["alive"]
        if entry:
            patch["players"][str(seat)] = entry
        if p.get("hand_count") is not None:
            patch.setdefault("hand_count", {})[str(seat)] = p["hand_count"]
        if p.get("equipment") is not None:
            patch["equip"][str(seat)] = [e for e in p["equipment"] if e.get("name")]
        if p.get("judge") is not None:
            patch["judge"][str(seat)] = [e for e in p["judge"] if e.get("name")]
    if anchor.get("turn"):
        patch["turn"] = anchor["turn"]
    if anchor.get("phase"):
        patch["phase"] = anchor["phase"]
    if anchor.get("own_seat") and anchor.get("own_hand"):
        patch["reveal"] = {str(anchor["own_seat"]): anchor["own_hand"]}
    return patch


class LiveShadow:
    """实时（tail）影子对局：尾随识别日志逐条喂模拟器，写中文引擎日志/结构化事件。"""

    def __init__(self, session_dir, from_start=False, max_seconds=None, line_delay=0.0,
                 out_dir=None, poll_interval=0.15, verbose=False, allow_ai=False,
                 subrequest_file=None, log_file=None, raw_dump=None, hold_seconds=0.8):
        self.dir = Path(session_dir)
        self.rec_log_file = log_file or "逐条日志.txt"
        # 原始模式：不经过任何格式化，逐条写出引擎事件/内部日志
        # 识别事件缓冲：不完整（缺目标）的事件先挂起，等后续证据/更正补齐再喂引擎；
        # 引擎只接收完整事件。默认 0.8 秒。
        self.hold_seconds = float(hold_seconds or 0.0)
        self.raw_dump_path = Path(raw_dump) if raw_dump else None
        self._raw_count = 0
        if self.raw_dump_path is not None:
            self.raw_dump_path.parent.mkdir(parents=True, exist_ok=True)
            self.raw_dump_path.write_text('', encoding='utf-8')
        self.out = Path(out_dir) if out_dir else self.dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.from_start = from_start
        self.max_seconds = max_seconds
        self.line_delay = line_delay
        self.poll_interval = poll_interval
        self.verbose = verbose
        self.allow_ai = allow_ai   # live 默认 False：禁止 AI 补位/替玩家行动
        self.subrequest_file = subrequest_file
        self.subrequests = {}
        # 实时子请求映射：worker 写 子请求_live.jsonl（行号 → 可喂输入）
        self.live_sub_path = self.dir / "子请求_live.jsonl"
        self.live_subs = {}
        self._live_sub_size = -1
        if subrequest_file and Path(subrequest_file).exists():
            for line in Path(subrequest_file).read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    continue
                self.subrequests[int(d.get("frame") or 0)] = d
        self.by_template, self.by_name = load_mapping()
        self.client = None
        self.resolved = {}
        self.seat_general = {}
        self.own_seat = None
        self.have_match = False
        self.last_seq = 0
        self.corr_written = 0
        self.prev_clock = 0
        self.line_seq = 0
        self.current_clock_str = _now_hms()
        self.recent_lines = []
        self.pid2seat = {}
        self.perf = []
        self.stats = Counter()
        self.log_path = self.out / LIVE_LOG_NAME
        self.narrative_path = self.out / "模拟引擎日志_叙事版.txt"
        self.correction_path = self.out / "模拟引擎校正明细.txt"
        self.jsonl_path = self.out / LIVE_JSONL_NAME
        self.err_path = self.out / LIVE_ERR_NAME
        self.current_frame = None
        self.first_rec_seat = None
        self.rec2eng = {}
        self.eng2rec = {}
        self.pending_game_start = False
        self.bootstrap_started = False
        self.narrative_armed = False       # 识别到“游戏开始”后才允许写叙事
        self.suppress_bootstrap = True     # 新局 setup 事件静默，直到模拟器首个回合开始
        self.active_turn = None            # 模拟器当前回合栈
        self.round_no = 0
        self.deck_spec = load_golden_deck()
        self.deck_audit = None
        self.phantom_events = 0
        self.deferred_use = []   # 缺目标、等“更正：…”回填的识别出牌
        self.correction_index = []   # [(seat, face_key, target_seat, clock)]
        self.mismatch_streak = 0
        self.last_rec_turn = None
        self.last_rec_phase = None
        self.subrequests = {}
        self.redirect_index = {}
        self.consumed_redirects = set()
        self.skill_live_path = self.dir / "技能_live.jsonl"
        self.skill_live_rows = []
        self.skill_emitted_keys = set()
        self.variant_info = None
        self.ai_suggest_path = self.out / "AI建议.jsonl"
        self.hand_sync_path = self.out / "手牌同步.jsonl"
        self.hand_timeline = None
        self.hand_sync = None
        self.last_hand_sync = 0.0
        self.worker_frame = None
        self.ai_suggest_seen = set()
        self.redirect_emitted_skills = set()
        self.subrequest_fed = 0
        self.resync_count = 0
        self.recognized_plays = 0
        self.correction_used = set()
        self.seen_narr = set()
        self.pending_respond = None
        self.pending_reasons = Counter()
        self.seen_skill = set()
        mode = "w" if from_start else "a"
        for path in (self.log_path, self.narrative_path, self.correction_path):
            with open(path, mode, encoding="utf-8") as f:
                f.write(f"# 影子对局 live 引擎日志 启动={datetime.now().isoformat(timespec='seconds')} "
                        f"会话={self.dir.name} 来源=ltk 模拟器"
                        f"{'（verbose：含 set_state 校正行）' if verbose else '（叙事版：仅 SIM/CONFIRMED/PENDING）'}\n")
        self.jsonl_path.touch()
        self._bootstrap_metadata()

    # -- 基础 IO/错误处理 ---------------------------------------------------
    def _write_line(self, line):
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _write_narrative(self, line):
        with open(self.narrative_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        self._write_line(line)

    def _write_jsonl(self, obj):
        with open(self.jsonl_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    def _err(self, msg):
        self.stats["errors"] += 1
        with open(self.err_path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")

    # -- 会话元数据/建局 ----------------------------------------------------
    def _bootstrap_metadata(self):
        text = ""
        log = self.dir / "逐条日志.txt"
        try:
            text = log.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            text = ""
        lines = [ln for ln in text.splitlines() if ln.strip()]
        self.recent_lines = lines[-400:]
        self._derive_seat_general(lines)
        try:
            corr_events, _ = parse_recognized_lines(lines, start_seq=0, prev_clock=0)
            self.correction_index = [
                (e.seat, face_key(e.card), e.target_seat, e.clock)
                for e in corr_events if e.kind == "correction_use" and e.card]
            self.stats["correction_index"] = len(self.correction_index)
            self.redirect_index = {}
            for e in corr_events:
                if e.kind == "redirect" and e.card:
                    self.redirect_index[(e.seat, face_key(e.card), e.target_seat)] = {
                        "skill": e.redirect_skill, "owner": e.target_original,
                        "cost_cards": e.cost_cards or [], "actor": e.seat,
                        "final": e.target_seat}
        except Exception:  # noqa: BLE001
            self.correction_index = []
        if not self.from_start and self.seat_general and lines and any("游戏开始" in ln for ln in lines):
            self._start_match()

    def _derive_seat_general(self, lines):
        events, _ = parse_recognized_lines(lines, start_seq=0, prev_clock=0)
        for ev in events:
            if ev.seat and ev.general and int(ev.seat) not in self.seat_general:
                self.seat_general[int(ev.seat)] = ev.general
        # 我方座次（若观察文件存在）
        last = _read_last_jsonl_line(self.dir / "observations.jsonl")
        if last:
            a = anchor_from_observation(last, self.seat_general)
            if a and a.get("own_seat"):
                self.own_seat = a["own_seat"]

    def _detect_skill_variant(self):
        """技能表（SKILL_KNOWN）含 狂骨+奇谋 → 界魏延；同时用“魏延”座位兜底 SELF 座位。"""
        if self.variant_info is not None:
            return
        if not self.skill_live_rows:
            self._load_skill_live()
        known = set()
        for r in self.skill_live_rows:
            ev = r.get("event") or {}
            if ev.get("event") == "SKILL_KNOWN":
                for sk in ((ev.get("payload") or {}).get("skills") or []):
                    if isinstance(sk, dict) and sk.get("name"):
                        known.add(sk["name"])
        if not known:
            self.variant_info = {}
            return
        variant = None
        if {"狂骨", "奇谋"} <= known:
            variant = "界魏延"
        elif "狂骨" in known:
            variant = "魏延"
        seat = None
        for st, g in self.seat_general.items():
            if g and "魏延" in str(g):
                seat = int(st)
                break
        if variant and seat:
            self.seat_general[seat] = variant
            if self.own_seat is None:
                self.own_seat = seat
            self.stats["general_variant_detected"] += 1
            self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                               "kind": "GENERAL_VARIANT",
                               "event": {"detected": variant, "base_name": "魏延",
                                         "seat": seat, "skills": sorted(known),
                                         "source": "SKILL_BANNER"}})
        self.variant_info = {"variant": variant, "seat": seat, "skills": sorted(known)}

    def _ensure_client(self):
        if self.client is not None:
            return
        self._detect_skill_variant()
        resolved, exts = resolve_generals(self.seat_general, {}, self.by_template, self.by_name)
        # 身份解析不到/为空时用可加载武将占位，保证引擎能开局（否则实机永远拿不到 AI 建议）
        fallback = None
        for name in ('华佗', '曹操', '赵云', '孙权', '吕布'):
            cands = self.by_name.get(name) or []
            if cands:
                fallback = {'fk_id': cands[0].get('fk_id'),
                            'fk_name': cands[0].get('fk_name') or name,
                            'note': 'placeholder'}
                break
        # 不再用占位武将填充缺失座位：身份不全时引擎不应开局。
        client, packages = build_client(exts)
        verify_generals(client, resolved)
        vi = self.variant_info or {}
        if vi.get("variant") and vi.get("seat"):
            seat = vi["seat"]
            want = next((g for g in client.call("list_generals")["result"]["generals"]
                         if g.get("name") == vi["variant"]), None)
            cur = resolved.get(seat) or {}
            if want:
                resolved[seat] = dict(cur)
                resolved[seat]["fk_id"] = want["id"]
                resolved[seat]["fk_name"] = want.get("name")
                vi["engine_id"] = want["id"]
                self.stats["general_variant_resolved"] += 1
                self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                                   "kind": "GENERAL_VARIANT",
                                   "event": {"variant": vi["variant"], "engine_id": want["id"],
                                             "seat": seat, "resolved": True}})
            else:
                vi["engine_id"] = cur.get("fk_id")
                vi["missing"] = True
                self.stats["general_variant_missing"] += 1
                self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                                   "kind": "GENERAL_VARIANT",
                                   "event": {"variant": vi["variant"], "seat": seat,
                                             "engine_id": cur.get("fk_id"), "resolved": False,
                                             "missing": True,
                                             "reason": "variant_general_not_loaded"}})
        self.client = client
        self.resolved = resolved
        self.stats["client_boot"] = 1
        print(f"[live] ltk 启动 packages={packages} 将士={json.dumps({str(k): v.get('fk_id') for k, v in resolved.items()}, ensure_ascii=False)}",
              flush=True)

    def _start_match(self):
        self._ensure_client()
        if not self.eng2rec:
            self._build_seat_maps(self.first_rec_seat or 1)
        ids = [self.resolved[self.eng2rec[k]]["fk_id"] for k in range(1, 5)]
        nm = self.client.new_match(seed=(int(datetime.now().timestamp()) % 1000) + 1, generals=ids,
                                   deck=self.deck_spec)
        self.client.import_full_state({"generals_by_seat": {str(s): ids[s - 1] for s in range(1, 5)},
                                       "hp_by_seat": {}})
        self.have_match = True
        self.last_seq = self.client.call("export_events", since=0)["result"]["seq"]
        self.pid2seat = self._pid_seat()
        self.corr_written = 0
        self.seen_skill = set()
        self.seen_narr = set()
        self.pending_respond = None
        self.deck_audit = nm.get("deck_audit") or {}
        if self.raw_dump_path is not None:
            try:
                with self.raw_dump_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"kind": "seat_map",
                                        "pid2seat": {str(k): v for k, v in (self.pid2seat or {}).items()},
                                        "seat_general": {str(k): v for k, v in self.seat_general.items()},
                                        "engine_generals": [self.seat_general.get(self.eng2rec.get(k)) for k in range(1, 5)]},
                                       ensure_ascii=False) + "\n")
            except OSError:
                pass
        # 新局头部只写进校正明细/结构化，不写叙事（叙事首行必须是“游戏开始”）
        with open(self.correction_path, "a", encoding="utf-8") as f:
            f.write(f"# 新局：识别四将={json.dumps(self.seat_general, ensure_ascii=False)} "
                    f"黄金牌堆={self.deck_audit.get('matched')}/{self.deck_audit.get('requested')} "
                    f"ltk={json.dumps({str(k): v.get('fk_id') for k, v in self.resolved.items()}, ensure_ascii=False)} "
                    f"new_match_ok={bool(nm.get('ok'))}\n")
        self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                           "kind": "MATCH_START", "seat_general": self.seat_general,
                           "first_rec_seat": self.first_rec_seat,
                           "general_variant": self.variant_info,
                           "rec2eng": {str(k): v for k, v in self.rec2eng.items()},
                           "eng2rec": {str(k): v for k, v in self.eng2rec.items()},
                           "engine_generals": [self.seat_general.get(self.eng2rec.get(k)) for k in range(1, 5)],
                           "coverage": {
                "recognized_plays": self.recognized_plays,
                "fed_ok": self.stats.get("fed_ok", 0),
                "engine_action_coverage": round(self.stats.get("fed_ok", 0) / max(1, self.recognized_plays), 3),
                "pending_total": self.stats.get("pending_total", 0),
                "pending_ratio": round(self.stats.get("pending_total", 0) /
                                        max(1, self.recognized_plays + self.stats.get("pending_total", 0)), 3),
                "resync": self.resync_count,
            },
            "deck_audit": self.deck_audit,
                           "resolved": {str(k): v.get("fk_id") for k, v in self.resolved.items()}})
        self.narrative_armed = False
        self.suppress_bootstrap = True
        self.active_turn = None
        self.round_no = 1
        self.wrote_first_turn = False
        self.stats["matches"] += 1

    def _generals_ready(self):
        return len(self.seat_general) >= 4

    def _generals_from_frame(self):
        """从识别结果（latest-runner.json）读取四将身份：日志还没写全时也能开局。"""
        frame = self._read_raw_frame()
        if not isinstance(frame, dict):
            return {}
        board = frame.get('board') or {}
        labels = frame.get('seat_labels') or {}
        gen = {}
        for role in ('TOP', 'LEFT', 'RIGHT', 'SELF'):
            row = board.get(role)
            if not isinstance(row, dict):
                continue
            value = row.get('general_id') or row.get('general_name')
            if not value:
                continue
            seat = (labels.get(role) or {}).get('seat')
            if seat is None and role == 'SELF':
                seat = frame.get('own_seat')
            if seat is None:
                continue
            gen[int(seat)] = value
        return gen

    def _try_start(self):
        if self.have_match:
            return True
        self._derive_seat_general(self.recent_lines)
        if not self._generals_ready():
            # 日志叙事里四将还没齐：用识别结果补；仍缺的座位用通用武将占位，
            # 让模拟局先跑起来（我方座位真实武将优先，AI 建议主要依赖我方手牌/局面）。
            frame_gen = self._generals_from_frame()
            merged = dict(self.seat_general)
            for seat, general in frame_gen.items():
                merged.setdefault(int(seat), general)
            # 占位武将会让引擎技能/座位错配（例如弃牌阶段建议发动龙胆），
            # 因此必须四将身份齐全才启动引擎；不全时宁可等，也不给错误建议。
            if len(merged) >= 4:
                self.seat_general = merged
                self._write_line(f"{self.current_clock_str} [INFO] 四将身份：{merged}")
            else:
                self.stats["identity_pending"] = self.stats.get("identity_pending", 0) + 1
                if self.stats["identity_pending"] <= 10:
                    self._write_line(f"{self.current_clock_str} [PENDING] 四将身份不齐"
                                     f"（{len(merged)}/4）：{merged}")
        if self.own_seat is None:
            # 我方座位：来自识别帧（SELF 的座次），否则按 1 号位兜底
            try:
                frame = self._read_raw_frame()
                own = (frame or {}).get('own_seat')
                if own is not None:
                    self.own_seat = int(own)
            except Exception:
                pass
        if self.first_rec_seat is None:
            if not self._generals_ready():
                return False
            self.first_rec_seat = self.own_seat or 1
        if not self._generals_ready():
            return False
        try:
            self._start_match()
            return True
        except LtkError as exc:
            self._err(f"start_match failed: {exc}")
            return False

    def _reset_match(self):
        # 新一局：只取本局（最后一个“游戏开始”之后）的日志重新推断四将
        idx = 0
        for i, ln in enumerate(self.recent_lines):
            if "游戏开始" in ln:
                idx = i
        new_gen = {}
        for ev in parse_recognized_lines(self.recent_lines[idx:], start_seq=0, prev_clock=0)[0]:
            if ev.seat and ev.general and int(ev.seat) not in new_gen:
                new_gen[int(ev.seat)] = ev.general
        if len(new_gen) >= 4:
            self.seat_general = new_gen
        self.have_match = False
        self._try_start()

    # -- 状态校正 ----------------------------------------------------------
    def _read_raw_frame(self):
        runner = self.dir / "latest-runner.json"
        frame = None
        if runner.exists():
            try:
                frame = json.loads(runner.read_text(encoding="utf-8")).get("frame")
            except (OSError, json.JSONDecodeError):
                frame = None
        if not frame:
            frame = _read_last_jsonl_line(self.dir / "observations.jsonl")
        return frame

    def _read_state_frame(self):
        frame = self._read_raw_frame()
        if not frame:
            return None
        return anchor_from_observation(frame, self.seat_general, frame.get("number"))

    def _merge_identity(self, frame):
        """从识别帧的 identity 块补齐四将（选将/头像确认同源），用于开局。"""
        ident = (frame or {}).get('identity') or {}
        for key, row in ident.items():
            try:
                seat = int(key)
            except (TypeError, ValueError):
                continue
            name = (row or {}).get('name')
            if name and seat not in self.seat_general:
                self.seat_general[seat] = name
        roles = (frame or {}).get('identity_roles') or {}
        own = (frame or {}).get('own_seat')
        if roles and own:
            cycle = ('SELF', 'RIGHT', 'TOP', 'LEFT')
            for index, role in enumerate(cycle):
                row = roles.get(role) or {}
                name = row.get('name')
                seat = (int(own) - 1 + index) % 4 + 1
                if name and seat not in self.seat_general:
                    self.seat_general[seat] = name
        board = (frame or {}).get('board') or {}
        self_row = board.get('SELF') or {}
        if own and self_row.get('general_name') and int(own) not in self.seat_general:
            self.seat_general[int(own)] = self_row['general_name']
        # 建局单入口：身份补齐只补四将，不在此建局

    def apply_anchor(self):
        if not self.have_match:
            frame = self._read_raw_frame()
            if frame:
                self._merge_identity(frame)
            return
        anchor = self._read_state_frame()
        if not anchor:
            return
        if anchor.get("own_seat"):
            self.own_seat = anchor["own_seat"]
        patch = self._remap_patch(patch_from_anchor(anchor))
        try:
            res = self.client.call("set_state", patch=patch)["result"]
        except LtkError as exc:
            self._err(f"set_state failed: {exc}")
            return
        self.stats["anchors"] += 1
        self._emit_corrections(res.get("corrections") or [])

    def _emit_corrections(self, corrections):
        self.stats["corrections"] += len(corrections)
        for c in corrections:
            line = (
                f"{self.current_clock_str} [CORRECTED] set_state:{c.get('correction')} seat={c.get('seat')} "
                f"（{json.dumps(c.get('before'), ensure_ascii=False)} → {json.dumps(c.get('after'), ensure_ascii=False)}；"
                f"证据帧={c.get('evidence_frame')}）")
            with open(self.correction_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")  # 校正明细始终单独留档（用户默认看的叙事日志保持干净）
            if self.verbose:
                self._write_line(line)
            self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                               "clock": self.current_clock_str, "frame": c.get("evidence_frame"),
                               "kind": "SIM_CORRECTION", "event": c})

    # -- 引擎事件 → 中文日志 ----------------------------------------------
    def _build_seat_maps(self, first_rec_seat):
        self.first_rec_seat = int(first_rec_seat)
        self.rec2eng = {r: ((r - self.first_rec_seat) % 4) + 1 for r in range(1, 5)}
        self.eng2rec = {e: ((e - 1 + self.first_rec_seat - 1) % 4) + 1 for e in range(1, 5)}

    def _disp_seat(self, eng_seat):
        if not self.eng2rec:
            return eng_seat
        return self.eng2rec.get(eng_seat, eng_seat)

    def _disp(self, eng_seat):
        rec = self._disp_seat(eng_seat)
        return f"{rec}号位·{self.seat_general.get(rec) or '?'}"

    def _general_at_eng(self, eng_seat):
        return self.seat_general.get(self._disp_seat(eng_seat)) or "?"

    def _remap_patch(self, patch):
        """anchor（识别座位）→ 引擎座位；轮转对齐后必须转换。"""
        if not self.rec2eng:
            return patch
        out = dict(patch)
        for key in ("players", "hand_count", "draw_count", "equip", "judge"):
            d = patch.get(key)
            if isinstance(d, dict):
                out[key] = {str(self.rec2eng.get(int(k), int(k))): v for k, v in d.items()
                            if str(k).isdigit()}
        if patch.get("turn") is not None:
            try:
                out["turn"] = self.rec2eng.get(int(patch["turn"]), patch["turn"])
            except (TypeError, ValueError):
                pass
        reveal = patch.get("reveal")
        if isinstance(reveal, dict):
            out["reveal"] = {str(self.rec2eng.get(int(k), int(k))): v for k, v in reveal.items()
                             if str(k).isdigit()}
        return out

    def _refresh_pid2seat(self):
        try:
            st = self.client.observe(full=True)["state"]
        except LtkError:
            return
        self.pid2seat = {p.get("player_id"): p.get("seat") for p in (st.get("players") or [])
                         if p.get("player_id") is not None and p.get("seat") is not None}

    def _write_bootstrap_first_turn(self):
        """新局 setup 的 TurnStart 被静默后，用模拟器当前回合角色补一条“第1轮/回合开始”结构行。"""
        if self.client is None:
            # 四将尚未识别齐时还没建模拟局：开局结构行等 _start_match 之后再补。
            return
        try:
            state = self.client.observe(full=True)["state"]
        except LtkError:
            state = {}
        cur = state.get("current") or {}
        seat = cur.get("seat") or 1
        frame = self.current_frame or 0
        self._write_narrative(f"第1轮（证据帧={frame}）")
        self._write_narrative(f"{self._disp(seat)} 回合开始（证据帧={frame}）")
        self.active_turn = seat
        self._refresh_pid2seat()
        self.wrote_first_turn = True

    def _narrative_accept(self, e, line):
        """叙事结构闸门：游戏开始前/setup 静默；回合结束先于开始则丢弃。"""
        if not self.narrative_armed:
            return False
        if self.suppress_bootstrap and e.get("trace_source") == "CONFIRMED":
            return True  # 识别确认的强制结算/响应事件即使发生在 bootstrap 窗口也写叙事
        lt = e.get("log_type") or ""
        if self.suppress_bootstrap:
            # 只允许 轮/回合开始 开启叙事；其余 setup 事件（选将/发牌/技能）静默
            if lt == "$RoundStart":
                rnd = e.get("arg") or 1
                self.round_no = rnd
                return True
            if lt == "$TurnStart":
                seat = self._pid_seat().get(e.get("from"))
                if self.round_no:
                    self._write_narrative(f"第{self.round_no}轮")
                self.active_turn = seat
                self.suppress_bootstrap = False
                return True
            return False
        if lt == "$RoundStart":
            rnd = e.get("arg") or (self.round_no + 1)
            if rnd != self.round_no:
                self.round_no = rnd
                self._write_narrative(f"第{rnd}轮（证据帧={e.get('evidence_frame')}）")
            return False  # 行内已写轮次，RoundStart 本身不重复
        if lt == "$TurnStart":
            seat = self._pid_seat().get(e.get("from"))
            if seat is not None and seat == self.active_turn:
                return False  # 当前回合已由结构行/上一事件写出
            if self.active_turn is not None and seat != self.active_turn:
                prev = self.active_turn
                self._write_narrative(f"{self._disp(prev)} 回合结束（栈对齐；证据帧={e.get('evidence_frame')}）")
            self.active_turn = seat
            return True
        if lt == "$TurnEnd":
            if self.active_turn is None:
                return False  # 没有对应回合开始 → 丢弃，保证回合栈不倒挂
            if self._pid_seat().get(e.get("from")) != self.active_turn:
                return False
            self.active_turn = None
            return True
        return True

    def _pid_seat(self):
        if self.pid2seat:
            return self.pid2seat
        try:
            state = self.client.observe(full=True)["state"]
        except LtkError:
            return {}
        self.pid2seat = {row["player_id"]: row["seat"] for row in state.get("seat_order") or []}
        return self.pid2seat

    def _format_engine_event(self, e, pid2seat):
        clock = self.current_clock_str
        pid2rec = {pid: self._disp_seat(seat) for pid, seat in pid2seat.items()}
        seat = pid2rec.get(e.get("from") if e.get("from") is not None else e.get("player_id"),
                           pid2seat.get(e.get("from") if e.get("from") is not None else e.get("player_id")))
        general = self.seat_general.get(seat) or "?"

        def who(pid):
            s = pid2rec.get(pid)
            return f"{s}号位·{self.seat_general.get(s) or '?'}"

        kind = e.get("kind")
        if kind == "skill":
            cost = _cost_text(e.get("cost_window") or [], pid2rec) or "—"
            result = _effect_text(e.get("effects_window") or [], pid2rec) or "—"
            targets = [pid2rec.get(t, t) for t in (e.get("targets") or [])]
            return (f"{clock} [SIM] {seat}号位·{general} 发动【{e.get('skill_zh')}】"
                    f"（费用={cost}；目标={targets or '—'}；结果={result}；证据帧={e.get('evidence_frame')}）")
        if kind == "confirmed_play":
            # 动作统一由引擎 #UseCard/#UseCardToTargets 行输出（目标=引擎真值且按座位号显示）；
            # CONFIRMED 只写结构化 jsonl，避免同一动作两行/目标口径冲突。
            return None
        if kind == "game_log":
            lt = e.get("log_type") or ""
            card_info = _card_brief(e.get("card"))
            card = card_info.get("name")
            is_equip = card_info.get("type") == 3
            converted = bool(card_info.get("skill_names"))
            if lt == "$TurnStart":
                return f"{clock} [SIM] {who(e.get('from'))} 回合开始"
            if lt == "$TurnEnd":
                return f"{clock} [SIM] {who(e.get('from'))} 回合结束"
            if lt == "$RoundStart":
                return f"{clock} [SIM] 第{e.get('arg')}轮开始"
            if lt == "#UseCard":
                if is_equip:
                    return f"{clock} [SIM] {who(e.get('from'))} 装备【{card}】"
                if card in RESPONSE_CARD_NAMES and not converted:
                    return f"{clock} [SIM] {who(e.get('from'))} 打出【{card}】（响应）"
                if converted:
                    return f"{clock} [SIM] {who(e.get('from'))} 使用【{card}】（转化/视为）"
                return f"{clock} [SIM] {who(e.get('from'))} 使用【{card}】"
            if lt == "#UseCardToTargets":
                targets = [pid2rec.get(t, t) for t in (e.get("to") or [])]
                if is_equip:
                    return f"{clock} [SIM] {who(e.get('from'))} 装备【{card}】"
                if card in RESPONSE_CARD_NAMES and not converted:
                    return f"{clock} [SIM] {who(e.get('from'))} 打出【{card}】（响应；目标={targets or '—'}）"
                verb = "使用"
                return f"{clock} [SIM] {who(e.get('from'))} {verb}【{card}】目标={targets or '—'}"
            if lt == "#ResponsePlayCard":
                ctx = self.pending_respond
                self.pending_respond = None
                if ctx and ctx.get("seat") == pid2seat.get(e.get("from")):
                    src = f"{ctx['source']}号位" if ctx.get("source") else "?"
                    tgt = f" 的【{ctx['card']}】" if ctx.get("card") else ""
                    return f"{clock} [SIM] {who(e.get('from'))} 打出【{card}】响应 {src}{tgt}"
                return f"{clock} [SIM] {who(e.get('from'))} 打出【{card}】（响应）"
            if lt == "#ChainStateChange":
                arg = e.get("arg")
                state = "进入连环状态" if arg in (True, 1, "chained", "true") else "解除连环状态"
                return f"{clock} [SIM] {who(e.get('from'))} {state}"
            if lt in ("#Damage", "#DamageWithNoFrom"):
                victim = pid2seat.get(e.get("from"), e.get("from"))
                srcs = [pid2seat.get(t, t) for t in (e.get("to") or [])]
                nature = {"normal_damage": "普通", "fire_damage": "火焰", "thunder_damage": "雷电",
                          "ice_damage": "冰"}.get(e.get("arg2") or "", "")
                return (f"{clock} [SIM] {victim}号位·{self.seat_general.get(victim) or '?'} "
                        f"受到{e.get('arg')}点{nature}伤害（来源={srcs or '无'}；证据帧={e.get('evidence_frame')}）")
            if lt in ("#LoseHP", "#LoseHp"):
                return f"{clock} [SIM] {who(e.get('from'))} 失去{e.get('arg')}点体力"
            if lt in ("#HealHP", "#RecoverHp"):
                return f"{clock} [SIM] {who(e.get('from'))} 回复{e.get('arg')}点体力"
            if lt in ("#EnterDying", "#KillPlayer", "#KillPlayerWithNoKiller"):
                return f"{clock} [SIM] {who(e.get('from') or e.get('to'))} 濒死/阵亡（{lt}）"
            if lt in ("#InvokeSkill", "#InvokeSkillTo"):
                return None  # 已由 kind=skill 输出
            # 其余内部/展示类战报（#InitialJudge/#ShowHPAndMaxHP 等）不写中文日志，避免大对象与噪声；
            # 结构化原始事件仍然完整写入 模拟引擎事件.jsonl
            return None
        return None

    def flush_engine_events(self):
        if not self.have_match:
            return
        try:
            res = self.client.call("export_events", since=self.last_seq)["result"]
        except LtkError as exc:
            self._err(f"export_events failed: {exc}")
            return
        events = res.get("events") or []
        self.last_seq = res.get("seq") or self.last_seq
        if self.raw_dump_path is not None and events:
            try:
                with self.raw_dump_path.open("a", encoding="utf-8") as f:
                    for e in events:
                        self._raw_count += 1
                        f.write(json.dumps({"written_at": datetime.now().isoformat(timespec="seconds"),
                                            "clock": self.current_clock_str,
                                            "raw_index": self._raw_count,
                                            "event": e}, ensure_ascii=False) + "\n")
            except OSError:
                pass
        pid2seat = self.pid2seat or self._pid_seat()
        for e in events:
            if e.get("evidence_frame") in (None, 0) and self.current_frame:
                e["evidence_frame"] = self.current_frame  # 兜底：绑定当前识别事件帧
            frame = e.get("evidence_frame")
            e["frame"] = frame
            if e.get("kind") == "skill":
                key = (frame, pid2seat.get(e.get("from")), e.get("skill"))
                if key in self.seen_skill:
                    self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                                       "clock": self.current_clock_str, "frame": frame,
                                       "event": e, "dedup": True})
                    continue
                self.seen_skill.add(key)
                sk_seat = pid2seat.get(e.get("from"))
                sk_info = self.resolved.get(sk_seat or 0) or {}
                sk_class = classify_skill(e.get("skill"), e.get("skill_zh"), sk_info)
                e["skill_class"] = sk_class
                if sk_class in ("ui_skill", "unknown_skill"):
                    # 内部 UI/规则技能（弃牌/选牌等）与未知技能：结构化保留，但不写武将技能叙事
                    self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                                       "clock": self.current_clock_str, "frame": frame,
                                       "event": e, "hidden_narrative": sk_class})
                    continue
            line = self._format_engine_event(e, pid2seat)
            if line:
                lt = e.get("log_type") or ""
                trace = e.get("trace_source") or ""
                is_player_action = (e.get("kind") in ("skill", "confirmed_play", "confirmed_respond")
                                    or lt in ("#UseCard", "#UseCardToTargets", "#ResponsePlayCard"))
                if e.get("kind") in ("confirmed_play", "confirmed_respond"):
                    trace = "CONFIRMED"  # confirmed_* 接口直接产生，来源即识别确认
                    placement = e.get("placement") or "hand_exact"
                    if placement in ("supplement", "unknown_slot", "recognized_supplement"):
                        e["injected"] = True  # 模拟器手牌里没有→按识别补插，不是 AI 编的牌
                        e["injection"] = placement
                phantom = (is_player_action and trace not in ("CONFIRMED", "CORRECTED", "SETUP")) \
                    or e.get("card_allowed") is False
                if phantom:
                    self.phantom_events += 1
                    self.stats["phantom_events"] += 1
                    e["phantom"] = True
                    self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                                       "clock": self.current_clock_str, "frame": frame,
                                       "event": e, "phantom": True})
                    continue
                actor = e.get("from")
                card_name = _card_name(e.get("card"))
                narr_key = None
                if lt in ("#UseCard", "#UseCardToTargets"):
                    narr_key = (frame, "use", actor, card_name)
                elif lt == "#ResponsePlayCard":
                    narr_key = (frame, "respond", actor, card_name)
                elif lt == "#ChainStateChange":
                    narr_key = (frame, "chain", actor)
                elif lt in ("#Damage", "#DamageWithNoFrom"):
                    narr_key = (frame, "damage", e.get("from"), e.get("arg"), tuple(e.get("to") or []))
                if narr_key is not None and narr_key in self.seen_narr:
                    self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                                       "clock": self.current_clock_str, "frame": frame,
                                       "event": e, "dedup": True})
                    continue
                if narr_key is not None:
                    if narr_key in self.seen_narr:
                        self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                                           "clock": self.current_clock_str, "frame": frame,
                                           "event": e, "dedup": True})
                        continue
                    self.seen_narr.add(narr_key)
                # 同帧同文本（去掉时钟后）只保留一行，覆盖 turn/phase 等重复广播
                text_key = (frame, line.split(" ", 1)[-1])
                if text_key in self.seen_narr:
                    self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                                       "clock": self.current_clock_str, "frame": frame,
                                       "event": e, "dedup": True})
                    continue
                self.seen_narr.add(text_key)
                if "证据帧=" not in line:
                    line = line + f"（证据帧={frame}）"
                if not self._narrative_accept(e, line):
                    self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                                       "clock": self.current_clock_str, "frame": frame,
                                       "event": e, "suppressed": "bootstrap"})
                    continue
                self._write_narrative(line)
            self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                               "clock": self.current_clock_str, "frame": frame, "event": e})
        self.stats["engine_events"] += len(events)
        corrections = res.get("corrections") or []
        if len(corrections) > self.corr_written:
            self._emit_corrections(corrections[self.corr_written:])
            self.corr_written = len(corrections)

    # -- 出牌/推进 ---------------------------------------------------------
    def _probe_pending(self):
        for seat in range(1, 5):
            try:
                la = self.client.legal_actions(seat=seat)
            except LtkError:
                continue
            if la.get("pending"):
                return seat, la
        return None, None

    def _advance_to(self, seat, max_steps=10):
        """只探测当前 pending 请求；live 默认禁止用 AI 补位推进（不能替真实玩家行动）。"""
        s_now, la = self._probe_pending()
        if s_now is None:
            return None, None
        if s_now == seat:
            return s_now, la
        if self.allow_ai:
            # 仅调试开关：允许 AI 补位（默认关闭，实机验收禁止）
            try:
                self.client.apply(seat=s_now, action={"kind": "ai"}, max_steps=300, max_ms=500)
                self.stats["ai_steps"] += 1
                return self._advance_to(seat, max_steps - 1)
            except LtkError:
                return None, None
        return s_now, la

    def _lookup_correction(self, seat, card):
        """两遍预扫描：用整份日志里稍后出现的“更正：…”给缺目标出牌回填目标。"""
        key = face_key(card)
        for i, (cseat, cface, target, clock) in enumerate(self.correction_index):
            if i in self.correction_used:
                continue
            if cseat == seat and cface == key:
                self.correction_used.add(i)
                return target
        return None

    def _try_redirect(self, ev, info):
        """识别确认的转移：先按原目标喂 → 若引擎在流离窗口则完整建模，否则降级并标 ENGINE_MODELLED=false。"""
        if info.get("skill") not in REDIRECT_SKILLS or not info.get("cost_cards"):
            self.stats["redirect_rejected"] += 1
            return False
        rec_owner = info.get("owner")
        eng_owner = self.rec2eng.get(int(rec_owner), int(rec_owner)) if rec_owner else None
        eng_final = ev.target_seat
        name = (ev.card or {}).get("name")
        red_meta = {"target_original": rec_owner, "target_final": ev.rec_target_seat,
                    "redirect_skill": info.get("skill"), "cost_cards": info.get("cost_cards") or [],
                    "trace": "RECOGNITION_REDIRECT"}
        if getattr(ev, "rec_target_seat", None) is None and ev.target_seat is not None:
            ev.rec_target_seat = self._disp_seat(ev.target_seat)
        modelled = False
        try:
            # 1) 原目标喂入（若引擎因此在流离窗口，才可能建模）
            r0 = self.client.call("force_play", seat=ev.seat, card=ev.card, targets=[eng_owner],
                                  evidence_frame=ev.seq)["result"]
            pr = self.client.call("pending_request")["result"]
            owner_req = next((x for x in (pr.get("requests") or [])
                              if x.get("seat") == eng_owner
                              and x.get("command") in ("AskForUseActiveSkill", "AskForSkillInvoke")), None)
            if owner_req and info.get("skill") == "流离" and info.get("cost_cards"):
                rr = self.client.call("redirect_liuli", owner_seat=eng_owner,
                                      cost_card=info["cost_cards"][0],
                                      final_seat=eng_final)["result"]
                if rr.get("ok"):
                    self.flush_engine_events()
                    evs = self.client.call("export_events", since=0)["result"].get("events") or []
                    if any(x.get("skill") == "liuli" for x in evs):
                        modelled = True
        except LtkError as exc:
            self._err(f"redirect model failed: {exc}")
        if modelled:
            self.stats["redirect_modelled"] += 1
            self.stats["fed_ok"] += 1
            self._write_narrative(
                f"{self.current_clock_str} [SIM] 流离（引擎建模）：{self._disp(ev.seat)} 的【{name}】"
                f"原目标 {self._disp(eng_owner)} → 弃置【{self._cost_names(info)}】→ 新目标 {self._disp(eng_final)}"
                f"（ENGINE_MODELLED=true；证据帧={ev.seq}）")
            self._write_redirect_jsonl(ev, red_meta, True)
            self._write_skill_jsonl(ev, info, True, [red_meta.get("target_final")])
            return True
        # 2) 降级：按最终目标强制结算，但不伪造技能，标 ENGINE_MODELLED=false
        red_meta["engine_modelled"] = False
        try:
            r = self.client.call("force_play", seat=ev.seat, card=ev.card, targets=[eng_final],
                                 evidence_frame=ev.seq, redirect=dict(red_meta,
                                 engine_modelled=False, target_source="RECOGNITION_REDIRECT"))["result"]
        except LtkError as exc:
            self._err(f"redirect fallback failed: {exc}")
            return False
        if not r.get("ok"):
            return False
        self.stats["redirect_fallback"] += 1
        self.stats["fed_ok"] += 1
        self.last_redirect = {"final": eng_final,
                              "final_rec": self._disp_seat(eng_final),
                              "actor": ev.seat, "card": ev.card,
                              "frame": ev.seq, "skill": info.get("skill"), "left": 40}
        self._write_narrative(
            f"{self.current_clock_str} [SIM] 目标转移（识别确认；引擎未建模）：{self._disp(ev.seat)} 的【{name}】"
            f"原目标 {self._disp(eng_owner)} → 技能【{info.get('skill')}】弃置【{self._cost_names(info)}】"
            f"→ 新目标 {self._disp(eng_final)}（ENGINE_MODELLED=false；证据帧={ev.seq}）")
        self._write_redirect_jsonl(ev, red_meta, False)
        self._write_skill_jsonl(ev, info, False, [red_meta.get("target_final")])
        self.flush_engine_events()
        return True

    def _cost_names(self, info):
        suit_disp = {1: "♠", 2: "♥", 3: "♣", 4: "♦", "spade": "♠", "heart": "♥",
                     "club": "♣", "diamond": "♦", "♠": "♠", "♥": "♥", "♣": "♣", "♦": "♦"}
        names = []
        for c in info.get("cost_cards") or []:
            if isinstance(c, dict):
                name = str(c.get("name") or "?")
                sym = suit_disp.get(c.get("suit"), "")
                num = c.get("number")
                names.append(f"{name}{sym}{num}" if num not in (None, "") else name)
        return "、".join(names) or "?"

    def _refresh_own_seat(self):
        """从识别帧与 observations 历史里刷新我方座位（实机 own_seat 只在部分帧出现）。"""
        if self.own_seat is not None:
            return
        try:
            frame = self._read_raw_frame() or {}
            board = frame.get('board') or {}
            own = board.get('SELF') or {}
            labels = frame.get('seat_labels') or {}
            candidates = []
            seat = (labels.get('SELF') or {}).get('seat')
            if seat:
                candidates.append(int(seat))
            if frame.get('own_seat'):
                candidates.append(int(frame['own_seat']))
            name = own.get('general_name') or own.get('general_id')
            if name:
                base = str(name).rsplit('/', 1)[-1]
                for s_seat, gen in (self.seat_general or {}).items():
                    if gen and str(gen).rsplit('/', 1)[-1] == base:
                        candidates.append(int(s_seat))
                        break
            if candidates:
                self.own_seat = candidates[0]
                return
            general_names = {str(gen).rsplit('/', 1)[-1]
                             for gen in (self.seat_general or {}).values() if gen}
            obs = self.dir / 'observations.jsonl'
            if obs.exists() and general_names:
                with obs.open(encoding='utf-8') as f:
                    for line in f:
                        if not line.strip() or not line.startswith('{'):
                            continue
                        try:
                            row = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if row.get('own_seat'):
                            self.own_seat = int(row['own_seat'])
                            return
                        row_own = ((row.get('board') or {}).get('SELF') or {})
                        name = (row_own.get('general_name')
                                or row_own.get('general_id'))
                        if not name:
                            continue
                        base = str(name).rsplit('/', 1)[-1]
                        if base not in general_names:
                            continue
                        for s_seat, gen in (self.seat_general or {}).items():
                            if gen and str(gen).rsplit('/', 1)[-1] == base:
                                self.own_seat = int(s_seat)
                                return
            # observations 历史（取最后 ~2MB）
            obs = self.dir / 'observations.jsonl'
            if obs.exists():
                size = obs.stat().st_size
                with obs.open('rb') as f:
                    f.seek(max(0, size - 2 * 1024 * 1024))
                    tail = f.read().decode('utf-8', errors='ignore')
                general_names = {str(gen).rsplit('/', 1)[-1]
                                 for gen in (self.seat_general or {}).values() if gen}
                for line in reversed(tail.splitlines()):
                    if not line.strip() or not line.startswith('{'):
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if row.get('own_seat'):
                        self.own_seat = int(row['own_seat'])
                        return
                    # 用 SELF 的武将名匹配“座位→武将”（日志里的名字）
                    own = ((row.get('board') or {}).get('SELF') or {})
                    name = (own.get('general_name') or own.get('general_id')
                            or (row.get('self_general') or {}).get('general_name'))
                    if not name:
                        continue
                    base = str(name).rsplit('/', 1)[-1]
                    if base not in general_names:
                        continue
                    for s_seat, gen in (self.seat_general or {}).items():
                        if gen and str(gen).rsplit('/', 1)[-1] == base:
                            self.own_seat = int(s_seat)
                            return
        except Exception:
            return

    def _eng_self_seat(self):
        rec = self.own_seat
        vi = self.variant_info or {}
        if rec is None and vi.get("seat"):
            rec = vi["seat"]
        if rec is None:
            # 从识别帧反推我方座位：SELF 的武将名/模板 vs 各座位的武将名。
            try:
                frame = self._read_raw_frame() or {}
                board = frame.get('board') or {}
                own = board.get('SELF') or {}
                name = own.get('general_name') or own.get('general_id')
                if name:
                    base = str(name).rsplit('/', 1)[-1]
                    for seat, gen in (self.seat_general or {}).items():
                        if not gen:
                            continue
                        gen_base = str(gen).rsplit('/', 1)[-1]
                        if gen_base == base:
                            self.own_seat = int(seat)
                            rec = int(seat)
                            break
                if rec is None:
                    labels = frame.get('seat_labels') or {}
                    seat = (labels.get('SELF') or {}).get('seat')
                    if seat:
                        self.own_seat = int(seat)
                        rec = int(seat)
            except Exception:
                rec = None
        if rec is None:
            return None
        return self.rec2eng.get(int(rec), int(rec)) if self.rec2eng else int(rec)

    def _load_hand_timeline(self):
        """从 observations.jsonl 建 (frame_number, hand_faces) 时间线（只保留有手牌的帧）。"""
        if self.hand_timeline is not None:
            return
        self.hand_timeline = []
        path = self.dir / "observations.jsonl"
        try:
            with path.open(encoding="utf-8") as f:
                for line in f:
                    try:
                        o = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    hand = o.get("hand") or []
                    if not hand:
                        continue
                    num = o.get("number") or o.get("sequence") or len(self.hand_timeline)
                    faces = []
                    for c in hand:
                        if c.get("name"):
                            faces.append({"name": c["name"], "suit": c.get("suit"),
                                          "number": c.get("rank", c.get("number"))})
                    if faces:
                        self.hand_timeline.append((int(num), o.get("own_seat"), faces,
                                                    bool(o.get("hand_complete"))))
        except OSError:
            pass

    def _suit_num(self, suit):
        mp = {"spade": 1, "club": 2, "heart": 3, "diamond": 4,
              1: 1, 2: 2, 3: 3, 4: 4, "♠": 1, "♣": 2, "♥": 3, "♦": 4}
        return mp.get(suit, suit)

    def _current_hand_frame(self):
        """当前识别证据帧：优先日志“证据帧 N”，否则按日志进度比例取时间线。"""
        if self.worker_frame is not None:
            return self.worker_frame
        if self.hand_timeline:
            frac = min(1.0, self.line_seq / 620.0)
            return int(self.hand_timeline[min(len(self.hand_timeline) - 1,
                                              int(len(self.hand_timeline) * frac))][0])
        return None

    def _sync_hand(self):
        """≤1 次/秒：读识别 SELF 手牌，与引擎 SELF 手牌比对/落位，写 手牌同步.jsonl。"""
        now = time.time()
        if self.from_start:
            # 回放：按识别时钟 1 秒节流（日志时间跨度远大于真实 wall 时间）
            if now - getattr(self, "last_hand_sync_wall", 0) < 0.05:
                return
            if now - getattr(self, "last_hand_sync_wall", 0) < 0.2:
                self.last_hand_sync_wall = now
            else:
                self.last_hand_sync_wall = now
        elif now - self.last_hand_sync < 1.0:
            return
        if not self.have_match or self.client is None:
            return
        self._refresh_own_seat()
        eng = self._eng_self_seat()
        if eng is None:
            return
        self.last_hand_sync = now
        self._load_hand_timeline()
        if not self.hand_timeline:
            # 回放/实机日志可能还没有手牌时间线：直接读最新识别帧的手牌，
            # 否则 AI 建议会基于模拟手牌（和实机不一致 → 建议牌不在手）。
            frame = self._read_raw_frame() or {}
            hand = [c for c in (frame.get('hand') or ()) if isinstance(c, dict)]
            rec_faces = [c for c in hand if c.get('status') == 'RECOGNIZED']
            if not rec_faces:
                return
            own_seat = frame.get('own_seat')
            complete = len(rec_faces) == len(hand)
        else:
            hint = self._current_hand_frame()
            entry = None
            for item in self.hand_timeline:
                if hint is None or item[0] <= hint + 200:
                    entry = item
                else:
                    break
            if entry is None:
                entry = self.hand_timeline[0]
            _, own_seat, rec_faces, complete = entry
        if own_seat is not None and self.own_seat is None:
            self.own_seat = int(own_seat)
        rec_key = sorted((c.get("name"), self._suit_num(c.get("suit")), c.get("number")) for c in rec_faces)
        try:
            st = self.client.observe(full=True)["state"]
        except LtkError:
            return
        pstate = next((pl for pl in st.get("players") or [] if pl.get("seat") == eng), None)
        eng_faces = (pstate or {}).get("hand_known") or []
        eng_key = sorted((c.get("name"), self._suit_num(c.get("suit")), c.get("number")) for c in eng_faces)
        missing = [k for k in rec_key if k not in eng_key]
        extra = [k for k in eng_key if k not in rec_key]
        in_sync = not missing and not extra
        # 手牌不一致时（缺牌或多牌）都强制对齐到识别手牌，避免引擎越走越偏。
        if (missing or extra) and complete:
            specs = [{"name": k[0], "suit": k[1], "number": k[2]} for k in rec_key]
            self.stats["hand_sync_forced"] = self.stats.get("hand_sync_forced", 0) + 1
            try:
                self.client.call("set_state", patch={"evidence_frame": self.current_frame or 0,
                                                     "hand_faces": {str(eng): specs}})
                self.stats["hand_sync_fixed"] += 1
            except LtkError as exc:
                self._err(f"hand_sync set_state failed: {exc}")
            try:
                st2 = self.client.observe(full=True)["state"]
                p2 = next((pl for pl in st2.get("players") or [] if pl.get("seat") == eng), None)
                eng_key = sorted((c.get("name"), self._suit_num(c.get("suit")), c.get("number"))
                                 for c in (p2 or {}).get("hand_known") or [])
                missing = [k for k in rec_key if k not in eng_key]
                extra = [k for k in eng_key if k not in rec_key]
                in_sync = not missing and not extra
            except LtkError:
                pass
        self.hand_sync = {"frame": entry[0], "engine_seat": eng, "recognized": rec_key,
                          "engine": eng_key, "missing": missing, "extra": extra,
                          "in_sync": in_sync, "complete": complete}
        if in_sync:
            self.stats["hand_sync_ok"] += 1
        else:
            self.stats["hand_sync_mismatch"] += 1
        with open(self.hand_sync_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"written_at": datetime.now().isoformat(timespec="seconds"),
                                "recognized": rec_faces, "engine": eng_faces,
                                "missing": missing, "extra": extra,
                                "in_sync": in_sync, "complete": complete,
                                "frame": entry[0], "engine_seat": eng,
                                "evidence_frame": self.current_frame},
                               ensure_ascii=False) + "\n")
        self.stats["hand_sync_runs"] += 1

    def _ack_events(self):
        """把“引擎已消费到的事件序号”写回 引擎确认.jsonl（供 runner/监督器对齐）。"""
        try:
            path = Path(self.dir) / "事件流.jsonl"
            if not path.exists():
                return
            size = path.stat().st_size
            with path.open("rb") as f:
                f.seek(max(0, size - 8192))
                tail = f.read().decode("utf-8", errors="ignore")
            last_seq = 0
            for line in tail.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    last_seq = max(last_seq, int(json.loads(line).get("seq") or 0))
                except (json.JSONDecodeError, TypeError, ValueError):
                    continue
            if not last_seq or last_seq == getattr(self, "_acked_seq", 0):
                return
            self._acked_seq = last_seq
            ack = Path(self.dir) / "引擎确认.jsonl"
            with ack.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"engine": "ltk", "ack_seq": last_seq,
                                    "at": time.time()}, ensure_ascii=False) + "\n")
        except OSError:
            return

    def _resolve_stall(self):
        """引擎 pending 请求长时间不推进（缺目标的牌被丢弃等）→ abort 掉，
        避免整局引擎卡在某个请求上、之后所有事件都喂不进去。"""
        if not self.have_match or self.client is None:
            return
        try:
            pr = self.client.call("pending_request")["result"]
        except LtkError:
            return
        requests = pr.get("requests") or []
        if not requests:
            self._stall_since = None
            return
        now = time.monotonic()
        if getattr(self, "_stall_since", None) is None:
            self._stall_since = now
            return
        if now - self._stall_since < 6.0:
            return
        # 6 秒没有新事件推进：尝试 abort 掉积压请求，让引擎继续
        aborted = 0
        for row in requests:
            seat = row.get("seat")
            try:
                res = self.client.call("abort_pending", seat=seat,
                                       max_rounds=16)["result"]
                aborted += int(res.get("aborted") or 0)
            except LtkError as exc:
                self._err(f"stall abort failed: {exc}")
        self._stall_since = None
        self.stats["stall_aborts"] = self.stats.get("stall_aborts", 0) + 1
        if aborted:
            self._write_line(f"{self.current_clock_str} [SIM] 引擎卡死自愈："
                             f"abort {aborted} 个积压请求（保持状态对齐）")

    def _maybe_suggest(self):
        """SELF 有待决策请求时取只读 AI 建议写 AI建议.jsonl（不推进、不计 ai_steps）。"""
        if not self.have_match or self.client is None:
            return
        eng = self._eng_self_seat()
        if eng is None:
            self.stats["ai_suggest_skip_no_own_seat"] =                 self.stats.get("ai_suggest_skip_no_own_seat", 0) + 1
            if self.stats["ai_suggest_skip_no_own_seat"] <= 3:
                self._err(f"ai_suggest skip: own_seat 未知（own={self.own_seat}, "
                          f"rec2eng={self.rec2eng}）")
            return
        try:
            pr = self.client.call("pending_request")["result"]
        except LtkError:
            return
        req = next((r for r in (pr.get("requests") or ()) if r.get("seat") == eng), None)
        if not req:
            self.stats["ai_suggest_skip_no_req"] =                 self.stats.get("ai_suggest_skip_no_req", 0) + 1
            count = self.stats["ai_suggest_skip_no_req"]
            if count <= 5 or count % 200 == 0:
                seats = [(r.get("seat"), r.get("command"))
                         for r in (pr.get("requests") or ())]
                self._err(f"ai_suggest skip: 我方(eng={eng})无待决策请求; "
                          f"当前请求={seats}")
            return
        key = (self.current_frame, req.get("command"))
        if key in self.ai_suggest_seen:
            return
        self.ai_suggest_seen.add(key)
        try:
            if os.environ.get("SGS_ALGORITHM") == "1":
                from 算法包 import suggest as algorithm_suggest
                res = algorithm_suggest(self.client, eng)
            else:
                res = self.client.call("suggest_action", seat=eng)["result"]
        except LtkError as exc:
            self.stats["ai_suggest_error"] += 1
            self._err(f"suggest_action failed: {exc}")
            return
        if not res.get("ok"):
            self.stats["ai_suggest_none"] += 1
            return
        # 阶段一致性闸门：引擎建议的命令必须符合实机当前阶段，
        # 否则说明引擎/世界状态错位（例如弃牌阶段却建议发动主动技）→ 丢弃并记录。
        frame = self._read_raw_frame() or {}
        stage = str(frame.get("stage") or "")
        command = str(res.get("command") or "")
        allowed = {
            'PLAY': ('PlayCard', 'AskForUseCard', 'AskForUseActiveSkill',
                     'AskForSkillInvoke', 'ResponseCard', 'AskForCard'),
            'SELECT_TARGET': ('PlayCard', 'AskForUseCard', 'AskForUseActiveSkill'),
            'PROMPT_PANEL': ('AskForUseCard', 'AskForCard', 'AskForUseActiveSkill',
                             'AskForSkillInvoke', 'ResponseCard'),
            'SKILL_PROMPT': ('AskForSkillInvoke', 'AskForUseActiveSkill',
                             'AskForUseCard'),
            'DISCARD_SELECTION': ('DiscardCard',),
            'CARD_PICK': (),
            'MULLIGAN': (),
        }
        if stage in allowed and command not in allowed[stage]:
            self.stats["ai_suggest_stage_mismatch"] = \
                self.stats.get("ai_suggest_stage_mismatch", 0) + 1
            if self.stats["ai_suggest_stage_mismatch"] <= 10:
                self._write_line(f"{self.current_clock_str} [AI-SKIP] 阶段不一致："
                                 f"实机 {stage} / 引擎建议 {command}（丢弃，不喂给点击层）")
            return
        self._sync_hand()
        sync = self.hand_sync or {}
        if sync and not sync.get("in_sync") and sync.get("extra"):
            self.stats["ai_suggest_blocked_sync"] += 1
            return
        in_sync = bool(sync.get("in_sync", False))
        card = res.get("card") or {}
        cards_verified = False
        if in_sync:
            if card:
                key = (card.get("name"), self._suit_num(card.get("suit")), card.get("number"))
                cards_verified = key in (sync.get("recognized") or [])
            else:
                cards_verified = True
        pid2seat = self.pid2seat or {}
        targets = [self._disp_seat(pid2seat.get(pid, pid)) for pid in (res.get("targets") or [])]
        row = {
            "written_at": datetime.now().isoformat(timespec="seconds"),
            "clock": self.current_clock_str,
            "evidence_frame": self.current_frame,
            "command": res.get("command"),
            "kind": res.get("kind"),
            "player_id": res.get("player_id"),
            "engine_seat": eng,
            "seat": self._disp_seat(eng),
            "card": res.get("card"),
            "skill": res.get("skill"),
            "as_card": (res.get("card") or {}).get("name") if res.get("kind") == "skill" else None,
            "targets": targets,
            "target_player_ids": res.get("targets") or [],
            "cost_cards": res.get("cost_cards") or [],
            "button": res.get("button"),
            "value": res.get("value"),
            "reason": res.get("reason"),
            "hand_in_sync": in_sync,
            "cards_verified": cards_verified,
            "hand_frame": (sync or {}).get("frame"),
        }
        if cards_verified:
            self.stats["ai_suggest_cards_verified"] += 1
        with open(self.ai_suggest_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.stats["ai_suggestions"] += 1

    def _write_skill_jsonl(self, ev, info, modelled, targets):
        actor = info.get("owner") if info.get("owner") else getattr(ev, "rec_seat", ev.seat)
        self.skill_emitted_keys.add((info.get("skill"), actor))
        self.redirect_emitted_skills.add((info.get("skill"), actor))
        cost = info.get("cost_cards") or []
        self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                           "clock": self.current_clock_str, "frame": ev.seq,
                           "kind": "SKILL", "event": {
                               "kind": "skill",
                               "actor_seat": info.get("owner") if info.get("owner") else getattr(ev, "rec_seat", ev.seat),
                               "skill": info.get("skill"),
                               "cost_cards": cost,
                               "targets": targets,
                               "effect": None,
                               "source": "CONFIRMED",
                               "engine_modelled": modelled,
                               "trace": "ENGINE_SKILL" if modelled else "RECOGNITION_ONLY",
                               "evidence_frame": ev.seq}})

    def _load_skill_live(self):
        try:
            text = self.skill_live_path.read_text(encoding="utf-8")
        except OSError:
            return
        rows = []
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        self.skill_live_rows = rows

    def _role_to_seat(self, role):
        if role == "SELF":
            return self.own_seat
        own = self.own_seat
        if not own or role not in ("RIGHT", "TOP", "LEFT"):
            return None
        index = {"SELF": 0, "RIGHT": 1, "TOP": 2, "LEFT": 3}[role]
        return ((int(own) - 1 + index) % 4) + 1

    def _skill_seat(self, row):
        seat = row.get("seat")
        if seat:
            return int(seat)
        ev = row.get("event") or {}
        if ev.get("actor") == "SELF":
            if self.own_seat:
                return int(self.own_seat)
            vi = self.variant_info or {}
            if vi.get("seat"):
                return int(vi["seat"])
        general = ev.get("general")
        if general:
            for st, g in self.seat_general.items():
                if g == general:
                    return int(st)
        return None

    def _normalize_cost(self, cards):
        out = []
        for c in cards or []:
            if isinstance(c, dict) and c.get("name"):
                out.append({"name": c.get("name"), "suit": c.get("suit"),
                            "number": c.get("rank", c.get("number"))})
        return out

    def _emit_skill_live_events(self):
        """消费 worker 技能流：CONFIRMED 才出 SKILL；多帧同一次发动去重合并；流离尝试 force_skill。"""
        if not self.skill_live_rows:
            self._load_skill_live()
        if not self.skill_live_rows:
            return
        rows = []
        for r in self.skill_live_rows:
            ev = r.get("event") or {}
            if ev.get("status") != "CONFIRMED":
                continue
            kind = ev.get("event")
            if kind not in ("SKILL_USE", "CONVERSION", "SKILL_COST", "SKILL_REDIRECT", "SKILL_RESULT"):
                continue
            ev["_kind"], ev["_frame"], ev["_seat"] = kind, r.get("frame"), self._skill_seat(r)
            rows.append(ev)
        # 归属未知的记录：用最近的 SKILL_USE 行补 seat/general（CONVERSION 行常无 actor）
        uses = [e for e in rows if e.get("_kind") == "SKILL_USE" and e.get("_seat")]
        for e in rows:
            if e.get("_seat"):
                continue
            cand = [u for u in uses if abs((u.get("_frame") or 0) - (e.get("_frame") or 0)) <= 60]
            if cand:
                near = min(cand, key=lambda u: abs((u.get("_frame") or 0) - (e.get("_frame") or 0)))
                e["_seat"] = near.get("_seat")
                if not e.get("general"):
                    e["general"] = near.get("general")
                if e.get("_kind") == "CONVERSION":
                    e["skill"] = e.get("skill") or near.get("skill")
        rows.sort(key=lambda e: e.get("_frame") or 0)
        groups = []
        for e in rows:
            skill = e.get("skill")
            if e.get("_kind") == "CONVERSION" and not skill:
                virtual = ((e.get("payload") or {}).get("virtual") or {}).get("name")
                skill = "国色" if virtual == "乐不思蜀" else (virtual or "UNKNOWN")
                e["skill"] = skill
                e["_conversion_virtual"] = virtual
            if e.get("_kind") == "SKILL_REDIRECT":
                skill = skill or ((e.get("payload") or {}).get("redirect") or {}).get("skill")
            seat = e.get("_seat")
            frame = e.get("_frame") or 0
            if skill is None or seat is None:
                if e.get("_kind") in ("SKILL_USE", "CONVERSION", "SKILL_REDIRECT"):
                    self.stats["skill_seat_unknown"] += 1
                continue
            cur = groups[-1] if groups else None
            if (cur is None or cur["skill"] != skill or cur["seat"] != seat
                    or frame - cur["last_frame"] > 80
                    or frame == cur["last_frame"]):  # 同帧不同证据序列=独立记录，不合并
                cur = {"skill": skill, "seat": int(seat), "first_frame": frame,
                       "last_frame": frame, "rows": [], "cost": [], "targets": [],
                       "effect": [], "virtual": None, "materials": None}
                groups.append(cur)
            cur["last_frame"] = frame
            cur["rows"].append(e)
            if e.get("_kind") == "SKILL_COST":
                cards = self._normalize_cost((e.get("payload") or {}).get("cards"))
                for c in cards:
                    if c not in cur["cost"]:
                        cur["cost"].append(c)
            elif e.get("_kind") == "SKILL_REDIRECT":
                red = (e.get("payload") or {}).get("redirect") or {}
                seat_final = self._role_to_seat(red.get("to_target"))
                if seat_final and seat_final not in cur["targets"]:
                    cur["targets"].append(seat_final)
                cost = self._normalize_cost([red.get("cost_card")] if red.get("cost_card") else [])
                for c in cost:
                    if c not in cur["cost"]:
                        cur["cost"].append(c)
            elif e.get("_kind") == "SKILL_RESULT":
                txt = (e.get("payload") or {}).get("row_text")
                if txt:
                    cur["effect"].append(txt)
            if e.get("_conversion_virtual"):
                cur["virtual"] = e["_conversion_virtual"]
            elif skill == "国色" and not cur.get("virtual"):
                cur["virtual"] = "乐不思蜀"
            if skill == "国色":
                cur["materials"] = ["方块牌"]
        self.stats["skill_groups"] += len(groups)
        self.stats["skill_dedup_removed"] += max(0, len(rows) - len(groups))
        for g in groups:
            skill = g["skill"]
            cost = g["cost"]
            targets = g["targets"]
            modelled = False
            # 流离：费用+目标精确 → 尝试引擎执行
            if skill == "流离" and cost and targets:
                try:
                    res = self.client.call("force_skill", seat=g["seat"], skill="流离",
                                           cost_cards=cost, targets=targets,
                                           evidence_frame=g["first_frame"])["result"]
                    modelled = bool(res.get("ok"))
                except LtkError as exc:
                    self._err(f"force_skill liuli failed: {exc}")
            key = (skill, g["seat"])
            if key in self.redirect_emitted_skills:
                self.stats["skill_dedup_removed"] += 1
                continue
            if modelled:
                self.stats["skill_modelled"] += 1
                source, trace = "CONFIRMED", "ENGINE_SKILL"
            else:
                self.stats["skill_recognition_only"] += 1
                source, trace = "CONFIRMED", "RECOGNITION_ONLY"
            self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                               "clock": self.current_clock_str, "frame": g["first_frame"],
                               "kind": "SKILL", "event": {
                                   "kind": "skill", "actor_seat": g["seat"], "skill": skill,
                                   "cost_cards": cost or None, "targets": targets,
                                   "effect": g["effect"] or None, "source": source,
                                   "engine_modelled": modelled, "trace": trace,
                                   "virtual": g["virtual"],
                                   "materials": g.get("materials"),
                                   "evidence_frame": g["first_frame"]}})
            disp = f"{g['seat']}号位·{self.seat_general.get(g['seat']) or '?'}"
            suit_disp = {1: "♠", 2: "♥", 3: "♣", 4: "♦", "spade": "♠", "heart": "♥",
                         "club": "♣", "diamond": "♦"}
            cost_txt = "、".join(
                f"{c.get('name')}{suit_disp.get(c.get('suit'), '')}{c.get('number') if c.get('number') is not None else ''}"
                for c in (cost or [])) or "—"
            target_txt = "、".join(f"{t}号位" for t in (targets or [])) or "—"
            self._write_narrative(
                f"{self.current_clock_str} [SKILL] {disp} 发动【{skill}】"
                f"（来源=CONFIRMED；engine_modelled={'true' if modelled else 'false'}；"
                f"费用={cost_txt}；目标={target_txt}；证据帧={g['first_frame']}）")

    def _write_redirect_jsonl(self, ev, meta, modelled):
        self._write_jsonl({"written_at": datetime.now().isoformat(timespec="seconds"),
                           "clock": self.current_clock_str, "frame": ev.seq,
                           "kind": "REDIRECT", "event": {
                               "kind": "redirect", "actor_seat": ev.rec_seat,
                               "card": ev.card, "target_original": meta.get("target_original"),
                               "target_final": meta.get("target_final"),
                               "redirect_skill": meta.get("redirect_skill"),
                               "cost_cards": meta.get("cost_cards"),
                               "trace": "RECOGNITION_REDIRECT",
                               "engine_modelled": modelled}})

    def _try_deferred_correction(self, ev):
        """更正行到达：转移行优先；其余回填同演员+同牌面的 deferred 出牌。"""
        red_key = (getattr(ev, "rec_seat", ev.seat), face_key(ev.card),
                   getattr(ev, "rec_target_seat", ev.target_seat))
        if red_key in self.consumed_redirects:
            self.consumed_redirects.discard(red_key)
            return
        red_info = self.redirect_index.get(red_key)
        if red_info and ev.card:
            if self._try_redirect(ev, red_info):
                return
        hit = None
        for d in reversed(self.deferred_use):
            base = d["ev"]
            if base.seat == ev.seat and same_face(base.card, ev.card):
                hit = d
                break
        if hit is None:
            synth = RecEvent(seq=ev.seq, clock=ev.clock, time=ev.time, round=ev.round, phase=ev.phase,
                             kind="use_card", seat=ev.seat, general=ev.general, card=ev.card,
                             target_seat=ev.target_seat, target_general=ev.target_general, count=None,
                             damage=None, nature=None, text=ev.text, raw=ev.raw, feedable=True,
                             target_card=None, target_source="correction_line", ambiguous_targets=None)
            self.stats["correction_synthetic"] += 1
            self.feed_play(synth)
            return
        self.deferred_use.remove(hit)
        base = hit["ev"]
        base.target_seat = ev.target_seat
        base.target_general = ev.target_general
        base.target_source = "correction_line"
        self.stats["correction_merged"] += 1
        self.feed_play(base)

    def _expire_deferred(self, force=False):
        """缺目标事件缓冲：等待 hold_seconds（默认 0.8s）让后续证据/更正补齐。

        只有完整事件才会喂给引擎；到期仍不完整则记 PENDING（不进引擎）。
        """
        now = time.monotonic()
        while self.deferred_use:
            d = self.deferred_use[0]
            if not force and (now - d.get("at", now)) < self.hold_seconds:
                break
            self.deferred_use.pop(0)
            ev = d["ev"]
            name = (ev.card or {}).get("name")
            if ev.target_seat or name in SELF_TARGET_CARDS or name in ALL_TARGET_CARDS \
                    or ev.kind == "equip":
                # 证据已齐（或被排队）：直接按序喂
                ev.target_source = ev.target_source or "held_complete"
                self.feed_play(ev)
                continue
            target = self._lookup_correction(ev.seat, ev.card) if hasattr(
                self, "_lookup_correction") else None
            if target is not None:
                ev.target_seat = target
                ev.target_source = "held_correction"
                self.stats["held_merged"] = self.stats.get("held_merged", 0) + 1
                self.feed_play(ev)
                continue
            self.stats["held_timeout"] = self.stats.get("held_timeout", 0) + 1
            self._pending("missing_target",
                          f"{self.current_clock_str} [PENDING] {ev.seat}号位·"
                          f"{self.seat_general.get(ev.seat) or '?'} 使用【{(ev.card or {}).get('name')}】"
                          f"缺目标（{self.hold_seconds}s 缓冲后仍无证据），未喂入（证据帧={ev.seq}）")

    def _pending(self, reason, line):
        self.pending_reasons[reason] += 1
        m = re.search(r"(\d)号位", line)
        if m:
            self.current_pending_seat = int(m.group(1))
        self.stats["pending_total"] += 1
        is_mismatch = (reason.startswith("no_boundary") or reason.startswith("respond_no_window")
                       or reason.startswith("request_not_play") or reason.startswith("respond_unsupported"))
        # 同一段卡住时按 座位+原因 变化才写一行，其余交给 RESYNC，避免整屏“未对齐”
        sig = (getattr(self, "pending_sig", None))
        seat_now = getattr(self, "current_pending_seat", None)
        write_ok = (not is_mismatch) or sig is None or sig[0] != seat_now or sig[1] != reason.split(":")[0]
        if write_ok and is_mismatch and self.stats["pending_total"] % 2 == 1:
            write_ok = False  # 卡住段降噪：隔条写 PENDING，避免刷屏（RESYNC 仍逐次写）
        if write_ok:
            self._write_narrative(line)
        self.pending_sig = (seat_now, reason.split(":")[0])
        if is_mismatch:
            self.mismatch_streak += 1
        if self.mismatch_streak >= 3:
            self._resync(reason)

    def _resync(self, reason):
        """连续窗口不匹配：清掉识别覆盖不到的过期子请求并重锚到当前识别状态（不做 AI 动作）。"""
        if not self.have_match or self.client is None:
            return
        frame = self.current_frame
        rec_turn = getattr(self, "last_rec_turn", None)
        rec_phase = getattr(self, "last_rec_phase", None)
        if rec_turn is None or rec_phase is None:
            self._pending("resync_no_state",
                          f"{self.current_clock_str} [PENDING] 无法重锚：识别未给 turn/phase（证据帧={frame}）")
            self.mismatch_streak = 0
            return
        try:
            eng_turn = self.rec2eng.get(int(rec_turn), rec_turn) if self.rec2eng else rec_turn
            res = self.client.call("set_state", patch={
                "evidence_frame": frame, "clear_pending": True,
                "turn": eng_turn, "phase": rec_phase,
            })["result"]
            if res.get("ok"):
                self.resync_count += 1
                self.stats["resync"] += 1
                self._write_narrative(
                    f"{self.current_clock_str} [RESYNC] 重锚到 第{getattr(self, 'round_no', 1)}轮 "
                    f"{rec_turn}号位·{self.seat_general.get(rec_turn) or '待确认'} {rec_phase}"
                    f"（原因：模拟器子请求无识别依据（{reason}）；证据帧={frame}）")
                self.flush_engine_events()
                self._emit_corrections(res.get("corrections") or [])
                self.pending_sig = None  # 重锚后允许再写一条新的 PENDING（保持可读且不整屏）
        except LtkError as exc:
            self._err(f"resync failed: {exc}")
        self.mismatch_streak = 0

    def _load_live_subs(self):
        """增量读取 worker 写的“行号 → 子请求输入”映射。"""
        try:
            size = self.live_sub_path.stat().st_size
        except OSError:
            return
        if size == self._live_sub_size:
            return
        self._live_sub_size = size
        try:
            lines = self.live_sub_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        for line in lines:
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            try:
                self.live_subs[int(d.get("line") or 0)] = d
            except (TypeError, ValueError):
                continue

    def _try_abort_then_play(self, ev, targets):
        """子请求安全取消 → set_state 用识别 turn/phase 重锚 → 再试一次 confirmed_play。"""
        try:
            ab = self.client.call("abort_pending", seat=ev.seat, max_rounds=24)["result"]
        except LtkError as exc:
            self._err(f"abort_pending failed: {exc}")
            return False
        self.stats["abort_rounds"] += int(ab.get("aborted") or 0)
        if not ab.get("ok"):
            return False
        rec_turn = getattr(self, "last_rec_turn", None)
        rec_phase = getattr(self, "last_rec_phase", None)
        if rec_turn is not None and rec_phase is not None:
            try:
                self.client.call("set_state", patch={"evidence_frame": ev.seq,
                                                    "turn": rec_turn, "phase": rec_phase})
            except LtkError:
                pass
        seat2, la2 = self._advance_to(ev.seat, max_steps=3)
        if seat2 != ev.seat or not la2 or la2.get("command") not in ("PlayCard", "AskForUseCard"):
            return False
        try:
            res = self.client.call("confirmed_play", seat=ev.seat, card=ev.card,
                                   targets=targets, evidence_frame=ev.seq,
                                   max_steps=400, max_ms=800)["result"]
        except LtkError as exc:
            self._err(f"confirmed_play after abort failed: {exc}")
            return False
        if res.get("ok"):
            self.stats["fed_ok"] += 1
            self.stats["abort_play_ok"] += 1
            self.flush_engine_events()
            return True
        self.stats["abort_play_rejected"] += 1
        return False

    def _try_force_play(self, ev, targets):
        """识别确认的出牌直接走房间出牌入口结算（不依赖请求窗口、不用 AI）。"""
        if not ev.card:
            return False
        name = (ev.card or {}).get("name")
        if name in SELF_TARGET_CARDS:
            targets = [ev.seat]
        try:
            res = self.client.call("force_play", seat=ev.seat, card=ev.card,
                                   targets=targets or [], evidence_frame=ev.seq)["result"]
        except LtkError as exc:
            self._err(f"force_play failed: {exc}")
            return False
        if not res.get("ok"):
            self.stats["force_play_rejected"] += 1
            return False
        self.stats["force_play_ok"] += 1
        self.stats["fed_ok"] += 1
        if self.active_turn != ev.seat:
            if self.active_turn is not None:
                self._write_narrative(f"{self._disp(self.active_turn)} 回合结束（栈对齐；证据帧={ev.seq}）")
            self._write_narrative(f"{self._disp(ev.seat)} 回合开始（强制结算对齐；证据帧={ev.seq}）")
            self.active_turn = ev.seat
        name = (ev.card or {}).get("name") or "?"
        disp_targets = [self._disp_seat(t) for t in (targets or [])]
        self._write_narrative(f"{self.current_clock_str} [SIM] 强制结算（识别确认）：{self._disp(ev.seat)} "
                              f"使用【{name}】目标={disp_targets or '—'}（证据帧={ev.seq}）")
        self.flush_engine_events()
        return True

    def _try_live_sub(self, ev, pending_seat=None):
        """窗口对不上时，用识别侧同一帧的操作输入喂当前请求（不猜、不 AI）。"""
        line = int((ev.seq or 0) // 1000)
        entry = None
        for key in (line, line - 1, line - 2, line + 1):
            entry = self.live_subs.get(key)
            if entry:
                break
        if not entry:
            return False
        package = entry.get("input") or {}
        if not package or package.get("tentative"):
            return False
        seat = pending_seat
        if seat is None:
            probe_seat, _la = self._probe_pending()
            raw_seat = probe_seat or entry.get("seat")
            seat = self.rec2eng.get(int(raw_seat), int(raw_seat)) if raw_seat is not None else None
        if not seat:
            return False
        try:
            res = self.client.call("submit_input", seat=seat, input=package)["result"]
        except LtkError:
            return False
        if res.get("ok"):
            self.subrequest_fed += 1
            self.stats["subrequest_fed"] += 1
            self.flush_engine_events()
            return True
        self.stats["subrequest_rejected"] += 1
        return False

    def feed_play(self, ev):
        self.stats["feedable"] += 1
        name = (ev.card or {}).get("name")
        # 响应窗口：识别到“打出【X】响应…”不走出牌路径，交给 ltk AI 在响应请求里作答，
        # 引擎自己会产出 #ResponsePlayCard → 叙事“打出【X】响应”（这里不猜具体响应目标）
        if ev.kind == "respond":
            self.pending_respond = {
                "seat": ev.seat,
                "source": ev.target_seat,
                "card": (ev.target_card or {}).get("name"),
            }
            seat0, la0 = self._advance_to(ev.seat, max_steps=8)
            if seat0 != ev.seat or not la0:
                if self._try_live_sub(ev):
                    return
                # 先 abort 到该座位边界（响应请求常被前置子请求挡住）
                try:
                    self.client.call("abort_pending", seat=ev.seat, max_rounds=12)
                except LtkError:
                    pass
                seat0, la0 = self._advance_to(ev.seat, max_steps=3)
            if seat0 == ev.seat and la0 and la0.get("command") in RESPONSE_REQUESTS:
                try:
                    res = self.client.call("confirmed_respond", seat=ev.seat, card=ev.card,
                                           evidence_frame=ev.seq, max_steps=400, max_ms=600)["result"]
                except LtkError as exc:
                    res = {"ok": False, "error": str(exc)}
                if res.get("ok"):
                    self.stats["respond_fed"] += 1
                    self.stats["fed_ok"] += 1
                    self.flush_engine_events()
                    return
            # 引擎没有匹配的响应窗口：识别确认的响应牌直接注入响应入口（不猜目标）
            try:
                fr = self.client.call("force_respond", seat=ev.seat, card=ev.card,
                                      evidence_frame=ev.seq)["result"]
            except LtkError as exc:
                fr = {"ok": False, "error": str(exc)}
            if fr.get("ok"):
                self.stats["force_respond_ok"] += 1
                self.stats["respond_fed"] += 1
                self.stats["fed_ok"] += 1
                self._write_narrative(f"{self.current_clock_str} [SIM] 强制响应（识别确认）："
                                      f"{self._disp(ev.seat)} 打出【{name}】（证据帧={ev.seq}）")
                self.flush_engine_events()
                return
            self._pending("respond_no_window",
                          f"{self.current_clock_str} [PENDING] {self._disp(ev.seat)} "
                          f"打出【{name}】未对齐响应窗口（证据帧={ev.seq}）")
            return
        # 缺目标处理：装备牌本就不需要目标；自标牌默认对自己；全体目标牌允        # 缺目标处理：装备牌本就不需要目标；自标牌默认对自己；全体目标牌允许无显式目标；其余仍 PENDING（不猜）
        targets = []
        if ev.kind == "equip":
            targets = []
        elif ev.target_seat:
            targets = [ev.target_seat]
        elif name in SELF_TARGET_CARDS:
            targets = [ev.seat]
            self.stats["target_default_self"] += 1
        elif name not in ALL_TARGET_CARDS:
            if self._try_live_sub(ev):
                return
            self._pending("missing_target",
                          f"{self.current_clock_str} [PENDING] {ev.seat}号位·{self.seat_general.get(ev.seat) or '?'} "
                          f"使用【{name}】缺目标，未喂入（识别侧待补目标；证据帧={ev.seq}）")
            return
        seat, la = self._advance_to(ev.seat)
        if seat != ev.seat or not la:
            if self._try_live_sub(ev, pending_seat=seat if seat != ev.seat else None):
                return
            if self._try_abort_then_play(ev, targets):
                return
            if self._try_force_play(ev, targets):
                return
            sub = self.subrequests.get(ev.seq)
            if sub and sub.get("input"):
                try:
                    raw = sub.get("seat")
                    e_seat = self.rec2eng.get(int(raw), int(raw)) if raw is not None else ev.seat
                    r = self.client.call("submit_input", seat=e_seat,
                                         input=sub["input"])["result"]
                except LtkError as exc:
                    r = {"ok": False, "error": str(exc)}
                if r.get("ok"):
                    self.subrequest_fed += 1
                    self.stats["subrequest_fed"] += 1
                    self.flush_engine_events()
                    return
            self._pending("no_boundary",
                          f"{self.current_clock_str} [PENDING] {ev.seat}号位·{self.seat_general.get(ev.seat) or '?'} "
                          f"出牌【{name}】未对齐模拟器请求窗口（证据帧={ev.seq}）")
            return
        if la.get("command") not in ("PlayCard", "AskForUseCard"):
            if self._try_live_sub(ev, pending_seat=seat):
                return
            if self._try_abort_then_play(ev, targets):
                return
            if self._try_force_play(ev, targets):
                return
            self._pending(f"request_not_play:{la.get('command')}",
                          f"{self.current_clock_str} [PENDING] {ev.seat}号位·"
                          f"{self.seat_general.get(ev.seat) or '?'} 出牌【{name}】当前请求="
                          f"{la.get('command')}，未喂入/不推进（证据帧={ev.seq}）")
            return
        try:
            res = self.client.call("confirmed_play", seat=ev.seat, card=ev.card,
                                   targets=targets, evidence_frame=ev.seq, max_steps=400, max_ms=800)["result"]
        except LtkError as exc:
            self.stats["feed_errors"] += 1
            self._err(f"confirmed_play failed: {exc}")
            return
        if res.get("ok"):
            self.stats["fed_ok"] += 1
            self.flush_engine_events()
        else:
            self.stats["feed_rejected"] += 1
            self._pending(f"confirmed_rejected:{res.get('error')}",
                          f"{self.current_clock_str} [PENDING] {ev.seat}号位·"
                          f"{self.seat_general.get(ev.seat) or '?'} 出牌【{name}】未能进结算："
                          f"{res.get('error')}（证据帧={ev.seq}）")

    # -- 事件处理 ----------------------------------------------------------
    def handle_event(self, ev):
        self.stats[f"event_{ev.kind}"] += 1
        self.current_frame = ev.seq
        if self.have_match and self.client is not None:
            try:
                self.client.call("mark_frame", frame=ev.seq)
            except LtkError:
                pass
        if ev.kind == "game_start":
            if self.have_match:
                self._reset_match()
            else:
                self.pending_game_start = True
                self.first_rec_seat = None
                self.rec2eng, self.eng2rec = {}, {}
                self.bootstrap_started = False
            # 识别到游戏开始：写唯一一条游戏开始叙事行（四将来自识别，未知写待确认）
            names = [self.seat_general.get(s) or "待确认" for s in range(1, 5)]
            self._write_narrative("游戏开始：" + "、".join(f"{i}号位·{n}" for i, n in enumerate(names, 1)))
            self.narrative_armed = True
            self.seen_narr = set()
            self.round_no = 1
            self.active_turn = None
            self.suppress_bootstrap = False
            self._write_bootstrap_first_turn()
            return
        if (not self.have_match and self.pending_game_start
                and ev.kind in ("turn_start", "phase") and ev.seat):
            if self.first_rec_seat is None:
                self._build_seat_maps(ev.seat)
            if self._try_start():
                self.bootstrap_started = True
                self.round_no = 1
                self.active_turn = None
                self.suppress_bootstrap = False
                if not getattr(self, "wrote_first_turn", False):
                    self._write_bootstrap_first_turn()
        if not self.have_match:
            if not self._try_start():
                self.stats["pending_no_match"] += 1
                if self.stats["pending_no_match"] <= 20:
                    self._write_line(f"{self.current_clock_str} [PENDING] 四将尚未识别齐，事件仅记录未喂入"
                                     f"（{ev.kind}；证据帧={ev.seq}）")
                return
        if self.have_match and self.rec2eng:
            # 识别座位 → 引擎座位（喂入/请求/校正统一用引擎座位，叙事显示再映射回识别号位）
            if ev.seat is not None:
                ev.rec_seat = ev.seat
                ev.seat = self.rec2eng.get(ev.seat, ev.seat)
            if ev.target_seat is not None:
                ev.rec_target_seat = ev.target_seat
                ev.target_seat = self.rec2eng.get(ev.target_seat, ev.target_seat)
        if ev.kind == "turn_start" and ev.seat:
            self.last_rec_turn = self._disp_seat(ev.seat)
            self._set_state({"evidence_frame": ev.seq, "turn": ev.seat})
        elif ev.kind == "phase" and ev.seat:
            phase = None
            for key, val in (("准备阶段", "PREPARE"), ("判定阶段", "JUDGE"), ("摸牌阶段", "DRAW"),
                             ("出牌阶段", "PLAY"), ("弃牌阶段", "DISCARD"), ("结束阶段", "FINISH")):
                if key in (ev.phase or "") or key in ev.text:
                    phase = val
                    break
            if phase:
                self.last_rec_phase = phase
                self._set_state({"evidence_frame": ev.seq, "turn": ev.seat, "phase": phase})
        elif ev.kind == "draw" and ev.seat and ev.count:
            base = 2 if ev.count >= 2 else ev.count
            try:
                res = self.client.call("engine_draw", seat=ev.seat, n=base, evidence_frame=ev.seq,
                                       max_steps=300, max_ms=500)["result"]
                self.stats["engine_draw_calls"] += 1
                if res.get("drew") == ev.count:
                    self.stats["engine_draw_matched"] += 1
                else:
                    self.stats["engine_draw_mismatch"] += 1
            except LtkError as exc:
                self._err(f"engine_draw failed: {exc}")
        elif ev.kind == "damage" and ev.seat and hasattr(self, "last_redirect"):
            lr = getattr(self, "last_redirect", None)
            if lr:
                lr["left"] = lr.get("left", 40) - 1
                if lr["left"] <= 0:
                    lr = None
                    self.last_redirect = None
            if lr and lr.get("final_rec") == self._disp_seat(ev.seat):
                nature = ev.nature or "普通"
                self._write_narrative(
                    f"{self.current_clock_str} [SIM] 结算（识别确认）：{self._disp(ev.seat)} 受到{ev.damage or '?'}点"
                    f"{nature}伤害（来自 {self._disp(lr.get('actor'))} 的【{(lr.get('card') or {}).get('name')}】；"
                    f"ENGINE_MODELLED=false；证据帧={ev.seq}）")
                self.stats["redirect_result_lines"] += 1
                self.last_redirect = None
        elif ev.kind == "death" and ev.seat:
            self._set_state({"evidence_frame": ev.seq,
                             "players": {str(ev.seat): {"hp": 0, "alive": False}}})
        elif ev.kind == "correction_use":
            self.stats["event_correction_use"] += 1
            self._try_deferred_correction(ev)
        elif ev.kind == "correction_respond":
            self.stats["event_correction_respond"] += 1
            self.pending_respond = {"seat": ev.seat, "source": ev.target_seat,
                                    "card": (ev.target_card or {}).get("name")}
            self.stats["correction_merged"] += 1
        elif ev.kind in PLAYABLE_USES and ev.seat and ev.card:
            self.recognized_plays += 1
            name = (ev.card or {}).get("name")
            if self.deferred_use:
                # 已有不完整事件在等证据：后续出牌按顺序排队，保证引擎消费顺序正确
                self.deferred_use.append({"ev": ev, "line": self.line_seq,
                                          "at": time.monotonic(), "queued": True})
                return
            if ev.kind == "use_card" and not ev.target_seat \
                    and name not in SELF_TARGET_CARDS and name not in ALL_TARGET_CARDS:
                # 1) 先尝试用整份日志里的“更正”行回填（两遍处理，--from-start 高可喂率）
                target = self._lookup_correction(ev.seat, ev.card)
                if target is not None:
                    ev.target_seat = target
                    ev.target_source = "correction_prepass"
                    self.stats["correction_merged"] += 1
                    self.feed_play(ev)
                else:
                    # 2) 暂存等待后续“更正”行（约 8–10 秒 / 40 行窗口），到期再 PENDING
                    self.deferred_use.append({"ev": ev, "line": self.line_seq, "at": time.monotonic()})
                return
            self.feed_play(ev)

    def _set_state(self, patch):
        try:
            res = self.client.call("set_state", patch=patch)["result"]
            self._emit_corrections(res.get("corrections") or [])
        except LtkError as exc:
            self._err(f"set_state failed: {exc}")

    # -- 主循环 ------------------------------------------------------------
    def run(self):
        log_path = self.dir / getattr(self, "rec_log_file", "逐条日志.txt")
        try:
            pos = 0 if self.from_start else log_path.stat().st_size
        except OSError:
            pos = 0
        start_time = time.time()
        deadline = start_time + self.max_seconds if self.max_seconds else None
        tail = b""
        last_anchor = 0.0
        print(f"[live] tail {log_path} from offset {pos}"
              f"{' (from-start)' if self.from_start else ''}; 引擎日志={self.log_path}", flush=True)
        try:
            while True:
                if deadline and time.time() > deadline:
                    break
                chunk = b""
                try:
                    with open(log_path, "rb") as f:
                        f.seek(pos)
                        chunk = f.read()
                        pos = f.tell()
                except OSError:
                    pass
                self._load_live_subs()
                if chunk:
                    data = tail + chunk
                    try:
                        text = data.decode("utf-8")
                        tail = b""
                    except UnicodeDecodeError:
                        cut = data.rfind(b"\n")
                        if cut < 0:
                            tail = data
                            continue
                        text = data[:cut + 1].decode("utf-8", errors="replace")
                        tail = data[cut + 1:]
                    for line in text.split("\n"):
                        if not line.strip():
                            continue
                        t0 = time.perf_counter()
                        try:
                            self.line_seq += 1
                            evs, self.prev_clock = parse_recognized_lines(
                                [line], start_seq=self.line_seq * 1000, prev_clock=self.prev_clock)
                            self.recent_lines.append(line)
                            for ev in evs:
                                self.stats["lines"] += 1
                                if ev.clock is not None:
                                    self.current_clock_str = _fmt_clock(ev.clock)
                                m = re.search(r"证据帧\s*(\d+)", line)
                                if m:
                                    self.worker_frame = int(m.group(1))
                                # 持久累积“座位→武将”，避免 recent_lines 窗口滚动后
                                # 四将永远凑不齐（引擎无法开局 → 实机没有 AI 建议）。
                                if getattr(ev, 'seat', None) and getattr(ev, 'general', None):
                                    try:
                                        self.seat_general.setdefault(int(ev.seat), ev.general)
                                    except (TypeError, ValueError):
                                        pass
                                self.handle_event(ev)
                                self._sync_hand()
                                self._maybe_suggest()
                        except Exception as exc:  # noqa: BLE001
                            self._err(f"line failed: {exc} | {line[:160]}\n{traceback.format_exc(limit=4)}")
                        dt_ms = (time.perf_counter() - t0) * 1000
                        self.perf.append(dt_ms)
                        if dt_ms > 500:
                            self._err(f"slow line {dt_ms:.0f}ms: {line[:160]}")
                        if time.time() - last_anchor > 0.5:
                            self.apply_anchor()
                            last_anchor = time.time()
                        if self.line_delay:
                            time.sleep(self.line_delay)
                    self.flush_engine_events()
                    self._expire_deferred()
                    self._maybe_suggest()
                    self._resolve_stall()
                    self._ack_events()
                    # 空闲心跳：大厅/等待开局时没有日志可读，也要让监督器看到“活着”。
                    if time.time() - getattr(self, '_last_beat', 0.0) > 10.0:
                        self._last_beat = time.time()
                        self._write_line(f"{self.current_clock_str} [IDLE] "
                                         f"等待识别日志（引擎在线，已处理 {self.stats.get('lines', 0)} 行）")
                else:
                    if time.time() - last_anchor > 0.5:
                        self.apply_anchor()
                        last_anchor = time.time()
                    time.sleep(self.poll_interval)
        except KeyboardInterrupt:
            print("\n[live] interrupted, finalizing", flush=True)
        return self.finalize(start_time)

    def finalize(self, start_time):
        try:
            self._emit_skill_live_events()
        except Exception as exc:  # noqa: BLE001
            self._err(f"skill_live emit failed: {exc}")
        try:
            self._expire_deferred(force=True)
        except Exception:  # noqa: BLE001
            pass
        elapsed = time.time() - start_time
        perf = sorted(self.perf)
        summary = {
            "session": str(self.dir),
            "elapsed_s": round(elapsed, 2),
            "lines_processed": self.stats.get("lines", 0),
            "engine_events": self.stats.get("engine_events", 0),
            "anchors": self.stats.get("anchors", 0),
            "corrections": self.stats.get("corrections", 0),
            "matches": self.stats.get("matches", 0),
            "fed_ok": self.stats.get("fed_ok", 0),
            "coverage": {
                "recognized_plays": self.recognized_plays,
                "fed_ok": self.stats.get("fed_ok", 0),
                "engine_action_coverage": round(self.stats.get("fed_ok", 0) / max(1, self.recognized_plays), 3),
                "pending_total": self.stats.get("pending_total", 0),
                "resync": self.resync_count,
            },
            "pending_missing_target": self.pending_reasons.get("missing_target", 0),
            "pending_no_boundary": (self.pending_reasons.get("no_boundary", 0)
                                    + self.pending_reasons.get("respond_no_window", 0)),
            "deferred_pending": len(self.deferred_use),
            "correction_merged": self.stats.get("correction_merged", 0),
            "correction_synthetic": self.stats.get("correction_synthetic", 0),
            "feed_rejected": self.stats.get("feed_rejected", 0),
            "engine_events_seen": self.stats.get("engine_events", 0),
            "line_ms_avg": round(sum(perf) / len(perf), 2) if perf else None,
            "line_ms_avg_warm": round(sum(perf[3:]) / len(perf[3:]), 2) if len(perf) > 3 else None,
            "line_ms_p95": round(perf[int(len(perf) * 0.95) - 1], 2) if perf else None,
            "line_ms_max": round(perf[-1], 2) if perf else None,
            "e2e_latency_estimate_ms": (round(sum(perf[3:]) / len(perf[3:]) + self.poll_interval * 1000, 2)
                                        if len(perf) > 3 else None),
            "errors": self.stats.get("errors", 0),
            "engine_log_lines": sum(1 for _ in open(self.log_path, encoding="utf-8")) if self.log_path.exists() else 0,
            "correction_detail_file": str(self.correction_path),
            "log_file": str(self.log_path),
            "jsonl_file": str(self.jsonl_path),
            "pending_reasons": dict(self.pending_reasons),
            "deck_audit": self.deck_audit,
            "phantom_events": self.stats.get("phantom_events", 0),
            "ai_steps": self.stats.get("ai_steps", 0),
            "respond_fed": self.stats.get("respond_fed", 0),
            "stats": dict(self.stats),
        }
        try:
            self._write_line(f"# ==== live 摘要 elapsed={summary['elapsed_s']}s lines={summary['lines_processed']} "
                             f"engine_events={summary['engine_events']} anchors={summary['anchors']} "
                             f"fed_ok={summary['fed_ok']} pending={summary['pending_missing_target'] + summary['pending_no_boundary']} "
                             f"line_ms_avg={summary['line_ms_avg']} p95={summary['line_ms_p95']} ====")
        except OSError:
            pass
        summary_path = self.out / "模拟引擎运行摘要.json"
        try:
            summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
        # 原始模式：连引擎内部通知/请求/回复日志一起落盘（不经任何格式化）
        if self.raw_dump_path is not None and self.client is not None:
            try:
                raw_log = self.client.export_log().get("log") or []
                target = self.raw_dump_path.parent / "引擎原始内部日志.jsonl"
                with target.open("w", encoding="utf-8") as f:
                    for row in raw_log:
                        f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except LtkError:
                pass
        print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
        return summary


def run_live(session_dir, from_start=False, max_seconds=None, line_delay=0.0, out_dir=None,
             verbose=False, allow_ai=False, subrequest_file=None, log_file=None, raw_dump=None,
             hold_seconds=0.8):
    live = LiveShadow(session_dir, from_start=from_start, max_seconds=max_seconds,
                      line_delay=line_delay, out_dir=out_dir, verbose=verbose, allow_ai=allow_ai,
                      subrequest_file=subrequest_file, log_file=log_file, raw_dump=raw_dump,
                      hold_seconds=hold_seconds)
    try:
        return live.run()
    finally:
        if live.client is not None:
            live.client.close()


# --------------------------------------------------------------------- main

def probe_pending_client(client):
    for seat in range(1, 5):
        try:
            la = client.legal_actions(seat=seat)
        except LtkError:
            continue
        if la.get("pending"):
            return seat, la
    return None, None


def _probe_attempt(client, resolved, seat, skill_name, skill_id, target_pid, seed):
    gen_ids = [resolved[s]["fk_id"] for s in range(1, 5)]
    nm = client.new_match(seed=seed, generals=gen_ids)
    client.import_full_state({"generals_by_seat": {str(s): gen_ids[s - 1] for s in range(1, 5)},
                              "hp_by_seat": {}})
    attempt = {"new_match_ok": bool(nm.get("ok")), "target_player_id": target_pid}
    la, reached = None, False
    for _ in range(220):
        s_now, la_now = probe_pending_client(client)
        if s_now is None:
            break
        if s_now == seat and la_now.get("command") == "PlayCard":
            la, reached = la_now, True
            break
        try:
            client.apply(seat=s_now, action={"kind": "ai"})
        except LtkError:
            break
    attempt["reached_play_window"] = reached
    if not reached:
        return attempt
    ui = la.get("ui_candidates") or {}
    buttons = [b if isinstance(b, str) else b.get("id") for b in (ui.get("skills") or [])]
    attempt["skill_button_present"] = skill_id in buttons or skill_name in buttons
    attempt["ui_skill_buttons"] = buttons[:20]
    if not attempt["skill_button_present"]:
        return attempt
    before = client.call("export_events", since=0)["result"]["seq"]
    state0 = client.observe(full=True)["state"]
    pid2seat = {r["player_id"]: r["seat"] for r in state0.get("seat_order") or []}
    targets = [target_pid] if target_pid is not None else []
    try:
        res = client.apply(seat=seat, action={"kind": "use_skill", "skill": skill_id,
                                              "cards": [], "targets": targets})
        attempt["apply_ok"] = bool(res.get("ok"))
    except LtkError as exc:
        attempt["error"] = str(exc)
        return attempt
    for _ in range(24):
        s2, _la2 = probe_pending_client(client)
        if s2 is None:
            break
        try:
            client.apply(seat=s2, action={"kind": "ai"})
        except LtkError:
            break
    ev = client.call("export_events", since=before)["result"]
    keep = []
    for e in ev.get("events") or []:
        if e.get("kind") != "skill":
            continue
        if e.get("skill") == skill_id or e.get("skill_zh") == skill_name:
            keep.append({k: e.get(k) for k in ("seq", "skill", "skill_zh", "from", "targets", "cost",
                                               "cost_window", "effects_window", "source")})
    effects, costs = [], []
    for k in keep:
        effects.extend(k.get("effects_window") or [])
        costs.extend(k.get("cost_window") or [])
    attempt["skill_events"] = keep
    attempt["effect_summary"] = _effect_text(effects, pid2seat) or "—"
    attempt["cost_summary"] = _cost_text(costs, pid2seat) or "—"
    attempt["targets_seat"] = [pid2seat.get(t, t) for t in targets]
    attempt["ok"] = bool(keep) and attempt["effect_summary"] != "—"
    return attempt


def run_skill_probe_scene(client, resolved, seat, skill_name):
    """独立新局：AI 推进到目标座位出牌窗口，按 SkillButton 主动发动指定技能并尝试目标。

    主动技的目标通常在选中技能后才启用；这里按座次逐候选目标重开新局尝试（每阶段限一次），
    直到捕获到“发动 + 费用/效果（伤害）”的事件窗口。仅验证模拟器事件产物，不代表录像里实际发动过。
    """
    info = resolved.get(seat) or {}
    owned = {sk.get("name"): sk.get("id") for sk in info.get("skills") or []}
    skill_id = owned.get(skill_name)
    out = {"skill": skill_name, "skill_id": skill_id, "seat": seat, "general": info.get("name")}
    if not skill_id:
        out.update(ok=False, reason="该座位武将技能表中没有此技能")
        return out
    # 候选目标：先取一局的 player_id→seat 映射
    nm = client.new_match(seed=7, generals=[resolved[s]["fk_id"] for s in range(1, 5)])
    st = client.observe(full=True)["state"]
    seat_order = st.get("seat_order") or []
    actor_pid = next((r["player_id"] for r in seat_order if r["seat"] == seat), None)
    candidates = [r["player_id"] for r in seat_order if r["player_id"] != actor_pid]
    out["candidate_targets_player_ids"] = candidates
    attempts = []
    best = None
    for i, pid in enumerate(candidates[:4]):
        try:
            att = _probe_attempt(client, resolved, seat, skill_name, skill_id, pid, seed=7 + i)
        except LtkError as exc:
            att = {"error": str(exc), "target_player_id": pid}
        attempts.append(att)
        if att.get("ok"):
            best = att
            break
        if best is None and att.get("skill_events"):
            best = att
    out["attempts"] = attempts
    if best:
        out.update({k: best.get(k) for k in ("ok", "skill_events", "effect_summary", "cost_summary",
                                            "targets_seat", "ui_skill_buttons", "reached_play_window")})
        out["reason"] = ("已产出“发动+费用/目标/结果”事件窗口" if best.get("ok")
                         else "已产出技能事件，但未捕获费用/伤害窗口")
    else:
        last = attempts[-1] if attempts else {}
        out.update(ok=False, reason="所有候选目标尝试均未能产出该技能事件",
                   last_attempt=last)
    return out


def run_one(session_key: str, session_name: str, max_events=None):
    print(f"[shadow] === {session_key} {session_name}", flush=True)
    client, events, obs_info, meta = build_session(session_key, session_name, max_events=max_events)
    try:
        probe_skills = []
        probe_seat = None
        for seat, info in meta["resolved"].items():
            names = {sk.get("name") for sk in info.get("skills") or []}
            if "强袭" in names:
                probe_skills = ["强袭"]
                probe_seat = seat
                break
        run = ShadowRun(client, session_name, meta["resolved"], events, obs_info, meta.get("own_seat"),
                        probe_skills=probe_skills, probe_seat=probe_seat)
        run_stat = run.run()
        analysis = analyze_events(client, run_stat, meta["resolved"], meta["seat_general"], events=events)
        evidence = correlate_skill_evidence(events, meta["resolved"], meta["seat_general"], analysis["skills"])
        probe_scene = []
        for name in ["强袭"]:
            seat = next((s for s, i2 in meta["resolved"].items()
                         if any(sk.get("name") == name for sk in i2.get("skills") or [])), None)
            if seat:
                try:
                    probe_scene.append(run_skill_probe_scene(client, meta["resolved"], seat, name))
                except (LtkError, Exception) as exc:  # noqa: BLE001
                    probe_scene.append({"skill": name, "seat": seat, "ok": False, "error": str(exc)})
        analysis["skill_probe_scene"] = probe_scene
        meta_out = dict(meta)
        meta_out.pop("resolved", None)
        meta_out.pop("seat_general", None)
        payload = {
            "schema": "ltk-shadow-match/1.0",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "session": meta_out,
            "resolved": {str(k): v for k, v in meta["resolved"].items()},
            "run": {k: (dict(v) if isinstance(v, Counter) else v) for k, v in run_stat.items()},
            "analysis": analysis,
            "skill_evidence": evidence,
        }
        REPORTS.mkdir(parents=True, exist_ok=True)
        jpath = REPORTS / f"shadow_match_{session_key}.json"
        mpath = REPORTS / f"shadow_match_{session_key}.md"
        jpath.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf8")
        mpath.write_text(render_report(session_key, meta, run_stat, analysis, evidence,
                                       {"json": str(jpath)}), encoding="utf8")
        print(f"[shadow] wrote {mpath}")
        print(f"[shadow] summary: confirmed_play_ok={run_stat['confirmed_play_ok']} "
              f"corrections={analysis['correction_count']} pending={analysis['pending_count']} "
              f"skills={len(analysis['skills'])} after={sum(run_stat['after'].values())}/"
              f"{sum(run_stat['after_total'].values())}")
        return payload
    finally:
        client.close()


def _parse_args(argv):
    opts = {"session": "all", "max_events": None, "live": None, "from_start": False,
            "max_seconds": None, "line_delay": 0.0, "out_dir": None, "demo": None, "verbose": False, "allow_ai": False, "subrequest_file": None}
    i = 0
    while i < len(argv):
        a = argv[i]
        nxt = argv[i + 1] if i + 1 < len(argv) else None
        if a == "--session" and nxt:
            opts["session"] = nxt; i += 2
        elif a == "--max-events" and nxt:
            opts["max_events"] = int(nxt); i += 2
        elif a == "--live" and nxt:
            opts["live"] = nxt; i += 2
        elif a == "--from-start":
            opts["from_start"] = True; i += 1
        elif a in ("--verbose", "-v"):
            opts["verbose"] = True; i += 1
        elif a == "--allow-ai":
            opts["allow_ai"] = True; i += 1
        elif a == "--subrequest-file":
            opts["subrequest_file"] = sys.argv[i + 1]; i += 2
        elif a == "--log-file":
            opts["log_file"] = nxt; i += 2
        elif a == "--raw-dump":
            opts["raw_dump"] = nxt; i += 2
        elif a == "--hold-seconds":
            opts["hold_seconds"] = float(nxt); i += 2
        elif a == "--max-seconds" and nxt:
            opts["max_seconds"] = float(nxt); i += 2
        elif a == "--line-delay" and nxt:
            opts["line_delay"] = float(nxt); i += 2
        elif a == "--out-dir" and nxt:
            opts["out_dir"] = nxt; i += 2
        elif a == "--demo" and nxt:
            opts["demo"] = nxt; i += 2
        else:
            print(f"忽略未知参数: {a}")
            i += 1
    return opts


def run_demo(session_key, seconds=30.0, line_delay=0.2):
    """30 秒 smoke 演示：把一段已录制日志“逐行喂”给 live 模式，证明引擎日志实时增长。

    为了不动只读的录制目录，演示在 ltk引擎/_live_demo/ 下构造一份会话副本：
      - 逐条日志.txt 先为空，后台线程按 line_delay 逐行追加（模拟 worker 正在写）；
      - latest-runner.json 用录制会话里第一个 PLAY 帧做静态识别状态（模拟实时识别状态）。
    """
    src = RECORDS / DEFAULT_SESSIONS[session_key] if session_key in DEFAULT_SESSIONS else Path(session_key)
    demo = ROOT / "ltk引擎" / "_live_demo"
    demo.mkdir(parents=True, exist_ok=True)
    raw = (src / "逐条日志.txt").read_bytes().decode("utf-8-sig", errors="replace")
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    (demo / "逐条日志.txt").write_text("", encoding="utf-8")
    # 采样一批中有信息的 PLAY/SKILL 帧，喂日志时同步更新 latest-runner.json（模拟 worker 持续写状态）
    anchor_frames = []
    obs = src / "observations.jsonl"
    if obs.exists():
        with obs.open(encoding="utf-8") as f:
            for line in f:
                try:
                    o = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if o.get("stage") in ("PLAY", "SKILL_PROMPT", "DISCARD_SELECTION") \
                        and (o.get("state_sync") or {}).get("observable_state"):
                    anchor_frames.append(o)
        if len(anchor_frames) > 24:
            step = max(1, len(anchor_frames) // 24)
            anchor_frames = anchor_frames[::step][:24]
    if anchor_frames:
        (demo / "latest-runner.json").write_text(json.dumps({"frame": anchor_frames[0]}, ensure_ascii=False),
                                                encoding="utf-8")

    def feeder():
        target = demo / "逐条日志.txt"
        n = max(1, len(lines))
        for i, ln in enumerate(lines):
            with open(target, "a", encoding="utf-8") as f:
                f.write(ln + "\n")
            if anchor_frames:
                k = min(len(anchor_frames) - 1, int((i + 1) * len(anchor_frames) / n))
                (demo / "latest-runner.json").write_text(
                    json.dumps({"frame": anchor_frames[k]}, ensure_ascii=False), encoding="utf-8")
            time.sleep(line_delay)

    th = threading.Thread(target=feeder, daemon=True)
    th.start()
    print(f"[demo] 录制会话 {src.name}: 共 {len(lines)} 行，按 {line_delay}s/行 喂入 {demo}", flush=True)
    summary = run_live(demo, from_start=True, max_seconds=seconds, line_delay=0.0, out_dir=demo)
    # 演示证据：引擎日志增长 + 样例尾
    log = demo / LIVE_LOG_NAME
    all_lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    print(f"[demo] 引擎日志行数={len(all_lines)} 文件={log}")
    sample = [ln for ln in all_lines if "[SIM]" in ln][-12:] or all_lines[-8:]
    narrative = demo / "模拟引擎日志_叙事版.txt"
    narrative_lines = narrative.read_text(encoding="utf-8").splitlines() if narrative.exists() else []
    skill_sample = [ln for ln in narrative_lines if "发动【" in ln][:20]
    print("[demo] 中文引擎日志样例（尾 12 行）：")
    for ln in sample:
        print("   ", ln)
    REPORTS.mkdir(parents=True, exist_ok=True)
    report = REPORTS / f"shadow_live_smoke_{session_key}.md"
    md = [
        f"# 影子对局 live 模式 smoke 演示：{session_key}",
        "",
        f"- 方式：把录制会话 `{src.name}` 的 逐条日志.txt 逐行（{line_delay}s/行）喂给 `--live` 模式；"
        f"latest-runner.json 同步用录制的识别状态帧更新。",
        f"- 时长：{summary['elapsed_s']}s；处理识别行 {summary['lines_processed']}；"
        f"引擎事件 {summary['engine_events']}；锚点校正 {summary['anchors']}；"
        f"SIM_CORRECTION {summary['corrections']}；成功喂入出牌 {summary['fed_ok']}；"
        f"缺目标 PENDING {summary['pending_missing_target']}；请求窗口未对齐 PENDING {summary['pending_no_boundary']}",
        f"- 延迟：单行处理均值 {summary['line_ms_avg_warm']}ms（warm）/ p95 {summary['line_ms_p95']}ms / "
        f"max {summary['line_ms_max']}ms；端到端估计（含 150ms 轮询）≈ {summary['e2e_latency_estimate_ms']}ms",
        f"- 引擎日志实时增长到 {len(all_lines)} 行（叙事版 {len(narrative_lines)} 行）：`{log}` / `{narrative}`"
        f"（结构化事件：`{demo / LIVE_JSONL_NAME}`）",
        f"- 请求窗口未对齐原因统计：{json.dumps(summary.get('pending_reasons') or {}, ensure_ascii=False)}",
        "",
        "## 中文引擎日志样例（含技能/伤害/回合）",
        "```",
    ]
    md += skill_sample + [""] + sample
    md += ["```", "",
           "## 说明",
           "- 演示用副本目录 `_live_demo/`，未写入只读录制目录；真实实机使用时直接 "
           "`--live <worker 正在写的会话目录>` 即可，引擎日志会写到该目录下。",
           "- PENDING 表示识别日志缺目标或模拟器请求窗口未对齐，保持不猜。",
           ""]
    report.write_text("\n".join(md), encoding="utf-8")
    print(f"[demo] 证据报告: {report}")
    return {"summary": summary, "engine_log_lines": len(all_lines), "demo_dir": str(demo), "report": str(report)}


def main():
    opts = _parse_args(sys.argv[1:])
    if opts["demo"]:
        run_demo(opts["demo"], seconds=opts["max_seconds"] or 30.0,
                 line_delay=opts["line_delay"] or 0.2)
        return
    if opts["live"]:
        run_live(opts["live"], from_start=opts["from_start"], max_seconds=opts["max_seconds"],
                 line_delay=opts["line_delay"], out_dir=opts["out_dir"], verbose=opts["verbose"],
                 allow_ai=opts["allow_ai"], subrequest_file=opts.get("subrequest_file"),
                 log_file=opts.get("log_file"), raw_dump=opts.get("raw_dump"),
                 hold_seconds=opts.get("hold_seconds", 0.8))
        return
    which = opts["session"]
    max_events = opts["max_events"]
    keys = list(DEFAULT_SESSIONS) if which == "all" else [which]
    results = []
    for key in keys:
        if key not in DEFAULT_SESSIONS:
            print(f"unknown session {key}; choices: {list(DEFAULT_SESSIONS)}")
            continue
        results.append(run_one(key, DEFAULT_SESSIONS[key], max_events=max_events))
    print(json.dumps({"ran": len(results), "sessions": [r["session"]["key"] for r in results]},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
