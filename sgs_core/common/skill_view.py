"""场上武将技能视图：按已确认的角色模板读取其评审过的技能绑定。

不重新解释技能文本。技能语义来自世界模型的 ``program_bindings.json``
（每个技能的 ``program_key`` 对应一条已实现的机制）。局面叙述/记牌器
只问这个视图：“哪些座位拥有会改变牌位或伤害来源的技能”，从而不再按
武将名字写死特例。

目前使用的技能语义：
* 祸首：其他角色使用的【南蛮入侵】造成伤害时，拥有者成为伤害来源。
* 巨象：其他角色使用的【南蛮入侵】结算后，这张实体牌归拥有者。
* 奇才：带“奇”标记的角色获得普通锦囊牌时交给拥有者。
"""
from __future__ import annotations
from sgs_core.paths import PROJECT_ROOT  # noqa: E402

import json
from functools import lru_cache
from pathlib import Path

ROOT = PROJECT_ROOT
BINDINGS = ROOT / '世界模型' / 'program_bindings.json'

# 技能 program_key → 可观察的规则语义。
HUOSHOU = frozenset({'myth.mengzhuo.huoshou', 'limited.menghuo.huoshou'})
JUXIANG = frozenset({'boundary.zhurong.juxiang', 'limited.zhurong.juxiang'})
QICAI = frozenset({'limited.huangyueying.qicai'})
# 英姿：摸牌阶段多摸一张；摸牌动画只证明“摸了牌”，张数按它补足。
YINGZI = frozenset({'boundary.zhouyu.yingzi', 'limited.zhouyu.yingzi', '英姿'})
BEHAVIORS = {'HUOSHOU': HUOSHOU, 'JUXIANG': JUXIANG, 'QICAI': QICAI,
             'YINGZI': YINGZI}
# 行为 → 展示用技能名（绑定表缺名字时兜底）。
DEFAULT_NAMES = {'HUOSHOU': '祸首', 'JUXIANG': '巨象', 'QICAI': '奇才',
                 'YINGZI': '英姿'}
# 没有技能视图时（离线回放/单测）按武将名兜底。
FALLBACK_GENERAL = {'HUOSHOU': '孟获', 'JUXIANG': '祝融', 'QICAI': '黄月英',
                    'YINGZI': '周瑜'}


@lru_cache(maxsize=1)
def _bindings():
    try:
        data = json.loads(BINDINGS.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    index = {}
    for row in data.get('bindings') or ():
        template = row.get('template_id')
        if template:
            index.setdefault(template, []).append(row)
    return index


class SkillView:
    """模板 id → 技能绑定；按行为查询拥有该技能的座位。"""

    def __init__(self, templates=None):
        index = _bindings()
        self.templates = dict(templates or {})
        self.skills = {}
        for key, template in self.templates.items():
            if template:
                self.skills[key] = list(index.get(template, ()))

    def remap(self, role_to_pid):
        """按座位映射重建视图（如 {TOP: P1, ...}，即屏幕座位 ← 世界玩家）。"""
        return SkillView({role: self.templates.get(pid)
                          for role, pid in role_to_pid.items()
                          if self.templates.get(pid)})

    def __bool__(self):
        return any(self.skills.values())

    def program_keys(self, role):
        return {row.get('program_key') for row in self.skills.get(role, ())}

    def role_with(self, behavior, exclude=()):
        keys = BEHAVIORS.get(behavior)
        if not keys:
            return None
        for role, rows in self.skills.items():
            if role in exclude:
                continue
            if any(row.get('program_key') in keys for row in rows):
                return role
        return None

    def has(self, role, behavior):
        keys = BEHAVIORS.get(behavior)
        return bool(keys and any(row.get('program_key') in keys
                                 for row in self.skills.get(role, ())))

    def skill_name(self, role, behavior):
        keys = BEHAVIORS.get(behavior) or ()
        for row in self.skills.get(role, ()):
            if row.get('program_key') in keys and row.get('name'):
                return row['name']
        return DEFAULT_NAMES.get(behavior, behavior)

    def describe(self):
        return {role: [row.get('name') for row in rows if row.get('name')]
                for role, rows in self.skills.items()}
