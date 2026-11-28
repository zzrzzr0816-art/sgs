from __future__ import annotations
import json
from pathlib import Path

PROFILE = {
    "profile_id": "wechat_miniprogram.2v2.user_confirmed_20261005",
    "verification_status": "user_confirmed",
    "teams": [["P1", "P4"], ["P2", "P3"]],
    "initial_hand_by_position": {"1": 4, "2": 4, "3": 4, "4": 5},
}

def normal_draw_count(initial_position, first_normal_turn):
    return 1 if initial_position == 1 and first_normal_turn else 2

def distance(state, actor, target):
    ring = [p for p in state["seat_order"] if state["players"][p]["alive"]]
    a, b = ring.index(actor), ring.index(target)
    gap = abs(a - b)
    from .equipment import equipment_name
    defensive = int(equipment_name(state,target,'defensive_horse') is not None)
    offensive = int(equipment_name(state,actor,'offensive_horse') is not None)
    from .drafted_skills import MA,enabled
    mashu=int(enabled(state,actor,MA,locked=True))
    return max(1, min(gap, len(ring) - gap)+defensive-offensive
               + state["players"][target].get("defensive_horse", 0)
               - state["players"][actor].get("offensive_horse", 0)-mashu)

class RuleLibrary:
    def __init__(self, directory=None):
        self.entries = {}
        if directory:
            for path in Path(directory).glob("*.json"):
                entry = json.loads(path.read_text(encoding="utf-8-sig"))
                key = tuple(entry.get(k) for k in ("product_id", "ruleset_version", "mode_id", "general_id", "skill_revision"))
                if None in key or key in self.entries:
                    raise ValueError(f"武将规则主键缺失或重复: {path.name}")
                if not isinstance(entry.get("skills"), list) or not entry["skills"]:
                    raise ValueError(f"武将需要非空skills: {path.name}")
                skill_ids = [skill.get("skill_id") for skill in entry["skills"]]
                if not all(skill_ids) or len(skill_ids) != len(set(skill_ids)):
                    raise ValueError(f"技能ID缺失或重复: {path.name}")
                if any(not skill.get("rule_text") for skill in entry["skills"]):
                    raise ValueError(f"技能原文缺失: {path.name}")
                self.entries[key] = entry

    def get_general(self, general_id, *, product_id, ruleset_version, mode_id, skill_revision):
        """Exact revision lookup; never choose rules by display name alone."""
        return self.entries.get((product_id, ruleset_version, mode_id, general_id, skill_revision))

    def blockers(self, players):
        result = []
        for pid, player in players.items():
            if not player.get("alive"):
                continue
            # An explicitly declared no-skill synthetic fixture is the only initial executable general.
            if player.get("skill_state") != "none_confirmed_fixture":
                result.append(f"{pid}.skills:尚未实现并回归核验")
        return result
