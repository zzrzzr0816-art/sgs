from __future__ import annotations
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from .records import parse_records
from .rules import PROFILE, RuleLibrary, distance
from .skills import SkillRuntime, MissingSkillInfo
from .equipment import EQUIPMENT,attack_range,equipment_name,equipment_candidates,validate_equipment
from pathlib import Path
from .tricks import TRICKS,trick_candidates,validate_judgment

SLASH = {"杀", "火杀", "雷杀"}
SUPPORTED = SLASH | {"闪", "桃", "酒"} | EQUIPMENT | TRICKS

class DecisionEngine:
    def __init__(self, general_directory=None, max_age_ms=10000, model_policy=None):
        self.rules = RuleLibrary(general_directory or Path(__file__).resolve().parents[1] / "generals")
        self.skills = SkillRuntime(self.rules)
        self.model_policy = model_policy
        self.max_age_ms = max_age_ms
        self.streams = {}
        self.latest = {}
        self.audit = []
        self.reward_snapshots = {}

    def recommend_latest(self, message, now=None):
        now = now or datetime.now(timezone.utc)
        m = deepcopy(message)
        required = ["contract_version", "message_type", "request_id", "match_id", "session_id",
                    "observer_player_id", "observation_revision", "observed_at", "payload"]
        missing = [k for k in required if k not in m]
        if missing:
            return self._output(m, "need_info", missing=missing)
        if m["contract_version"] != "sgs-bridge/0.1" or m["message_type"] != "observation":
            return self._output(m, "unsupported_rules", missing=["不支持的合同版本或消息类型"])
        actor, revision = m["observer_player_id"], m["observation_revision"]
        if actor not in {"P1", "P2", "P3", "P4"} or type(revision) is not int or revision < 0:
            return self._output(m, "need_info", missing=["玩家ID或观察版本无效"])
        key = (m["match_id"], m["session_id"])
        fingerprint = hashlib.sha256(json.dumps({k:v for k,v in m.items() if k != "request_id"}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        previous = self.streams.get(key)
        cached = deepcopy(self.latest.get(key))
        if previous and previous["actor"] != actor:
            self.latest.pop(key, None)
            return self._output(m, "wait_for_sync", missing=["账号切换需要新session_id"])
        if previous and revision < previous["revision"]:
            return self._output(m, "wait_for_sync", missing=["乱序观察，需要最新全量快照"])
        if previous and revision == previous["revision"] and previous["fingerprint"] != fingerprint:
            self.latest.pop(key, None)
            return self._output(m, "wait_for_sync", missing=["同版本内容冲突，请增加观察版本"])
        self.latest.pop(key, None)
        try:
            stamp = datetime.fromisoformat(m["observed_at"].replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                raise ValueError("时间缺少时区")
            age = (now - stamp).total_seconds() * 1000
        except (ValueError, TypeError, AttributeError):
            return self._output(m, "need_info", missing=["observed_at需要带时区RFC3339时间"])
        if age < -1000 or age > self.max_age_ms:
            return self._output(m, "wait_for_sync", missing=["观察时间陈旧或时钟不一致"])
        self.streams[key] = {"actor": actor, "revision": revision, "fingerprint": fingerprint}
        p = m["payload"]
        if p.get("snapshot_kind") != "full":
            return self._output(m, "wait_for_sync", missing=["当前只支持full全量观察"])
        if p.get("input_mode") not in {"native_log", "matchinfo"}:
            return self._output(m, "need_info", missing=["input_mode"])
        try:
            events, unresolved = parse_records(p.get("raw_records", [])) if p["input_mode"] == "native_log" else ([], [])
        except ValueError as error:
            return self._output(m, "wait_for_sync", missing=[str(error)])
        state = deepcopy(p.get("context", {}) if p["input_mode"] == "native_log" else p.get("matchinfo", {}))
        # The current full snapshot is authoritative. Log uses do not imply damage or hand changes.
        needed = [k for k in ("players", "my_hand", "response_window", "current_phase", "current_player", "seat_order", "teams") if k not in state or state[k] is None]
        needed += state.get("unknown_fields", []) + state.get("conflict_fields", [])
        if needed:
            return self._output(m, "need_info", missing=sorted(set(needed)))
        if state["teams"] != PROFILE["teams"]:
            return self._output(m, "unsupported_rules", missing=["队伍与当前profile不一致"])
        players = state["players"]
        if set(players) != {"P1", "P2", "P3", "P4"} or sorted(state["seat_order"]) != sorted(players):
            return self._output(m, "need_info", missing=["四名稳定玩家及seat_order"])
        for pid, player in players.items():
            for field in ("alive", "hp", "max_hp", "equipment", "judgment", "skill_state"):
                if field not in player:
                    needed.append(f"players.{pid}.{field}")
            if "alive" in player and type(player["alive"]) is not bool:
                needed.append(f"players.{pid}.alive必须为布尔值")
        hand = state["my_hand"]
        if not isinstance(hand, list) or any(not isinstance(c, dict) or not c.get("uid") or not c.get("name") for c in hand):
            needed.append("my_hand实体牌uid/name")
        elif len({c["uid"] for c in hand}) != len(hand):
            needed.append("my_hand重复UID")
        elif players[actor].get("hand_count", len(hand)) != len(hand):
            needed.append("my_hand与hand_count冲突")
        if needed:
            return self._output(m, "need_info", missing=needed)
        team = next(t for t in state["teams"] if actor in t)
        enemies = [pid for pid in players if pid not in team]
        if not any(players[pid]["alive"] for pid in enemies) or not any(players[pid]["alive"] for pid in team):
            return self._output(m, "game_over")
        blockers = self.skills.blockers(players)
        blockers += validate_equipment(players)
        blockers += validate_judgment(players)
        blockers += ["modifiers尚未覆盖"] if state.get("modifiers") else []
        if state.get("ruleset_profile_id", PROFILE["profile_id"]) != PROFILE["profile_id"]:
            blockers.append("ruleset_profile_id不支持")
        if any(p["hp"] <= 0 for p in players.values() if p["alive"]) and not state["response_window"].get("active"):
            return self._output(m, "need_info", missing=["濒死玩家需要明确救援窗口"])
        if blockers:
            return self._output(m, "unsupported_rules", missing=blockers)
        window = state["response_window"]
        if not isinstance(window, dict) or type(window.get("active")) is not bool:
            return self._output(m, "need_info", missing=["response_window.active"])
        if window["active"]:
            fields = [k for k in ("window_id", "actor", "required_operation", "card_name", "target", "remaining", "deadline") if k not in window]
            if fields:
                return self._output(m, "need_info", missing=["response_window." + k for k in fields])
            try:
                deadline = datetime.fromisoformat(window["deadline"].replace("Z", "+00:00"))
                if deadline.tzinfo is None or deadline <= now:
                    return self._output(m, "wait_for_sync", missing=["响应窗口已过期"])
            except (TypeError, ValueError, AttributeError):
                return self._output(m, "need_info", missing=["response_window.deadline"])
            if not players[actor]["alive"]:
                return self._output(m, "wait")
            if window["actor"] != actor:
                return self._output(m, "wait")
            if window["required_operation"] not in {"use_card", "play_card"} or window["card_name"] not in SUPPORTED:
                return self._output(m, "unsupported_rules", missing=["响应语义或牌未覆盖"])
            if window["card_name"] in {"桃", "酒"} and window["required_operation"] != "use_card":
                return self._output(m, "unsupported_rules", missing=["桃/酒救援必须为使用语义"])
            if window["card_name"] == "酒" and window["target"] != actor:
                return self._output(m, "unsupported_rules", missing=["普通酒不能救队友"])
            if window["card_name"] in {"桃", "酒"} and window["target"] in players and players[window["target"]]["hp"] > 0:
                return self._output(m, "need_info", missing=["救援目标并非濒死，窗口与体力冲突"])
            if type(window["remaining"]) is not int or window["remaining"] < 1 or window["target"] not in players:
                return self._output(m, "need_info", missing=["响应目标/剩余张数"])
        elif state["current_player"] != actor or not players[actor]["alive"]:
            return self._output(m, "wait")
        elif state["current_phase"] != "play":
            return self._output(m, "unsupported_rules", missing=["当前只实现出牌阶段和明确响应窗口"])
        if any(c["name"] not in SUPPORTED for c in hand):
            return self._output(m, "unsupported_rules", missing=["手牌包含尚未实现的牌"])
        if not window["active"] and "slash_used" not in state:
            return self._output(m, "need_info", missing=["slash_used"])
        try:
            self.skills.validate_context(state, actor)
        except MissingSkillInfo as error:
            return self._output(m, "need_info", missing=[str(error)])
        if not window["active"]:
            extra_missing = []
            if any(c["name"] == "酒" for c in hand) and "alcohol_used" not in state:
                extra_missing.append("alcohol_used（当前回合增伤酒次数）")
            if any(c["name"] == "铁索连环" for c in hand):
                extra_missing += [f"players.{pid}.chained" for pid,p in players.items() if p["alive"] and type(p.get("chained")) is not bool]
            if extra_missing:
                return self._output(m, "need_info", missing=extra_missing)
        candidates = self.skills.extend(state, actor, generate_legal_actions(state, actor))
        if cached and previous and previous["revision"] == revision and previous["fingerprint"] == fingerprint:
            cached["request_id"] = m["request_id"]
            self.latest[key] = deepcopy(cached)
            return cached
        scored = [(evaluate_action(a, state, actor), a) for a in candidates]
        score, action = max(scored, key=lambda item: (item[0], item[1]["candidate_id"]))
        decision_metadata = {"source":"heuristic"}
        if self.model_policy:
            from .model_policy import AIError
            from .reward import public_snapshot
            import time
            current_public=public_snapshot(state)
            prior_public=self.reward_snapshots.get(key)
            if prior_public is not None:
                self.model_policy.record_settled_transition(prior_public,current_public,state['teams'])
            else:self.model_policy.reward_feedback.clear()
            self.reward_snapshots[key]=current_public
            started = time.monotonic()
            try:
                action, decision_metadata = self.model_policy.choose(state, actor, candidates)
                score = None  # The legacy resource heuristic is not a model win-rate estimate.
            except AIError as error:
                output=self._output(m,'model_error',missing=[str(error)])
                output['payload']['decision_source']={'source':'llm_failed','error':str(error)}
                output['payload']['reason_short']='模型未给出有效决策，暂停并等待重新请求。'
                self.audit.append({'input':m,'output':deepcopy(output)})
                return output
            elapsed_ms = (time.monotonic()-started)*1000
            if age+elapsed_ms > self.max_age_ms:
                return self._output(m,"wait_for_sync",missing=["模型返回时观察已过期"])
            if window["active"] and now.timestamp()+elapsed_ms/1000 >= deadline.timestamp():
                return self._output(m,"wait_for_sync",missing=["模型返回时响应窗口已过期"])
        output = self._output(m, "action", action=action, score=score)
        output["payload"]["decision_source"] = decision_metadata
        if decision_metadata.get("source") in {'llm','forced_rule'}:output["payload"]["reason_short"] = decision_metadata["reason_short"]
        output["payload"]["basis_record_ids"] = [e["record_id"] for e in events]
        output["payload"]["unresolved_record_ids"] = unresolved
        output["payload"]["validity"]["window_id"] = window.get("window_id") if window["active"] else None
        output["payload"]["validity"]["deadline"] = window.get("deadline") if window["active"] else None
        self.streams[key] = {"actor": actor, "revision": revision, "fingerprint": fingerprint}
        self.latest[key] = deepcopy(output)
        self.audit.append({"input": m, "events": events, "unresolved": unresolved,
                           "candidates": scored, "output": deepcopy(output)})
        return output

    def _output(self, m, status, missing=None, action=None, score=None):
        return {"contract_version": "sgs-bridge/0.1", "message_type": "decision" if status == "action" else "resync_request" if status == "wait_for_sync" else "need_info" if status == "need_info" else "decision",
                **{k: m.get(k) for k in ("request_id", "match_id", "session_id", "observer_player_id", "observation_revision", "observed_at")},
                "payload": {"status": status, "decision_id": f"DEC_{m.get('session_id')}_{m.get('observation_revision')}",
                            "actor_player_id": m.get("observer_player_id"), "action": action,
                            "missing_fields": missing or [], "evaluation_score": score, "estimated_team_win_rate": None,
                            "reason_short": "基础团队资源启发式，未经胜率校准" if action else "等待资料或当前可操作窗口",
                            "validity": {"observation_revision": m.get("observation_revision"),
                                         "expires_on": ["snapshot_changed", "window_closed", "session_switched", "deadline_passed"]}}}

def generate_legal_actions(state, actor):
    actions = []
    def add(kind, card=None, targets=None):
        action = {"candidate_id": f"A{len(actions):03d}", "type": kind, "actor": actor, "targets": targets or []}
        if card:
            action.update(card_uid=card["uid"], effective_card_name=card["name"])
        actions.append(action)
    w = state["response_window"]
    if w["active"]:
        add("decline_response")
        forbidden = w.get("response_forbidden", False)
        if w.get('kind') in {None,'slash'} and w.get("source") in state["players"] and SkillRuntime.has(state,w["source"],"standard.huang_zhong") and w["card_name"] == "闪":
            forbidden = w.get("source_hand_count_at_target_specified", -1) >= w.get("target_hand_count_at_target_specified", 10**9)
        for c in state["my_hand"]:
            if forbidden:
                continue
            matches = c["name"] == w["card_name"] or (w["card_name"] == "杀" and c["name"] in SLASH)
            if c["name"] == "酒" and w["target"] != actor:
                matches = False
            if matches:
                add(w["required_operation"], c, [w["target"]] if c["name"] in {"桃", "酒"} else [])
                if w.get('kind')=='collateral':actions[-1]['targets']=[w['target']]
                actions[-1]["context"] = {"is_response": True, "window_id": w["window_id"], "remaining": w["remaining"]}
    else:
        from itertools import combinations
        add("end_play_phase")
        for c in state["my_hand"]:
            if c["name"] in SLASH and (state["slash_used"] == 0 or SkillRuntime.slash_quota_unlimited(state, actor) or equipment_name(state,actor,"weapon")=="诸葛连弩"):
                for pid, p in state["players"].items():
                    if pid != actor and p["alive"] and (distance(state, actor, pid) <= attack_range(state,actor) or SkillRuntime.slash_no_distance(state, actor)):
                        add("use_card", c, [pid])
                        if SkillRuntime.slash_no_distance(state, actor):
                            actions[-1]["ignore_distance"] = True
                            actions[-1]["forbid_dodge"] = SkillRuntime.slash_forbids_dodge(state, actor, pid)
            elif c["name"] == "酒" and state.get("alcohol_used", 1) == 0:
                add("use_card", c, [actor])
            elif c["name"] == "铁索连环":
                add("recast_card", c)
                alive = [pid for pid,p in state["players"].items() if p["alive"]]
                for size in (1,2):
                    for targets in combinations(alive,size):
                        add("use_card", c, list(targets))
            elif c["name"] == "桃" and state["players"][actor]["hp"] < state["players"][actor]["max_hp"]:
                add("use_card", c, [actor])
    return trick_candidates(state,actor,equipment_candidates(state,actor,actions))

def evaluate_action(action, state, actor):
    if action["type"] in {"end_play_phase", "decline_response"}:
        return 0.0
    team = next(t for t in state["teams"] if actor in t)
    card = action.get("effective_card_name")
    if action.get("source_skill") == "standard.sun_quan.skill_1":
        spent = [c for c in state["my_hand"] if c["uid"] in action["subcards"]]
        # Expected generic draw resource value, not a fabricated particular card.
        values = {"闪": 2.5, "桃": 4.0 if state["players"][actor]["hp"] <= 1 else 2.5,
                  "杀": 1.0 if state["slash_used"] else 1.8, "火杀": 1.8, "雷杀": 1.8, "酒": 1.0}
        return sum(1.5 - values.get(c["name"], 2.0) for c in spent)
    if action.get("source_skill") == "standard.huang_gai.skill_1":
        hp = state["players"][actor]["hp"]
        return 0.5 if hp >= 3 else -6.0 if hp == 2 else -30.0
    if action.get("context", {}).get("is_response"):
        return 8.0 if state["response_window"]["target"] in team else -8.0
    if action["type"] == "recast_card":
        return 0.2
    if card == "酒":
        return 0.1 if any(c["name"] in SLASH for c in state["my_hand"]) and (state["slash_used"] == 0 or SkillRuntime.slash_quota_unlimited(state, actor)) else -1.0
    if card == "铁索连环":
        return -0.2
    if card in SLASH:
        target = action["targets"][0]
        return -10.0 if target in team else 2.0 + 1.0 / max(1, state["players"][target]["hp"]) + (1.0 if action.get("forbid_dodge") else 0) - (1.5 if action.get("virtual") else 0)
    if card == "桃":
        hp = state["players"][actor]["hp"]
        return 5.0 if hp <= 1 else -1.0
    return -1.0
