"""§5 / §7 Decision Sample Builder：Decision Window → DecisionSample（sgs-decision/0.1）。

信息隔离（§4 / §13，最高优先级）：
    - observable_state 仅由「窗口行号之前」的事件累积得到；recent_events 仅含过去事件。
    - 禁止把 ground_truth（对手真实手牌 / 牌堆顺序 / 未来事件）写入任何字段；
      ground_truth 由 tools 侧单独落盘到独立文件，绝不进入 train/eval/test。
    - status 记录全部问题标记，valid 仅当无阻塞性标记时为 True；失败必须显式、可解释（§33）。

字段来源：
    observable_state  ← state_builder.snapshot() + Registry 公开静态事实（max_hp/性别/势力）推导补全
    belief_state      ← belief_builder.snapshot()
    active_skill_ir   ← skill_ir_loader（仅 Executable IR）
    legal_actions     ← legal_actions.build_legal_actions（observable-only）
    actual_action     ← decision_detector（observed_log）
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .belief_builder import BeliefBuilder
from .dataset_common import BLOCKING_FLAGS, SCHEMA_VERSION, SKILL_IR_VERSION
from .decision_detector import DecisionWindow, detect_windows
from .event_parser import ParsedLog
from .legal_actions import build_legal_actions, match_actual
from .log_normalizer import NormalizedLog
from .state_builder import StateBuilder

RECENT_EVENTS_DEFAULT = 10


@dataclass
class MatchBuildResult:
    match_id: str
    source_file: str
    log_format: str
    windows_total: int
    samples: List[dict] = field(default_factory=list)
    unparsed_lines: List[dict] = field(default_factory=list)
    roster: List[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)


class DecisionSampleBuilder:
    def __init__(self, registry, skill_loader, *, source_file: str, log_format: str,
                 parser_version: str, recent_events: int = RECENT_EVENTS_DEFAULT,
                 split_seed: Optional[int] = None) -> None:
        self.registry = registry
        self.skill_loader = skill_loader
        self.source_file = source_file
        self.log_format = log_format
        self.parser_version = parser_version
        self.recent_events = recent_events
        self.split_seed = split_seed
        self._match_id = ""
        self._header: dict = {}
        self._capabilities: dict = {}

    # ------------------------------------------------------------- public
    def build_match(self, normalized: NormalizedLog, parsed: ParsedLog) -> MatchBuildResult:
        self._match_id = parsed.match_id
        # 声明层事实（标签格式的 [START]/[SETUP]）：座位/阵营/初始体力/起手张数。
        self._header = dict(getattr(normalized, "header", {}) or {})
        # 日志格式能力声明：区分「格式本身不声明该字段（capability gap）」
        # 与「本场/本样本缺该字段（MISSING_CONTEXT）」，见 tag_adapter 文档与 §19/§33。
        self._capabilities = dict(getattr(normalized, "capabilities", {}) or {})
        events = parsed.all_events
        roster, unknown_names = self._discover_roster(events)
        windows = detect_windows(parsed)
        res = MatchBuildResult(
            match_id=parsed.match_id, source_file=self.source_file,
            log_format=self.log_format or parsed.log_format,
            windows_total=len(windows), roster=roster,
            unparsed_lines=[{"line_no": e.line_no, "raw": e.source_line}
                            for e in parsed.unparsed],
        )
        damaged = self._damaged_actors(events)
        for w in windows:
            res.samples.append(self._build_one(w, events, roster, damaged))
        res.meta = {
            "players": roster,
            "unknown_names": unknown_names,
            "roster_complete": len(roster) == 4,
            "windows": len(windows),
            "unparsed": len(parsed.unparsed),
        }
        return res

    # ------------------------------------------------------------- helpers
    def _discover_roster(self, events):
        """确定本场 4 名武将名单。

        1) 优先采用日志**[SETUP] 显式声明**的阵容（座位名→阵营名回退）——这是原生日志
           直接给出的事实，非推断（§2/§3）；声明名仍需能锚定到 Registry（§25）。
        2) 再并入事件中出现的可解析名，补齐声明缺失的情形。
        无法锚定的名字单独记入 unknown（禁止猜测身份，§25）。名单完整性以「恰好 4 名」为准。
        """
        roster: List[str] = []
        unknown: List[str] = []
        declared: List[str] = []
        seats = self._header.get("seats") or {}
        declared.extend([v for v in seats.values() if v])
        if not declared:
            teams = self._header.get("teams") or {}
            for v in teams.values():
                declared.extend([x for x in v if x])
        for p in declared:
            if p in roster or p in unknown:
                continue
            if self.skill_loader.resolve_general(p):
                roster.append(p)
            else:
                unknown.append(p)
        for ev in events:
            for key in ("player", "victim", "target"):
                p = ev.payload.get(key)
                if not p or p in roster or p in unknown:
                    continue
                if self.skill_loader.resolve_general(p):
                    roster.append(p)
                else:
                    unknown.append(p)
        return roster, unknown

    @staticmethod
    def _damaged_actors(events) -> set:
        d = set()
        for ev in events:
            if ev.type in ("DAMAGE", "DYING"):
                p = ev.payload.get("victim") or ev.payload.get("player")
                if p:
                    d.add(p)
        return d

    def _replay_before(self, events, line_no: int, roster: List[str]):
        sb = StateBuilder(roster_hint=roster, header=self._header)
        bb = BeliefBuilder(roster_hint=roster)
        for ev in events:
            if ev.line_no >= line_no:
                break
            sb.apply(ev)
            bb.apply(ev)
        return sb, bb

    def _actor_skills(self, actor: str) -> List[str]:
        gen = self.skill_loader.resolve_general(actor)
        if not gen:
            return []
        names: List[str] = []
        for sid in gen.get("native_skills", []):
            s = self.registry.skill_by_id.get(sid)
            if s and s.get("name"):
                names.append(s["name"])
        return names

    def _enrich_players(self, observable: dict, damaged: set) -> None:
        for pid, p in observable["players"].items():
            gen = self.skill_loader.resolve_general(pid)
            if not gen:
                continue
            p["general_id"] = gen["general_id"]
            p["general_name"] = gen["name"]
            # max_hp：日志若已显式声明（[SETUP] 初始体力上限）则以日志为准（外部输入不可覆盖，
            # §32 冲突显式化）；否则回落到 Registry 静态事实。
            if p.get("max_hp") is None:
                p["max_hp"] = gen["base_max_hp"]
            elif gen.get("base_max_hp") is not None and p["max_hp"] != gen["base_max_hp"]:
                p.setdefault("registry_conflicts", []).append(
                    f"日志声明 max_hp={p['max_hp']} ≠ Registry base_max_hp={gen['base_max_hp']}"
                    "（以日志声明为准，冲突已显式登记）")
            if gen.get("gender"):
                p["gender"] = gen["gender"]
            if gen.get("kingdom"):
                p["kingdom"] = gen["kingdom"]
            # 开局满体力 + 全程未见其受伤害事件 → 可推得其当前体力（非猜测）
            if not p.get("hp_known") and pid not in damaged:
                p["hp"] = gen["initial_hp"]
                p["hp_known"] = True
                p["hp_derived"] = "开局满体力且未观测到受伤事件（依据 Registry initial_hp）"
                if "hp" in p["unknown_fields"]:
                    p["unknown_fields"].remove("hp")

    def _build_one(self, w: DecisionWindow, events, roster: List[str], damaged: set) -> dict:
        sb, bb = self._replay_before(events, w.line_no, roster)
        observable = sb.snapshot()
        self._enrich_players(observable, damaged)
        belief = bb.snapshot()

        actor_skills = self._actor_skills(w.actor)
        legal = build_legal_actions(window=w, observable_state=observable,
                                    registry=self.registry, skill_loader=self.skill_loader,
                                    actor_skills=actor_skills)
        match_kind = match_actual(w.actual_action, legal.actions)

        prior = [ev for ev in events if ev.line_no < w.line_no]
        recent = prior[-self.recent_events:] if self.recent_events else []
        unparsed_before = [ev for ev in prior if ev.type == "UNPARSED"]

        status = self._status(w, observable, actor_skills, legal, match_kind, unparsed_before)
        ap = observable["players"].get(w.actor, {})

        active_ir = self._active_ir(w, actor_skills)

        # 观测动作：补稳定唯一 action_id（§3 Action Ranking 需可寻址；与 legal_actions 的
        # action_id 命名空间区分，用 /observed 后缀），其余字段保持日志原样，禁止改写（§15）。
        actual_action = dict(w.actual_action or {})
        if actual_action:
            actual_action.setdefault("action_id", f"{self._match_id}:{w.window_id}/observed")

        sample = {
            "schema_version": SCHEMA_VERSION,
            "decision_id": f"{self._match_id}:{w.window_id}",
            "match_id": self._match_id,
            "timestamp": None,
            "actor": {
                "player_id": w.actor,
                "seat_id": ap.get("seat_id"),
                "relation": "SELF",
                "general_id": ap.get("general_id"),
                "general_name": ap.get("general_name"),
            },
            "decision_window": {
                "window_id": w.window_id,
                "type": w.type,
                "phase": w.phase,
                "round": w.round,
                "turn_player": w.turn_player,
                "line_no": w.line_no,
            },
            "recent_events": [e.to_dict() for e in recent],
            "observable_state": observable,
            "belief_state": belief,
            "active_skill_ir": active_ir,
            "rule_state": {
                "phase": observable.get("current_phase"),
                "turn_player": observable.get("current_turn_player"),
                "round": observable.get("round"),
                "source": "state_builder",
            },
            "legal_actions": legal.actions,
            "legal_actions_completeness": legal.completeness,
            "actual_action": actual_action,
            "outcome": {
                "team_result": None,
                "match_result": None,
                "note": "原生日志未声明阵营划分与胜负结果 → 置 null（禁止伪造，§6）",
            },
            "labels": {
                "preferred_action": None,
                "action_rank": None,
                "action_quality": None,
                "state_value": None,
            },
            "status": status,
            "provenance": {
                "source_file": self.source_file,
                "line_no": w.line_no,
                "log_format": self.log_format,
                "parser_version": self.parser_version,
                "skill_ir_version": SKILL_IR_VERSION,
                "split_seed": self.split_seed,
            },
        }
        sample["legal_action_match"] = match_kind
        sample["legal_actions_notes"] = legal.notes
        return sample

    def _active_ir(self, w: DecisionWindow, actor_skills: List[str]) -> list:
        out: List[dict] = []
        if w.type == "SKILL_ACTIVATION":
            sname = (w.actual_action or {}).get("skill")
            if sname:
                ref = self.skill_loader.resolve(sname)
                if ref.executable and ref.ir:
                    out.append(ref.to_dict())
            return out
        for sname in actor_skills:
            ref = self.skill_loader.resolve(sname)
            if ref.executable and ref.ir:
                out.append(ref.to_dict())
        return out

    def _status(self, w: DecisionWindow, observable: dict, actor_skills: List[str],
                legal, match_kind: str, unparsed_before: list) -> dict:
        flags: List[str] = []
        reasons: List[str] = []
        notes: List[str] = []
        cap_gaps: List[str] = []
        is_skill_gap = False
        is_parser_gap = False
        log_insufficient = False
        failure_module = None
        suggested = None

        ap = observable["players"].get(w.actor, {})
        caps = self._capabilities or {}

        # 0) 日志格式能力缺口（§19/§33）：格式「本身不声明」的字段（如阶段标记），
        #    属于来源能力限制，而非本场/本样本的信息缺失 —— 记入 status.log_capability_gaps
        #    与 dataset_report，不判 MISSING_CONTEXT（否则会对**所有**样本一致成立，失去判别力）。
        if caps.get("declares_phase") is False:
            cap_gaps.append("phase：该日志格式不声明阶段标记（格式级能力缺口）")
        if caps.get("declares_hand_count") and ap.get("hand_count") is None:
            cap_gaps.append("actor.hand_count：格式仅声明起手张数，其后手牌增减未展示（格式级能力缺口）")

        # 1) 信息不足（§4）：仅针对「本场日志应当可提供、却缺失」的关键字段判 MISSING_CONTEXT。
        miss: List[str] = []
        if w.actor not in observable["players"]:
            miss.append("actor：决策者无法在日志中锚定（阵容/座位未覆盖该名字）")
        if not observable.get("roster_complete"):
            miss.append("roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）")
        if miss:
            flags.append("MISSING_CONTEXT")
            reasons.extend(miss)
            log_insufficient = True
            failure_module = "log_normalizer/event_parser（本场日志字段缺失）"
            suggested = suggested or "需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）"

        # 2) 一致性：决策者已阵亡却仍产生窗口（§9 窗口应在存活角色上产生）
        if ap.get("alive") is False:
            flags.append("STATE_INCONSISTENT")
            reasons.append(f"决策者 {w.actor} 在该窗口时点已阵亡（alive=False）→ 非合法决策窗口")
            is_parser_gap = True
            failure_module = failure_module or "decision_detector/event_parser（死亡时点与动作归属）"
            suggested = suggested or "核对事件归属与死亡时点；必要时在窗口检测阶段排除已阵亡角色的动作（§33）"

        # 3) Unsupported Skill（§16/§17）
        unsupported_here: List[str] = []
        for L in legal.actions:
            if L.get("action") == "UNSUPPORTED_RULE":
                unsupported_here.append(L.get("skill") or "?")
        if w.type == "SKILL_ACTIVATION":
            sname = (w.actual_action or {}).get("skill")
            if sname:
                ref = self.skill_loader.resolve(sname)
                if not ref.executable:
                    unsupported_here.append(sname)
        if (w.actual_action or {}).get("card") and w.source_event.type == "USE_CARD" \
                and w.source_event.payload.get("card", {}).get("virtual"):
            unsupported_here.append("虚拟牌（由未覆盖技能/转化产生）")
        if unsupported_here:
            flags.append("UNSUPPORTED_RULE")
            reasons.append("涉及未通过 Executable IR 的技能/虚拟牌：" + "、".join(sorted(set(unsupported_here)))
                           + " → 该决策点不得进入训练集（§16/§17）")
            is_skill_gap = True
            failure_module = failure_module or "skill_ir（Executable IR 覆盖不足）"
            suggested = suggested or "补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）"

        # 4) Legal Action 对齐（§19/§15）：actual_action 必须落在 generated legal_actions 内。
        #    强校验只在**候选集可被完全枚举**（completeness=COMPLETE）时成立：
        #      - COMPLETE + NONE        → 确实是规则缺口/枚举错误 → 阻塞 LEGAL_ACTION_MISMATCH（§15 不得静默修正）；
        #      - UNSUPPORTED / UNAVAILABLE → actual 为未通过 Executable IR 的技能，候选集不可得
        #        → 不判 MISMATCH（样本已按 §16/§17 进入 unsupported 桶）；
        #      - PARTIAL_OBSERVABLE_ONLY + NONE → 只因日志未展示手牌牌面而无法判定其合法性，
        #        属**格式级能力缺口**，记非阻塞 note + report 行，不判 MISMATCH
        #        （与 测试/test_dataset_schema.py 中 PARTIAL 样本仍 valid 的契约一致，§33）。
        completeness = getattr(legal, "completeness", None)
        if match_kind == "UNSUPPORTED":
            notes.append("actual_action 为未通过 Executable IR 的技能 → 候选集不可得"
                         "（completeness=UNAVAILABLE），不判 LEGAL_ACTION_MISMATCH（§16/§17）")
        elif match_kind == "NONE":
            if completeness == "COMPLETE":
                flags.append("LEGAL_ACTION_MISMATCH")
                reasons.append("actual_action 不在 generated legal_actions 中（候选已完全可枚举 → 规则缺口或枚举错误）")
                failure_module = failure_module or "legal_actions（候选完全可枚举却未命中 actual_action）"
                suggested = suggested or "核对该技能的合法候选生成规则或 actual_action 归属（§15 不得静默修正）"
            else:
                notes.append("actual_action 无法在 observable-only 枚举中判定（日志未展示手牌牌面，"
                             "候选集 PARTIAL_OBSERVABLE_ONLY）→ 不计入 LEGAL_ACTION_MISMATCH，"
                             "登记为格式级能力缺口（§15/§33）")

        # 5) 未解析行（§33）
        if unparsed_before:
            flags.append("UNPARSED_LINE")
            is_parser_gap = True
            notes.append(f"该决策点之前存在 {len(unparsed_before)} 行未解析日志"
                         f"（例：第 {unparsed_before[0].line_no} 行）")

        if cap_gaps:
            notes.append("日志能力缺口（格式级，非本样本缺失）：" + "；".join(cap_gaps))
        if getattr(legal, "completeness", None) == "PARTIAL_OBSERVABLE_ONLY":
            notes.append("legal_actions 仅基于可观察信息（已知手牌 + 可执行技能）→ completeness=PARTIAL_OBSERVABLE_ONLY")

        if not flags:
            flags = ["OK"]

        blocking = [f for f in flags if f in BLOCKING_FLAGS]
        valid = len(blocking) == 0
        return {
            "valid": valid,
            "flags": flags,
            "reasons": reasons,
            "failure_module": failure_module,
            "is_parser_gap": is_parser_gap,
            "is_skill_ir_gap": is_skill_gap,
            "log_info_insufficient": log_insufficient,
            "log_capability_gaps": cap_gaps,
            "suggested_fix": suggested,
            "notes": notes,
        }
