"""W10 技能 IR Adapter。

读取现有 72 名可执行武将，为每名武将的每个技能抽取决策所需的结构化信息：

- 技能触发条件（timing / conditions / guards）
- 资源需求（card_needs.requirements）
- 技能消耗（costs）
- 技能分支（branches）
- 不可逆效果（effects 中会永久改变局面的 op）
- 技能使用限制（usage_limits）

数据来源有优先级：

1. `武将建模/规则IR`：结构化规则 IR（`skill-rule-ir/1.0`），字段完整，可精确分类效果。
2. `武将建模/运行角色索引.json` 的 `executable_ir` + `event_branches`：可执行程序，
   提供时机、分支、守卫、使用限制和显式声明的消耗；其机制级效果 op 不在闭合词表内，
   因此不可逆效果标记为不可推导，不猜测。

缺少可执行 IR 的极 / 志 / 谋 武将进入阻塞列表，不生成决策策略。
"""
from __future__ import annotations

import json
from pathlib import Path

from 世界模型.timing import ACTIVATION_TYPES, EVENTS, PHASES, QUERIES, WINDOWS

from ..core.errors import EngineError, ErrorCode
from ..core.hash import hash_value

SCHEMA_VERSION = 'skill-model/1.0'
FOCUS_SERIES = ('极', '志', '谋')

_STATUS_STRUCTURED = 'STRUCTURED'
_STATUS_EXECUTABLE = 'EXECUTABLE'

# 效果 op 的闭合分类表。新增机制必须同时扩展本表与测试，禁止静默归类。
_EFFECT_CATEGORIES = {
    'CARD': ('MOVE_CARDS', 'DISCARD', 'USE_CARD', 'TRANSFORM_CARD', 'RECAST',
             'SWAP_CARDS', 'FIND_GAIN', 'MOVE_FIELD_CARD', 'ANNOTATE_CARD'),
    'HP': ('DAMAGE', 'LOSE_HP', 'RECOVER', 'RECOVER_TO'),
    'RESOURCE': ('DRAW', 'ADD_MARK', 'SET_MARK'),
    'STATE': ('ADD_STATE', 'SET_STATE', 'SWITCH_STATE', 'RESET_QUOTA', 'REFUND_QUOTA',
              'SET_SKILL_OUTPUTS', 'SET_UNION', 'SET_DIFFERENCE', 'SET_HAND_LIMIT',
              'SET_CHAIN', 'GRANT_SKILL', 'DISABLE_SKILL', 'STRONG_ATTACK',
              'RECORD_DAMAGE_HISTORY', 'SNAPSHOT_HAND', 'ZHULU'),
    'INFORMATION': ('REVEAL', 'PRIVATE_VIEW', 'SIMULTANEOUS_REVEAL', 'REORDER_DECK'),
    'TEMPORAL': ('QUEUE_TURN', 'INSERT_PHASE', 'REPLACE_PHASE', 'REPLACE_PHASE_DRAW',
                 'SKIP_PHASE', 'DEFER', 'SUBSCRIBE'),
    'EVENT': ('EVENT_ADD', 'PREVENT_EVENT', 'NULLIFY_CARD_EFFECT', 'JUDGE'),
}
# 有持续时间、可自然结束的效果。
_REVERSIBLE_EFFECT_OPS = frozenset({'MODIFIER'})
# 表达式、选择器、控制流与查询：不改变局面。
_NON_MUTATING_EFFECT_OPS = frozenset({
    'ABS', 'ADD', 'ALIVE_PLAYERS', 'ALL', 'AND', 'AVAILABLE_NAMES', 'CARD_IN', 'CARD_IS',
    'CARD_PROPERTY', 'CARD_SUBCARDS', 'CHOOSE', 'CLASS_COUNT', 'COUNT', 'COUNTER',
    'DISTINCT', 'ENDPOINT', 'EQ', 'EQUIPMENT_COUNT', 'EVENT_CARD', 'FIRST_EVENT',
    'FOR_EACH', 'GAINED_CARDS', 'GE', 'GT', 'HAND_COUNT', 'HISTORY', 'HP', 'IF', 'IN',
    'LAST_CARD', 'LAST_RECAST_RANK', 'LE', 'LET', 'LIVING_SOURCE', 'LOST_HP', 'LT', 'MARK',
    'MAX', 'MAX_HP', 'MAX_RANK', 'MIN', 'MIN_RANK', 'MOD', 'MUL', 'NAME_LENGTH', 'NE', 'NO_MOUNT',
    'NOT', 'NOT_IN', 'OBTAINABLE', 'OR', 'OWNER_TURN', 'PLAYER_ALIVE', 'PLAYERS',
    'PLAYER_CARDS', 'PREVIOUS_SEAT', 'REPEAT_UNTIL', 'SELECT', 'SELECT_CARDS', 'STATE',
    'STATE_IS', 'STOP', 'SUB', 'SUIT_MAJORITY', 'SUIT_MINORITY', 'SUM', 'TOP_CARDS',
    'TURN_ACTOR', 'TURN_OVER', 'USED_CATEGORIES', 'USED_NAMES',
})
_EFFECT_OP_CATEGORY = {op: category
                       for category, ops in _EFFECT_CATEGORIES.items()
                       for op in ops}
KNOWN_TIMINGS = frozenset(EVENTS) | frozenset(WINDOWS) | frozenset(QUERIES)


class SkillCatalog:
    """全部可执行武将的技能模型与阻塞报告。"""

    def __init__(self, characters: dict, blocked: list[dict], diagnostics: dict):
        self.characters = characters
        self.blocked = blocked
        self.diagnostics = diagnostics

    def character_ids(self) -> list[str]:
        return sorted(self.characters)

    def for_character(self, template_id: str) -> dict | None:
        return self.characters.get(template_id)

    def skills(self, template_id: str) -> list[dict]:
        character = self.characters.get(template_id)
        return list(character['skills']) if character else []

    def skill(self, skill_id: str) -> dict | None:
        for character in self.characters.values():
            for skill in character['skills']:
                if skill['skillId'] == skill_id:
                    return skill
        return None

    def blocked_for(self, series: str) -> list[dict]:
        return [entry for entry in self.blocked if entry['series'] == series]

    def to_dict(self) -> dict:
        return {
            'schemaVersion': SCHEMA_VERSION,
            'fingerprint': hash_value({'characters': self.characters,
                                       'blocked': self.blocked}),
            'characters': self.characters,
            'blocked': self.blocked,
            'diagnostics': self.diagnostics,
        }


def _series_of(template_id: str) -> str:
    """谋系列以 `限定/谋/` 路径落库，其余系列取首段。"""
    parts = template_id.split('/')
    if len(parts) > 1 and parts[0] == '限定' and parts[1] == '谋':
        return '谋'
    return parts[0]


def _load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding='utf8'))
    except (OSError, json.JSONDecodeError) as error:
        raise EngineError(ErrorCode.INTERNAL_ERROR, f'cannot read {path}',
                          path=str(path), cause=error)


def _timing_entries(timing) -> list[dict]:
    if timing is None:
        return []
    if isinstance(timing, dict):
        return [timing]
    if isinstance(timing, list):
        return [entry for entry in timing if isinstance(entry, dict)]
    return []


def _normalize_timing(timing, problems: list[str]) -> list[dict]:
    entries = []
    for entry in _timing_entries(timing):
        event = entry.get('event')
        if not isinstance(event, str) or event not in KNOWN_TIMINGS:
            problems.append(f'timing event not in registry: {event!r}')
            continue
        if 'phase' in entry and entry['phase'] not in PHASES:
            problems.append(f'timing phase not standard: {entry["phase"]!r}')
            continue
        entries.append(dict(entry))
    return entries


def _condition_ops(condition, collected: set[str]) -> None:
    if isinstance(condition, dict):
        if isinstance(condition.get('op'), str):
            collected.add(condition['op'])
        for value in condition.values():
            _condition_ops(value, collected)
    elif isinstance(condition, list):
        for value in condition:
            _condition_ops(value, collected)


def _classify_effects(effects, path: str, unclassified: set[str]) -> list[dict]:
    found: list[dict] = []

    def visit(node, node_path):
        if isinstance(node, dict):
            op = node.get('op')
            if isinstance(op, str):
                if op in _EFFECT_OP_CATEGORY:
                    found.append({'op': op, 'category': _EFFECT_OP_CATEGORY[op],
                                  'reversible': False, 'path': node_path})
                elif op in _REVERSIBLE_EFFECT_OPS:
                    found.append({'op': op, 'category': 'STATE', 'reversible': True,
                                  'path': node_path})
                elif op not in _NON_MUTATING_EFFECT_OPS:
                    unclassified.add(op)
                    found.append({'op': op, 'category': 'UNCLASSIFIED',
                                  'reversible': False, 'path': node_path,
                                  'unclassified': True})
            for key, value in node.items():
                visit(value, f'{node_path}/{key}')
        elif isinstance(node, list):
            for index, value in enumerate(node):
                visit(value, f'{node_path}[{index}]')

    visit(effects, path)
    return found


def _dedupe(items: list[dict]) -> list[dict]:
    """按完整条目去重，避免不同分支/不同选项被折叠。"""
    seen = set()
    result = []
    for item in items:
        identity = json.dumps(item, sort_keys=True, ensure_ascii=False)
        if identity in seen:
            continue
        seen.add(identity)
        result.append(item)
    return result


def _resolve_path(root, path: list) -> object | None:
    node = root
    for step in path:
        if isinstance(step, int):
            if not isinstance(node, list) or not 0 <= step < len(node):
                return None
            node = node[step]
        else:
            if not isinstance(node, dict) or step not in node:
                return None
            node = node[step]
    return node


def _rule_branches(rule_skill: dict, unclassified: set[str], problems: list[str]) -> list[dict]:
    branches = []
    for index, branch in enumerate(rule_skill['rule_ir'].get('branches', [])):
        branch_id = branch.get('branch_id') or f'B{index:02d}'
        timing = _normalize_timing(branch.get('timing'), problems)
        if not timing:
            problems.append(f'{branch_id}: branch has no standard timing')
        condition_ops: set[str] = set()
        _condition_ops(branch.get('conditions'), condition_ops)
        costs = list(branch.get('costs') or [])
        cost_effects = _classify_effects(costs, f'{branch_id}.costs', unclassified)
        effects = _classify_effects(branch.get('effects'), f'{branch_id}.effects',
                                    unclassified)
        branches.append({
            'branchId': branch_id,
            'activationType': branch.get('activation_type'),
            'timing': timing,
            'optional': bool(branch.get('optional')),
            'priority': branch.get('priority', 0),
            'conditions': branch.get('conditions'),
            'conditionOps': sorted(condition_ops),
            'guards': [],
            'costs': costs,
            'costEffects': cost_effects,
            'choices': list(branch.get('choices') or []),
            'targets': list(branch.get('targets') or []),
            'effects': list(branch.get('effects') or []),
            'irreversibleEffects': [item for item in effects if not item['reversible']],
            'usageLimits': list(branch.get('usage_limits') or []),
            'duration': branch.get('duration'),
            'irPath': [],
            'irSource': 'SUPPLEMENTAL_RULE_IR',
        })
    return branches


def _runtime_conditions(executable_ir: dict, branch: dict) -> dict | None:
    node = _resolve_path(executable_ir, list(branch.get('ir_path') or []))
    for candidate in (node, executable_ir):
        if isinstance(candidate, dict):
            for key in ('when', 'condition', 'conditions'):
                if key in candidate:
                    return candidate[key]
    return None


def _runtime_declared_costs(executable_ir: dict) -> list[dict]:
    declared: list[dict] = []

    def visit(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                child = f'{path}/{key}'
                if key in ('cost', 'first_cost', 'hp_cost', 'equipment_cost') and \
                        isinstance(value, (int, float)) and not isinstance(value, bool):
                    declared.append({'kind': key, 'value': value, 'path': child,
                                     'source': 'RUNTIME_DECLARED'})
                visit(value, child)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                visit(value, f'{path}[{index}]')

    visit(executable_ir, '')
    for item in executable_ir.get('costs') or []:
        declared.append({'kind': 'costs', 'value': item, 'path': '/costs',
                         'source': 'RUNTIME_DECLARED'})
    return declared


def _runtime_branches(skill: dict, problems: list[str]) -> list[dict]:
    executable_ir = skill.get('executable_ir') or {}
    branches = []
    for index, branch in enumerate(skill.get('event_branches') or []):
        branch_id = branch.get('branch_id') or f'B{index:02d}'
        timing = _normalize_timing(branch.get('timing'), problems)
        if not timing:
            problems.append(f'{branch_id}: branch has no standard timing')
        conditions = _runtime_conditions(executable_ir, branch)
        condition_ops: set[str] = set()
        _condition_ops(conditions, condition_ops)
        limit = branch.get('usage_limit')
        branches.append({
            'branchId': branch_id,
            'activationType': branch.get('activation_type'),
            'timing': timing,
            'optional': bool(branch.get('optional', skill.get('optional', False))),
            'priority': skill.get('priority', 0),
            'conditions': conditions,
            'conditionOps': sorted(condition_ops),
            'guards': list(branch.get('guards') or []),
            'costs': [],
            'costEffects': [],
            'choices': [],
            'targets': [],
            'effects': [],
            'irreversibleEffects': [],
            'usageLimits': [limit] if isinstance(limit, dict) and \
                limit.get('count') is not None else [],
            'duration': None,
            'irPath': list(branch.get('ir_path') or []),
            'irSource': 'RUNTIME_EXECUTABLE_IR',
        })
    return branches


def _build_skill(runtime_skill: dict, rule_skill: dict | None,
                 unclassified: set[str], problems: list[str]) -> dict:
    structured = (rule_skill is not None
                  and rule_skill.get('modeling_status') == _STATUS_STRUCTURED
                  and (rule_skill.get('rule_ir') or {}).get('branches'))
    if structured:
        branches = _rule_branches(rule_skill, unclassified, problems)
        ir_source = 'SUPPLEMENTAL_RULE_IR'
        missing = []
    else:
        branches = _runtime_branches(runtime_skill, problems)
        ir_source = 'RUNTIME_EXECUTABLE_IR'
        missing = []

    costs = []
    usage_limits = []
    irreversible = []
    for branch in branches:
        for cost in branch['costs']:
            costs.append({'branchId': branch['branchId'], **cost})
        for limit in branch['usageLimits']:
            usage_limits.append({'branchId': branch['branchId'], **limit})
        irreversible.extend(branch['irreversibleEffects'])

    declared_costs = []
    if not structured:
        declared_costs = _runtime_declared_costs(runtime_skill.get('executable_ir') or {})
        if not declared_costs:
            missing.append('costs')
        missing.append('irreversibleEffects')
    if not any(branch['timing'] for branch in branches):
        missing.append('timing')
    if not any(branch['conditions'] or branch['guards'] for branch in branches):
        missing.append('conditions')

    timing_events = sorted({entry['event'] for branch in branches
                            for entry in branch['timing']})
    return {
        'skillId': runtime_skill['skill_id'],
        'name': runtime_skill.get('name'),
        'skillClass': runtime_skill.get('skill_class'),
        'activationType': runtime_skill.get('activation_type'),
        'optional': bool(runtime_skill.get('optional', False)),
        'priority': runtime_skill.get('priority', 0),
        'timing': _timing_entries(runtime_skill.get('timing')),
        'timingEvents': timing_events,
        'branches': branches,
        'resourceRequirements': list((runtime_skill.get('card_needs') or {})
                                     .get('requirements') or []),
        'costs': _dedupe(costs),
        'declaredCosts': declared_costs,
        'usageLimits': _dedupe(usage_limits),
        'irreversibleEffects': _dedupe(irreversible),
        'irSource': ir_source,
        'missingFields': missing,
    }


def _load_volume(model_root: Path) -> tuple[dict, dict, dict]:
    runtime_index = _load_json(model_root / '运行角色索引.json')
    character_index = _load_json(model_root / '角色索引.json')
    rule_index_path = model_root / '规则IR' / '索引.json'
    rule_index = (_load_json(rule_index_path) if rule_index_path.exists()
                  else {'characters': []})
    return runtime_index, character_index, rule_index


def _supplemental_skills(model_root: Path, rule_index: dict,
                         problems: list[str]) -> dict[str, dict]:
    from 世界模型.runtime_compiler import load_rule_character
    result: dict[str, dict] = {}
    for row in rule_index.get('characters', []):
        try:
            compiled = load_rule_character(model_root, row['template_id'])
        except Exception as error:  # IR 损坏必须显式记录，不能静默跳过
            problems.append(f'{row["template_id"]}: supplemental IR unreadable: {error}')
            continue
        for skill in compiled.get('skills', []):
            result[skill['skill_id']] = skill
    return result


def load_skill_catalog(model_root, strict_effects: bool = False) -> SkillCatalog:
    """构建技能目录；strict_effects=True 时未知效果 op 直接报错。"""
    from 世界模型.runtime_compiler import load_character
    root = Path(model_root)
    runtime_index, character_index, rule_index = _load_volume(root)
    supplemental = _supplemental_skills(root, rule_index, problems := [])
    unclassified: set[str] = set()

    characters: dict[str, dict] = {}
    for row in runtime_index.get('characters', []):
        template_id = row['template_id']
        runtime = load_character(root, template_id)
        skills = [_build_skill(skill, supplemental.get(skill['skill_id']),
                               unclassified, problems)
                  for skill in runtime.get('skills', [])]
        sources = sorted({skill['irSource'] for skill in skills}) or ['NONE']
        characters[template_id] = {
            'templateId': template_id,
            'name': next((item['name'] for item in character_index.get('characters', [])
                          if item['template_id'] == template_id), template_id),
            'series': _series_of(template_id),
            'executable': True,
            'irSources': sources,
            'baseState': runtime.get('base_state') or {},
            'skills': skills,
        }

    if strict_effects and unclassified:
        raise EngineError(ErrorCode.INTERNAL_ERROR,
                          'unclassified effect ops in skill IR',
                          path='skillIr.effects',
                          details={'ops': sorted(unclassified)})

    blocked: list[dict] = []
    coverage: dict[str, dict] = {}
    for row in character_index.get('characters', []):
        series = _series_of(row['template_id'])
        if series not in FOCUS_SERIES:
            continue
        stats = coverage.setdefault(series, {'modeled': 0, 'executable': 0, 'blocked': 0})
        stats['modeled'] += 1
        if row['execution_status'] == _STATUS_EXECUTABLE:
            stats['executable'] += 1
            continue
        stats['blocked'] += 1
        has_rule_ir = any(item['template_id'] == row['template_id']
                          for item in rule_index.get('characters', []))
        blocked.append({
            'templateId': row['template_id'],
            'name': row.get('name'),
            'series': series,
            'reason': 'BLOCKED_SKILL_IR',
            'detail': ('structured rule IR exists but character is not executable'
                       if has_rule_ir else 'no structured rule IR and not executable'),
            'hasRuleIr': has_rule_ir,
            'executionStatus': row['execution_status'],
        })
    coverage.setdefault('谋', {'modeled': 0, 'executable': 0, 'blocked': 0,
                               'detail': '谋系列模型目录不存在'})

    diagnostics = {
        'runtimeCharacters': len(characters),
        'blockedCharacters': len(blocked),
        'supplementalCharacters': len({row['template_id']
                                       for row in rule_index.get('characters', [])}),
        'unclassifiedEffectOps': sorted(unclassified),
        'seriesCoverage': coverage,
        'problems': problems,
    }
    return SkillCatalog(characters, blocked, diagnostics)


_DEFAULT_CATALOG: SkillCatalog | None = None


def default_skill_catalog() -> SkillCatalog:
    """项目自带的技能目录（进程内缓存）。

    决策引擎的对局入口必须显式传入技能目录，否则 `TaskContext.skills_of`
    返回空列表，T10 会把所有主动技能判定为“无 IR”并整局不发动技能。
    """
    global _DEFAULT_CATALOG
    if _DEFAULT_CATALOG is None:
        root = Path(__file__).resolve().parents[3] / '武将建模'
        _DEFAULT_CATALOG = load_skill_catalog(root)
    return _DEFAULT_CATALOG
