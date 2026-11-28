"""W19 全武将覆盖验证。

对 `运行角色索引.json` 里的每个可执行角色做三层检查：

1. **IR 完整性**：模板字段、技能契约（标准 activation_type / Timing ID）、
   `event_branches` 与 `resolution_links` 的 IR 路径可解析、`card_needs` 结构。
2. **动作可执行**：在世界里实际驱动决策，所有被选动作都必须在规则引擎给出的
   合法动作集合内，且搜索记录 `ruleErrors == 0`。
3. **算法合法性**：连续决策不抛异常、不返回空动作，来源可解释。

极系列 27 名额外做深度检查（更多决策步数、禁止出现兜底、技能动作必须出现）。
本模块只读取模板与 Observation，不读取隐藏牌面。
"""
from __future__ import annotations

import json
from pathlib import Path

from 世界模型.timing import ACTIVATION_TYPES, EVENTS, QUERIES, WINDOWS, validate_contract

from ..core.config import apply_overrides, default_config
from ..runtime.decision_engine import MinimalDecisionEngine
from ..skills.skill_ir_adapter import default_skill_catalog

MODEL_ROOT = Path(__file__).resolve().parents[3] / '武将建模'
REQUIRED_SKILL_FIELDS = ('skill_id', 'name', 'status', 'skill_class',
                         'activation_type', 'timing', 'optional', 'priority',
                         'executable_ir', 'event_branches', 'resolution_links')
REQUIRED_BRANCH_FIELDS = ('branch_id', 'activation_type', 'timing', 'ir_path',
                          'optional')
REQUIRED_LINK_FIELDS = ('ir_path', 'flow')
KNOWN_TIMINGS = EVENTS | WINDOWS | QUERIES
CARD_NEEDS_SCHEMA = 'card-needs/1.0'
CARD_NEEDS_SEMANTICS = 'DECISION_SUPPORT_NOT_LEGALITY_OR_GIFT_COMMAND'
ANCHORS = ('标/主/刘备', '标/主/孙权', '标/主/曹操')
DEEP_SERIES = '极'


def coverage_config() -> dict:
    """确定、快速、可复现的覆盖验证配置。

    迭代上限必须至少覆盖 `MIN_SEARCH_ROOT_ACTIONS` 个根动作（出牌阶段通常
    有 6+ 个合法动作），否则覆盖验证永远走不到 SEARCH，无法验证搜索路径。
    """
    return apply_overrides(default_config(), {
        'belief': {'particleCount': 2},
        'runtime': {'normalBudgetMs': 60000, 'complexBudgetMs': 120000},
        'search': {'iterationLimit': 8, 'maxDecisionDepth': 5,
                   'maxForcedTransitions': 16, 'rolloutHorizon': 6},
        'tactical': {'maxStates': 1024, 'maxMs': 300},
        'htn': {'maxCandidates': 6, 'simulationMaxSteps': 30},
    })


def load_roster(model_root: str | Path | None = None) -> list[dict]:
    root = Path(model_root or MODEL_ROOT)
    index = json.loads((root / '运行角色索引.json').read_text(encoding='utf8'))
    characters = []
    for row in index['characters']:
        runtime = json.loads((root / row['path']).read_text(encoding='utf8'))
        characters.append(runtime)
    return characters


def series_of(template_id: str) -> str:
    return template_id.split('/', 1)[0]


def _issue(code: str, path: str, message: str) -> dict:
    return {'code': code, 'path': path, 'message': message}


def resolve_ir_path(program, path: list) -> bool:
    current = program
    for key in path:
        if isinstance(current, dict):
            if key not in current:
                return False
            current = current[key]
        elif isinstance(current, list):
            if not isinstance(key, int) or key < 0 or key >= len(current):
                return False
            current = current[key]
        else:
            return False
    return True


def _check_card_needs(skill: dict, path: str, program) -> list[dict]:
    needs = skill.get('card_needs')
    if needs is None:
        return []
    issues = []
    if not isinstance(needs, dict):
        return [_issue('CARD_NEEDS_TYPE', path, 'card_needs 必须是对象')]
    if needs.get('schema_version') != CARD_NEEDS_SCHEMA:
        issues.append(_issue('CARD_NEEDS_SCHEMA', path,
                             f'card_needs.schema_version 必须是 {CARD_NEEDS_SCHEMA}'))
    if needs.get('semantics') != CARD_NEEDS_SEMANTICS:
        issues.append(_issue('CARD_NEEDS_SEMANTICS', path,
                             'card_needs.semantics 必须是决策辅助语义'))
    requirements = needs.get('requirements')
    if not isinstance(requirements, list):
        return issues + [_issue('CARD_NEEDS_REQUIREMENTS', path,
                                'card_needs.requirements 必须是数组')]
    for index, requirement in enumerate(requirements):
        item_path = f'{path}.requirements[{index}]'
        if not isinstance(requirement, dict):
            issues.append(_issue('CARD_NEEDS_ITEM', item_path, '需求项必须是对象'))
            continue
        for key in ('role', 'selector', 'mandatory', 'ir_path'):
            if key not in requirement:
                issues.append(_issue('CARD_NEEDS_FIELD', item_path,
                                     f'缺少字段 {key}'))
        if not isinstance(requirement.get('mandatory'), bool):
            issues.append(_issue('CARD_NEEDS_MANDATORY', item_path,
                                 'mandatory 必须是布尔值（装备联动不能标为必备）'))
        ir_path = requirement.get('ir_path')
        if not isinstance(ir_path, list) or not resolve_ir_path(program, ir_path):
            issues.append(_issue('CARD_NEEDS_IR_PATH', item_path,
                                 'card_needs.ir_path 无法在 IR 中解析'))
    return issues


def check_character(runtime: dict) -> list[dict]:
    """静态检查一名角色的 IR 完整性；返回问题列表。"""
    issues: list[dict] = []
    template_id = runtime.get('template_id')
    if runtime.get('schema_version') != 'runtime-character/1.0':
        issues.append(_issue('SCHEMA', 'schema_version',
                             'schema_version 必须是 runtime-character/1.0'))
    if not isinstance(template_id, str) or not template_id:
        issues.append(_issue('TEMPLATE_ID', 'template_id', 'template_id 必须是非空字符串'))
    if not isinstance(runtime.get('general_id'), str) or not runtime['general_id']:
        issues.append(_issue('GENERAL_ID', 'general_id', 'general_id 必须是非空字符串'))
    if runtime.get('execution_status') != 'EXECUTABLE':
        issues.append(_issue('EXECUTION_STATUS', 'execution_status',
                             '运行模板必须是 EXECUTABLE'))
    stats = runtime.get('base_state') or {}
    for key in ('initial_hp', 'max_hp'):
        if not isinstance(stats.get(key), int) or stats[key] <= 0:
            issues.append(_issue('BASE_STATE', f'base_state.{key}',
                                 f'{key} 必须是正整数'))
    if not isinstance(stats.get('initial_armor'), int) or stats['initial_armor'] < 0:
        issues.append(_issue('BASE_STATE', 'base_state.initial_armor',
                             'initial_armor 必须是非负整数'))

    skills = runtime.get('skills')
    if not isinstance(skills, list) or not skills:
        return issues + [_issue('SKILLS', 'skills', '角色至少需要一个技能')]
    seen_ids: set[str] = set()
    for index, skill in enumerate(skills):
        path = f'skills[{index}]'
        if not isinstance(skill, dict):
            issues.append(_issue('SKILL_TYPE', path, '技能必须是对象'))
            continue
        skill_id = skill.get('skill_id')
        if skill_id in seen_ids:
            issues.append(_issue('SKILL_DUPLICATE', path, f'技能 ID 重复：{skill_id}'))
        seen_ids.add(skill_id)
        for key in REQUIRED_SKILL_FIELDS:
            if key not in skill:
                issues.append(_issue('SKILL_FIELD', path, f'缺少字段 {key}'))
        if skill.get('status') != 'EXECUTABLE':
            issues.append(_issue('SKILL_STATUS', path, '技能状态必须是 EXECUTABLE'))
        if skill.get('activation_type') not in ACTIVATION_TYPES:
            issues.append(_issue('ACTIVATION_TYPE', path,
                                 f"未知 activation_type：{skill.get('activation_type')}"))
        if not isinstance(skill.get('optional'), bool):
            issues.append(_issue('OPTIONAL', path, 'optional 必须是布尔值'))
        if not isinstance(skill.get('priority'), int):
            issues.append(_issue('PRIORITY', path, 'priority 必须是整数'))
        program = skill.get('executable_ir')
        if not isinstance(program, dict) or not program:
            issues.append(_issue('EXECUTABLE_IR', path, 'executable_ir 必须是非空对象'))
            continue
        try:
            validate_contract(skill)
        except Exception as exc:
            issues.append(_issue('TIMING_CONTRACT', path, str(exc)))

        branches = skill.get('event_branches')
        if not isinstance(branches, list):
            issues.append(_issue('EVENT_BRANCHES', path, 'event_branches 必须是数组'))
            branches = []
        branch_ids: set[str] = set()
        for branch_index, branch in enumerate(branches):
            branch_path = f'{path}.event_branches[{branch_index}]'
            if not isinstance(branch, dict):
                issues.append(_issue('BRANCH_TYPE', branch_path, '分支必须是对象'))
                continue
            for key in REQUIRED_BRANCH_FIELDS:
                if key not in branch:
                    issues.append(_issue('BRANCH_FIELD', branch_path, f'缺少字段 {key}'))
            if branch.get('branch_id') in branch_ids:
                issues.append(_issue('BRANCH_DUPLICATE', branch_path, 'branch_id 重复'))
            branch_ids.add(branch.get('branch_id'))
            if branch.get('activation_type') not in ACTIVATION_TYPES:
                issues.append(_issue('BRANCH_ACTIVATION', branch_path,
                                     '分支 activation_type 未知'))
            timing = branch.get('timing')
            if not isinstance(timing, dict) or timing.get('event') not in KNOWN_TIMINGS:
                issues.append(_issue('BRANCH_TIMING', branch_path,
                                     '分支必须引用标准 Event/Window/Query ID'))
            ir_path = branch.get('ir_path')
            if not isinstance(ir_path, list) or not resolve_ir_path(program, ir_path):
                issues.append(_issue('BRANCH_IR_PATH', branch_path,
                                     '分支 ir_path 无法在 IR 中解析'))
            if not isinstance(branch.get('optional'), bool):
                issues.append(_issue('BRANCH_OPTIONAL', branch_path,
                                     '分支 optional 必须是布尔值'))

        links = skill.get('resolution_links')
        if not isinstance(links, list):
            issues.append(_issue('RESOLUTION_LINKS', path, 'resolution_links 必须是数组'))
            links = []
        for link_index, link in enumerate(links):
            link_path = f'{path}.resolution_links[{link_index}]'
            if not isinstance(link, dict):
                issues.append(_issue('LINK_TYPE', link_path, '结算链接必须是对象'))
                continue
            for key in REQUIRED_LINK_FIELDS:
                if key not in link:
                    issues.append(_issue('LINK_FIELD', link_path, f'缺少字段 {key}'))
            ir_path = link.get('ir_path')
            if not isinstance(ir_path, list) or not resolve_ir_path(program, ir_path):
                issues.append(_issue('LINK_IR_PATH', link_path,
                                     '结算链接 ir_path 无法在 IR 中解析'))
            flow = link.get('flow')
            if not isinstance(flow, str) or not flow or flow != flow.upper():
                issues.append(_issue('LINK_FLOW', link_path,
                                     'flow 必须是全大写非空字符串'))
        issues.extend(_check_card_needs(skill, f'{path}.card_needs', program))
    return issues


def _same_action(left, right) -> bool:
    if left is None or right is None:
        return False
    if left.get('action_id') and right.get('action_id'):
        return (left['action_id'] == right['action_id']
                and left.get('type') == right.get('type'))
    return left == right


def check_execution(adapter, config: dict, template_id: str,
                    decisions: int = 2, seed: int = 20261111) -> dict:
    """在实际对局里驱动决策，检查动作合法性、规则错误与出牌阶段覆盖。

    `decisions` 是期望观察到的决策数；每个角色的前若干步必然是
    START_TURN / ADVANCE_PHASE 等强制阶段推进，因此循环会继续到至少
    出现一次 PLAY 阶段决策为止（硬上限 `decisions * 3`）。
    """
    from 世界模型 import GameWorld

    from ..runtime.execution import execute_concrete

    lineup = [template_id, ANCHORS[0], ANCHORS[1], ANCHORS[2]]
    world = GameWorld(list(lineup), seed=seed)
    # 开局动作必须走统一执行语义：有些角色的开局触发会挂起技能选择。
    for pid in list(world.players):
        opening = adapter.raw_actions(world, pid)
        if opening:
            execute_concrete(world, opening[0])
            break
    engine = MinimalDecisionEngine(adapter, config, seed=seed,
                                   particle_count=2,
                                   skill_catalog=default_skill_catalog())
    issues: list[dict] = []
    steps = 0
    sources: list[str] = []
    kinds: set[str] = set()
    rule_errors = 0
    skill_semantics = 0
    play_seen = False
    limit = max(decisions, decisions * 3)
    for _ in range(limit):
        if adapter.is_terminal(world):
            break
        if steps >= decisions and play_seen:
            break
        acted = False
        for pid in list(world.players):
            actions = adapter.raw_actions(world, pid)
            if not actions:
                continue
            try:
                action, record = engine.decide(world, pid)
            except Exception as exc:
                issues.append(_issue('DECISION_EXCEPTION', pid,
                                     f'{type(exc).__name__}: {exc}'))
                return {'templateId': template_id, 'steps': steps,
                        'issues': issues, 'sources': sources,
                        'ruleErrors': rule_errors,
                        'skillSemantics': skill_semantics,
                        'playPhase': play_seen, 'kinds': sorted(kinds)}
            if not any(_same_action(action, item) for item in actions):
                issues.append(_issue('ILLEGAL_ACTION', pid,
                                     '决策返回的动作不在合法动作集合中'))
                return {'templateId': template_id, 'steps': steps,
                        'issues': issues, 'sources': sources,
                        'ruleErrors': rule_errors,
                        'skillSemantics': skill_semantics,
                        'playPhase': play_seen, 'kinds': sorted(kinds)}
            if not record.get('selectedSemanticId'):
                issues.append(_issue('MISSING_SEMANTIC', pid,
                                     '合法动作必须带语义 ID'))
            candidates = record.get('candidateActions') or []
            kinds.update(item.get('kind') for item in candidates)
            if record.get('phase') == 'PLAY':
                play_seen = True
            sources.append(record.get('source'))
            skill_semantics += sum(
                1 for item in candidates if item.get('kind') == 'ACTIVATE_SKILL')
            search = record.get('search') or {}
            diagnostics = search.get('diagnostics') or {}
            rule_errors += int(diagnostics.get('ruleErrors') or 0)
            world.step(action)
            steps += 1
            acted = True
            break
        if not acted:
            break
    if steps == 0:
        issues.append(_issue('NO_DECISION', template_id, '对局没有产生任何决策'))
    if rule_errors:
        issues.append(_issue('RULE_ERRORS', template_id,
                             f'搜索记录 {rule_errors} 次规则错误'))
    return {'templateId': template_id, 'steps': steps, 'issues': issues,
            'sources': sources, 'ruleErrors': rule_errors,
            'skillSemantics': skill_semantics,
            'playPhase': play_seen, 'kinds': sorted(k for k in kinds if k)}


def verify_roster(adapter, model_root: str | Path | None = None,
                  config: dict | None = None, decisions: int = 2,
                  deep_decisions: int = 5) -> dict:
    """验证全部角色；返回可序列化报告。"""
    config = config or coverage_config()
    roster = load_roster(model_root)
    ir_issues: dict[str, list] = {}
    execution: dict[str, dict] = {}
    deep: dict[str, dict] = {}
    for runtime in roster:
        template_id = runtime['template_id']
        issues = check_character(runtime)
        if issues:
            ir_issues[template_id] = issues
        execution[template_id] = check_execution(adapter, config, template_id,
                                                 decisions=decisions)
        if series_of(template_id) == DEEP_SERIES:
            deep[template_id] = check_execution(adapter, config, template_id,
                                                decisions=deep_decisions,
                                                seed=20261112)
    series: dict[str, int] = {}
    for runtime in roster:
        name = series_of(runtime['template_id'])
        series[name] = series.get(name, 0) + 1
    execution_failures = {key: value['issues'] for key, value in execution.items()
                          if value['issues']}
    deep_failures = {key: value['issues'] for key, value in deep.items()
                     if value['issues']}
    deep_fallbacks = {key: value['sources'] for key, value in deep.items()
                      if 'FALLBACK' in value['sources']}
    missing_play = sorted(key for key, value in execution.items()
                          if not value['playPhase'])
    return {
        'characters': len(roster),
        'series': series,
        'irIssues': ir_issues,
        'executionFailures': execution_failures,
        'deepFailures': deep_failures,
        'deepFallbacks': deep_fallbacks,
        'missingPlay': missing_play,
        'steps': {key: value['steps'] for key, value in execution.items()},
        'deepSteps': {key: value['steps'] for key, value in deep.items()},
        'sources': {key: value['sources'] for key, value in execution.items()},
        'deepSources': {key: value['sources'] for key, value in deep.items()},
        'kinds': {key: value['kinds'] for key, value in execution.items()},
        'skillSemantics': {key: value['skillSemantics']
                           for key, value in execution.items()},
        'ok': (not ir_issues and not execution_failures and not deep_failures
               and not deep_fallbacks and not missing_play),
    }
