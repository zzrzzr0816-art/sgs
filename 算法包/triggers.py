# -*- coding: utf-8 -*-
"""敌方触发引擎：从结构化技能 IR / 规则资产事件推导“这个动作会给对面什么收益”。

不按武将名写规则：
    - 有 executable_ir 时，解析 stage / when / effects，按效果 op 折算收益；
    - 只有规则资产（事件名）时，按事件匹配给“未知效果”保守风险，并标 UNKNOWN_EFFECT。

对外：
    TriggerIndex.for_assets(general_names)      # ltk / 仅有事件
    TriggerIndex.for_skills(skills, seat)       # 有 IR 的运行时技能
    index.damage_risk(seat)                     # 对该座位造成伤害的风险
    index.card_loss_risk(seat, zone)            # 使其失去牌（hand/equipment）的风险
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERALS = ROOT / '规则资产' / 'generals.json'
SKILLS = ROOT / '规则资产' / 'skills.json'

UNKNOWN_EFFECT_RISK = 1.2
UNKNOWN_CONDITION_FACTOR = 0.5
FLIP_COST = 3.0          # 翻面 ≈ 丢掉一个回合，对技能拥有者是负收益


_STAGE_CANON = {
    'AFTER_CARDS_MOVE': 'AFTER_CARD_MOVE',
    'BEFORE_CARDS_MOVE': 'BEFORE_CARD_MOVE',
    'AFTER_CARD_MOVED': 'AFTER_CARD_MOVE',
    'AFTER_DAMAGE': 'DAMAGED',
    'DAMAGE_RECEIVING': 'DAMAGED',
    'DAMAGE': 'DAMAGED',
    'AFTER_DAMAGED': 'DAMAGED',
    'DAMAGE_INFLICTED': 'DAMAGED',
    'AFTER_HP_CHANGED': 'AFTER_HP_CHANGED',
}


def norm_stage(text: str) -> str:
    if not text:
        return ''
    value = str(text).strip()
    if '_' in value and value.upper() == value:
        stage = value
    else:
        value = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', value)
        stage = value.upper()
    return _STAGE_CANON.get(stage, stage)


def _amount(node) -> float:
    if isinstance(node, (int, float)):
        return float(node)
    if isinstance(node, dict):
        for key in ('count', 'value', 'amount'):
            if isinstance(node.get(key), (int, float)):
                return float(node[key])
    return 1.0


def _semantic_utility(op: str, effect: dict) -> tuple[float, bool]:
    """按 op 名称的语义族估收益；不认武将，只认效果类型。"""
    name = str(op or '').upper()
    if 'TURN_OVER' in name or 'FLIP' in name:
        player = effect.get('player') or {}
        if isinstance(player, dict) and player.get('ref') == 'owner':
            return -FLIP_COST, False       # 自己翻面：丢一个回合
        return 1.0, True
    if 'DRAW' in name:
        return 1.5 * _amount(effect), False
    if 'DAMAGE' in name:
        return 2.0 * _amount(effect), False
    if 'DISCARD' in name or 'LOSE' in name:
        return 1.0 * _amount(effect), False
    if 'RECOVER' in name or 'HEAL' in name:
        return 1.5 * _amount(effect), False
    if 'FROM_EACH' in name or 'FROM_EACH_OTHER' in name:
        return 3.6, False        # 每名其他角色一张：4 人局约 3 张的团队牌差
    if 'GAIN' in name or 'RESOURCE' in name:
        return 0.8 * _amount(effect), False
    if 'AWAKEN' in name:
        return 3.0, False
    if 'GRANT_SKILL' in name or name == 'GRANT_SKILL':
        return 2.0, False
    if 'SKIP' in name or 'FLIP' in name or 'RESET' in name:
        return 0.8, False
    if any(token in name for token in ('EVENT_ADD', 'MODIFIER', 'FLAG', 'MEMORY',
                                       'RECORD', 'MARK', 'COUNTER', 'TALENT')):
        return 0.0, False
    if 'IF' == name:
        branch = effect.get('effects') or effect.get('then') or ()
        value, unknown = effect_utility(branch)
        return 0.5 * value, unknown       # 条件未知，按半概率计
    return 0.8, True


def effect_utility(effects) -> tuple[float, bool]:
    total, unknown = 0.0, False
    for effect in effects or ():
        if not isinstance(effect, dict):
            unknown = True
            continue
        value, unknown_here = _semantic_utility(str(effect.get('op') or ''), effect)
        total += value
        unknown = unknown or unknown_here
    return total, unknown


def _eval_when(node, ctx):
    """返回 True/False/None(未知)。只覆盖常见谓词，未知不硬判。"""
    if node is None:
        return True
    if isinstance(node, bool):
        return node
    if not isinstance(node, dict):
        return None
    op = str(node.get('op') or '')
    args = node.get('args') or []
    if op == 'AND':
        values = [_eval_when(a, ctx) for a in args]
        if any(v is False for v in values):
            return False
        return None if any(v is None for v in values) else True
    if op == 'OR':
        values = [_eval_when(a, ctx) for a in args]
        if any(v is True for v in values):
            return True
        return None if any(v is None for v in values) else False
    if op in ('GT', 'GE', 'LT', 'LE', 'EQ', 'NE'):
        left, right = (_scalar(args[0], ctx), _scalar(args[1], ctx)) if len(args) >= 2 else (None, None)
        if left is None or right is None:
            return None
        return {'GT': left > right, 'GE': left >= right, 'LT': left < right,
                'LE': left <= right, 'EQ': left == right, 'NE': left != right}[op]
    if op in ('LIVING', 'ALIVE'):
        return True
    # 自定义条件：按 op 名称里的语义块推断，不认武将
    upper = op.upper()
    if 'EQUIP' in upper:
        return float(ctx.get('lost_equipment', 0)) > 0
    if 'HAND' in upper or 'DISCARD' in upper:
        return float(ctx.get('lost_hand', 0)) > 0
    return None


def _scalar(node, ctx):
    if isinstance(node, (int, float)):
        return float(node)
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return None
    if 'ref' in node:
        ref = str(node.get('ref') or '')
        if 'final_amount' in ref or ref.endswith('.amount'):
            return float(ctx.get('final_amount', 1))
        if ref in ('owner', 'event.target', 'event.source'):
            return ctx.get('owner', 0)
        return None
    op = str(node.get('op') or '')
    args = node.get('args') or []
    if op == 'LOST_EQUIPMENT_COUNT':
        return float(ctx.get('lost_equipment', 0))
    if op == 'USED_CATEGORY_COUNT':
        return 0.0
    return None


@dataclass
class Trigger:
    seat: int
    skill: str
    stage: str
    when: object
    effects: list = field(default_factory=list)
    optional: bool = False
    utility: float = 0.0
    unknown_effect: bool = False
    unknown_condition: bool = False

    def fires(self, stage: str, ctx: dict) -> tuple[bool, float]:
        if self.stage != stage:
            return False, 0.0
        verdict = _eval_when(self.when, {'owner': self.seat, **ctx})
        if verdict is False:
            return False, 0.0
        factor = 1.0
        if verdict is None:
            factor *= UNKNOWN_CONDITION_FACTOR
            self.unknown_condition = True
        if self.optional:
            factor *= 0.85
        return True, self.utility * factor


class TriggerIndex:
    def __init__(self, triggers=None):
        self.triggers = list(triggers or ())

    @classmethod
    def for_general_names(cls, names):
        """优先用运行时 IR（精确效果），没有 IR 时退回规则资产事件（未知效果）。"""
        runtime = _runtime_by_name()
        out = []
        for seat, name in (names or {}).items():
            skills = runtime.get(name) or runtime.get('~' + _norm(name))
            if skills:
                out.extend(cls.for_skills(skills, seat).triggers)
                continue
            out.extend(cls.for_assets({seat: name}).triggers)
        return cls(out)

    @classmethod
    def for_skills(cls, skills, seat):
        out = []
        for skill in skills or ():
            ir = skill.get('executable_ir') if isinstance(skill, dict) else None
            for node in _listeners(ir):
                stage = norm_stage(node.get('stage') or node.get('timing', {}).get('event', ''))
                if not stage:
                    continue
                effects = node.get('effects') or ()
                utility, unknown = effect_utility(effects)
                out.append(Trigger(seat=seat, skill=skill.get('name') or skill.get('skill_id'),
                                   stage=stage, when=node.get('when'), effects=list(effects),
                                   optional=bool(node.get('optional')), utility=utility or UNKNOWN_EFFECT_RISK,
                                   unknown_effect=unknown or not effects))
            if isinstance(ir, dict) and _targets_equipment(ir):
                out.append(Trigger(seat=seat, skill=skill.get('name') or skill.get('skill_id'),
                                   stage='EQUIP_EXPOSURE', when=None, effects=[],
                                   utility=UNKNOWN_EFFECT_RISK, unknown_effect=True))
        return cls(out)

    @classmethod
    def for_assets(cls, general_names):
        by_name, skills = _asset_index()
        out = []
        for seat, name in (general_names or {}).items():
            ids = by_name.get(name) or by_name.get(_norm(name)) or ()
            for sid in ids:
                item = skills.get(sid) or {}
                for event in item.get('events') or ():
                    out.append(Trigger(seat=seat, skill=item.get('name_zh') or sid,
                                       stage=norm_stage(event), when=None,
                                       utility=UNKNOWN_EFFECT_RISK, unknown_effect=True))
        return cls(out)

    # ---- 查询 ----
    def damage_risk(self, seat):
        return self._risk([{'stage': 'DAMAGED', 'seat': seat, 'lost_equipment': 0,
                            'final_amount': 1}], seat)

    def card_loss_risk(self, seat, zone='hand', count=1):
        event = {'stage': 'AFTER_CARD_MOVE', 'seat': seat,
                 'lost_equipment': count if zone == 'equipment' else 0,
                 'lost_hand': count if zone in ('hand', 'cards') else 0}
        return self._risk([event], seat)

    def target_risk(self, seat):
        """成为目标类触发（流离、奸雄类响应等）的期望收益。"""
        events = [{'stage': 'TARGET_CONFIRMED', 'seat': seat, 'lost_equipment': 0},
                  {'stage': 'AFTER_BECOME_TARGET', 'seat': seat, 'lost_equipment': 0},
                  {'stage': 'BECOME_TARGET_CONFIRMING', 'seat': seat, 'lost_equipment': 0}]
        return self._risk(events, seat)

    def response_risk(self, seat):
        """使用/打出牌触发（雷击类响应）的期望收益。"""
        events = [{'stage': 'CARD_USE_END', 'seat': seat, 'lost_equipment': 0},
                  {'stage': 'CARD_USING', 'seat': seat, 'lost_equipment': 0},
                  {'stage': 'AFTER_RESPONSE', 'seat': seat, 'lost_equipment': 0},
                  {'stage': 'RESPONSE_WINDOW_OPEN', 'seat': seat, 'lost_equipment': 0}]
        return self._risk(events, seat)

    def equip_exposure(self):
        """主动技能以“装备区有牌”为目标时的暴露风险（来自 IR target 条件）。"""
        return sum(t.utility for t in self.triggers if t.stage == 'EQUIP_EXPOSURE')

    def _risk(self, events, seat):
        total = 0.0
        for trig in self.triggers:
            if trig.seat != seat:
                continue
            for event in events:
                fires, value = trig.fires(event['stage'], event)
                if fires:
                    total += value
                    break
        return total

    def coverage(self):
        return {
            'triggers': len(self.triggers),
            'unknown_effect': sum(1 for t in self.triggers if t.unknown_effect),
            'unknown_condition': sum(1 for t in self.triggers if t.unknown_condition),
            'equipment_exposure': sum(1 for t in self.triggers if t.stage == 'EQUIP_EXPOSURE'),
        }


def _listeners(ir):
    if isinstance(ir, list):
        return [n for n in ir if isinstance(n, dict)]
    if isinstance(ir, dict):
        if 'listeners' in ir:
            return [n for n in (ir.get('listeners') or ()) if isinstance(n, dict)]
        if 'stage' in ir:
            return [ir]
    return []


def listeners(ir):
    return _listeners(ir)


def runtime_skills(general_name):
    """按中文名取运行时技能（含 IR）；没有返回空。精确名优先，其次去版本前缀。"""
    by_name = _runtime_by_name()
    return list(by_name.get(general_name) or by_name.get('~' + _norm(general_name)) or ())


def _targets_equipment(ir):
    """技能目标条件是否引用装备区（如“选择一名装备区有牌的角色”）。"""
    target = ir.get('target') or ir.get('targets')
    if not target:
        return False
    text = json.dumps(target, ensure_ascii=False).lower()
    return ('equip' in text) or ('装备' in text)


_PREFIXES = ('极', '界', '神', 'SP', '星', '谋', '志', '限定', '国战', 'OL', '新', '旧')


def _norm(name: str) -> str:
    text = str(name or '').strip()
    for prefix in _PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text


@lru_cache(maxsize=1)
def _runtime_by_name():
    """加载 武将建模/运行角色索引.json 指向的运行时角色，按中文名索引技能。"""
    index_path = ROOT / '武将建模' / '运行角色索引.json'
    if not index_path.exists():
        return {}
    try:
        rows = json.loads(index_path.read_text(encoding='utf-8')).get('characters') or []
    except Exception:
        return {}
    out = {}
    for row in rows:
        path = ROOT / '武将建模' / str(row.get('path') or '')
        if not path.exists():
            continue
        try:
            obj = json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            continue
        template = obj.get('template_id') or row.get('template_id') or ''
        name = str(template).split('/')[-1]
        if name:
            out.setdefault(name, obj.get('skills') or [])          # 精确名优先
            out.setdefault('~' + _norm(name), obj.get('skills') or [])  # 去版本前缀的兜底
    return out


@lru_cache(maxsize=1)
def _asset_index():
    if not GENERALS.exists() or not SKILLS.exists():
        return {}, {}
    generals = json.loads(GENERALS.read_text(encoding='utf-8')).get('items') or {}
    skills = json.loads(SKILLS.read_text(encoding='utf-8')).get('items') or {}
    by_name = {}
    for item in generals.values():
        name = item.get('name_zh')
        if not name:
            continue
        ids = tuple(item.get('skills') or ())
        by_name.setdefault(name, ids)
        by_name.setdefault(_norm(name), ids)
    return by_name, skills
