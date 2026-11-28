"""MatchSkillContext：当前对局实际生效技能的只读视图。

对应任务书"对局技能上下文"的需求。它不复制规则状态，只读取
world.standard_runtime.installed、character.acquired_skills /
disabled_skills、usage_counter 与 skill_state。

普通武将只看自己的条目；只有显式调用 external_skills() 的机制
（技能获取类）才会读取场外模板。
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from 世界模型.core import RuleError


class MatchSkillContext:
    def __init__(self, world):
        self.world = world

    # ---- 基础查询 -------------------------------------------------
    def source_of(self, player: str, skill_id: str) -> str:
        character = self.world.players[player].character
        return 'ACQUIRED' if skill_id in character.acquired_skills else 'CHARACTER'

    def is_enabled(self, player: str, skill_id: str) -> bool:
        return self.world.standard_runtime.enabled(self.world, player, skill_id)

    def active_skills(self, player: str) -> list[dict]:
        """该玩家名下已安装且当前生效的技能。"""
        runtime = self.world.standard_runtime
        result = []
        for (owner, sid), data in runtime.installed.items():
            if owner != player:
                continue
            entry = {
                'skill_id': sid,
                'name': data['name'],
                'skill_class': data.get('skill_class'),
                'activation_type': data['activation_type'],
                'timing': deepcopy(data['timing']),
                'source': self.source_of(player, sid),
                'enabled': runtime.enabled(self.world, player, sid),
                'installed': True,
            }
            result.append(entry)
        character = self.world.players[player].character
        for sid in character.disabled_skills:
            result.append({'skill_id': sid, 'name': None, 'skill_class': None,
                           'activation_type': None, 'timing': [], 'source': self.source_of(player, sid),
                           'enabled': False, 'installed': (player, sid) in runtime.installed})
        return result

    def all_active(self) -> dict[str, list[dict]]:
        return {player: self.active_skills(player) for player in self.world.players}

    # ---- 次数与状态 -----------------------------------------------
    def usage(self, player: str, skill_id: str) -> dict:
        """返回该技能在当前世界的全部计数键值（作用域由键自身标明）。"""
        result = {}
        for key, value in self.world.usage_counter.items():
            if len(key) >= 2 and key[0] == player and key[1] == skill_id:
                result[':'.join(str(part) for part in key)] = value
        return result

    def skill_state(self, player: str, skill_id: str) -> dict:
        return deepcopy(self.world.players[player].character.skill_state.get(skill_id, {}))

    def marks(self, player: str, skill_id: str) -> dict:
        result = {}
        for (owner, sid, mark), value in self.world.turn_marks.items():
            if owner == player and sid == skill_id:
                result[mark] = value
        return result

    # ---- 场外技能（技能获取类机制专用） ---------------------------
    def external_skills(self, model_root, template_id: str) -> list[dict]:
        """列出某个场外武将的可获取技能。

        只有已 EXECUTABLE 的技能才可能被 acquire_skill 安装，其余显式标记
        为不可获取，避免决策层误判。
        """
        from 世界模型.runtime_compiler import load_character

        root = Path(model_root)
        template = load_character(root, template_id)
        rows = []
        for skill in template['skills']:
            rows.append({'template_id': template_id, 'skill_id': skill['skill_id'],
                         'name': skill['name'], 'status': skill['status'],
                         'granted_only': bool(skill.get('granted_only')),
                         'acquirable': skill['status'] == 'EXECUTABLE'})
        return rows

    def acquire(self, player: str, template_id: str, skill_id: str):
        """安装场外技能；合法性仍由世界模型判定。"""
        if player not in self.world.players:
            raise RuleError('技能获取对象不在对局中')
        return self.world.acquire_skill(player, template_id, skill_id)
