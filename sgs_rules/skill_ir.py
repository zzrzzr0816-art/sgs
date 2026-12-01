"""Phase 3：Skill IR（技能中间表示）加载、校验与 Runtime Compiler 骨架。

约定（与项目 AGENTS.md 一致）：
- 时机必须引用标准 Event/Window/Query ID（如 CardUse / CardRespond / PhaseStart）；
- 条件、费用、目标、效果、次数和持续时间显式字段；
- AI/引擎只消费结构化 IR，不把自由文本规则当逻辑。

当前支持的 IR 类型：
- VIEW_AS：转化技（武圣/龙胆/倾国/急救）——把手牌按规则当作另一种牌使用；
- LOCKED：锁定技（咆哮）——改变基础规则（出杀次数上限）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATH = ROOT / '规则资产' / '技能IR.json'
IR_VERSION = 'skill-ir/1'

# 标准时机 ID（先覆盖当前阶段需要的子集，后续扩充）
STANDARD_TIMINGS = {
    'GameStart', 'RoundStart', 'TurnStart', 'PhaseStart', 'PhaseEnd', 'TurnEnd',
    'CardUse', 'CardRespond', 'CardEffect', 'DamageInflicted', 'Damaged',
    'CardsMove', 'CardLost', 'HpChanged', 'Death', 'Retrial', 'DrawNCards',
    'CardUsing', 'JudgeFinish',
}
SKILL_TYPES = {'VIEW_AS', 'ACTIVE', 'TRIGGER', 'LOCKED'}
FREQUENCIES = {'ONCE_PER_TURN', 'ONCE_PER_ROUND', 'LIMITED', 'COMPULSORY', 'NONE'}
SUIT_FILTERS = {'red', 'black', 'heart', 'diamond', 'spade', 'club', 'any'}


class SkillIRError(ValueError):
    pass


@dataclass(frozen=True)
class SkillIR:
    id: str
    name_zh: str
    type: str
    timings: tuple = ()
    frequency: str = 'NONE'
    view_as: dict | None = None
    effect: dict | None = None
    description_zh: str = ''
    source: str = 'freekill'
    variant_of: str | None = None

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.id:
            errors.append('缺 id')
        if self.type not in SKILL_TYPES:
            errors.append(f'未知技能类型 {self.type}')
        for timing in self.timings:
            if timing not in STANDARD_TIMINGS:
                errors.append(f'未知时机 {timing}')
        if self.frequency not in FREQUENCIES:
            errors.append(f'未知频率 {self.frequency}')
        if self.type == 'VIEW_AS':
            if not isinstance(self.view_as, dict):
                errors.append('VIEW_AS 技能必须有 view_as')
            else:
                view = self.view_as
                if not view.get('as_card'):
                    errors.append('view_as 缺 as_card')
                rule = view.get('from_cards') or {}
                if rule.get('suit') and rule['suit'] not in SUIT_FILTERS:
                    errors.append(f"view_as.suit 非法 {rule['suit']}")
                if rule.get('suit') and not view.get('as_card'):
                    errors.append('view_as 规则不完整')
                if not view.get('as_card') and not view.get('from_cards'):
                    errors.append('view_as 规则不完整')
        if self.type in ('LOCKED', 'TRIGGER', 'ACTIVE'):
            if not isinstance(self.effect, dict) or not self.effect.get('kind'):
                errors.append(f'{self.type} 技能必须有 effect.kind')
        if self.type == 'TRIGGER' and not self.timings:
            errors.append('TRIGGER 技能必须有 timings')
        return errors

    def to_dict(self) -> dict:
        row = {'id': self.id, 'name_zh': self.name_zh, 'type': self.type,
               'timings': list(self.timings), 'frequency': self.frequency,
               'source': self.source, 'description_zh': self.description_zh}
        if self.variant_of:
            row['variant_of'] = self.variant_of
        if self.view_as is not None:
            row['view_as'] = self.view_as
        if self.effect is not None:
            row['effect'] = self.effect
        row['schema'] = IR_VERSION
        return row

    @classmethod
    def from_dict(cls, row: dict) -> 'SkillIR':
        return cls(id=str(row.get('id') or ''),
                   name_zh=str(row.get('name_zh') or ''),
                   type=str(row.get('type') or ''),
                   timings=tuple(row.get('timings') or ()),
                   frequency=str(row.get('frequency') or 'NONE'),
                   view_as=row.get('view_as'),
                   effect=row.get('effect'),
                   description_zh=str(row.get('description_zh') or ''),
                   source=str(row.get('source') or 'freekill'),
                   variant_of=row.get('variant_of'))


@dataclass
class CompiledSkill:
    ir: SkillIR
    kind: str            # VIEW_AS | LOCKED
    rule: dict = field(default_factory=dict)


class SkillCompiler:
    """把 Skill IR 编译成引擎可执行的规则对象（当前只支持 VIEW_AS/LOCKED）。"""

    def compile(self, ir: SkillIR) -> CompiledSkill:
        errors = ir.validate()
        if errors:
            raise SkillIRError('; '.join(errors))
        if ir.type == 'VIEW_AS':
            return CompiledSkill(ir=ir, kind='VIEW_AS', rule=dict(ir.view_as or {}))
        if ir.type == 'LOCKED':
            return CompiledSkill(ir=ir, kind='LOCKED', rule=dict(ir.effect or {}))
        if ir.type in ('TRIGGER', 'ACTIVE'):
            # TRIGGER/ACTIVE 先编译为可校验的规则元数据，运行时挂接在后续阶段实现。
            return CompiledSkill(ir=ir, kind=ir.type, rule=dict(ir.effect or {}))
        raise SkillIRError(f'暂不支持编译技能类型 {ir.type}')


def load_skills(path: Path | None = None) -> dict[str, SkillIR]:
    path = Path(path or DEFAULT_PATH)
    if not path.exists():
        raise SkillIRError(f'缺少技能 IR 文件: {path}')
    payload = json.loads(path.read_text(encoding='utf-8'))
    if payload.get('schema') != IR_VERSION:
        raise SkillIRError('技能 IR 版本不匹配')
    rows = payload.get('skills') or []
    skills: dict[str, SkillIR] = {}
    for row in rows:
        ir = SkillIR.from_dict(row)
        errors = ir.validate()
        if errors:
            raise SkillIRError(f'{ir.id}: ' + '; '.join(errors))
        skills[ir.id] = ir
    return skills


def conversion_rules_from_ir(skills: dict[str, 'SkillIR'] | None = None) -> list[dict]:
    """从技能 IR 导出结构化转化规则（供决策层使用，不再硬编码）。"""
    skills = skills if skills is not None else load_skills()
    rules = []
    for skill_id, ir in skills.items():
        view_as = ir.view_as or {}
        from_cards = view_as.get('from_cards') or {}
        as_card = view_as.get('as_card')
        if not as_card or not from_cards:
            continue
        rule = {'skill_id': skill_id, 'skill_name_zh': ir.name_zh,
                'to_card_id': as_card,
                'from': {'count': int(from_cards.get('count') or 1)}}
        if from_cards.get('suit'):
            rule['from']['suit'] = from_cards['suit']
        if from_cards.get('color'):
            rule['from']['color'] = from_cards['color']
        if from_cards.get('name'):
            rule['from']['name'] = from_cards['name']
        rules.append(rule)
    return rules


def compile_all(path: Path | None = None) -> dict[str, CompiledSkill]:
    compiler = SkillCompiler()
    return {sid: compiler.compile(ir) for sid, ir in load_skills(path).items()}
