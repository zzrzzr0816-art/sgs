"""A–E 五级验收。

A 模型  B 技能  C 模拟器  D 搜索/克隆  E 完整对局（阶段 1 尚未运行）。

设计原则：
- 只调用既有实现，不复制规则；
- 算子清单从 standard_runtime 源码与扩展模块注册表实时推导，
  避免维护第二份清单而漂移；
- 状态只有 COMPLETE / PARTIAL / BLOCKED / INVALID / NOT_TESTED，
  E 级未运行不得标 COMPLETE。
"""
from __future__ import annotations

import copy
import inspect
import json
import re
from pathlib import Path

DONE, PARTIAL, BLOCKED, INVALID, NOT_TESTED = (
    'COMPLETE', 'PARTIAL', 'BLOCKED', 'INVALID', 'NOT_TESTED')


def _literals(text: str) -> set[str]:
    names: set[str] = set()
    for match in re.finditer(r"op\s*==\s*'([A-Z_0-9]+)'", text):
        names.add(match.group(1))
    for match in re.finditer(r"op\s+in\s*\(([^)]*)\)", text):
        for quoted in re.finditer(r"'([A-Z_0-9]+)'", match.group(1)):
            names.add(quoted.group(1))
    return names


def op_registries() -> dict:
    """从真实实现推导效果/表达式算子清单。"""
    from 世界模型.ji_runtime_extensions import modules
    from 世界模型.standard_runtime import StandardRuntime

    effects = _literals(inspect.getsource(StandardRuntime.effects))
    expressions = _literals(inspect.getsource(StandardRuntime.eval))
    ext_effects: set[str] = set()
    ext_expressions: set[str] = set()
    for module in modules():
        ext_effects |= set(getattr(module, 'EFFECTS', {}))
        ext_expressions |= set(getattr(module, 'EXPRESSIONS', {}))
    return {'effects': sorted(effects | ext_effects),
            'expressions': sorted(expressions | ext_expressions),
            'core_effects': sorted(effects), 'core_expressions': sorted(expressions),
            'extension_effects': sorted(ext_effects),
            'extension_expressions': sorted(ext_expressions)}


_EFFECT_KEYS = {'effects', 'then', 'else', 'success', 'costs'}
_EXPR_KEYS = {'when', 'condition', 'enabled_when', 'repeat', 'limit'}


def _walk_ops(node, path, in_effect, found):
    if isinstance(node, dict):
        if 'op' in node and isinstance(node['op'], str):
            found.append({'op': node['op'], 'kind': 'EFFECT' if in_effect else 'EXPR',
                          'path': '/'.join(path)})
        for key, value in node.items():
            if key == 'op':
                continue
            child_effect = in_effect
            if key in _EFFECT_KEYS:
                child_effect = True
            elif key in _EXPR_KEYS:
                child_effect = False
            _walk_ops(value, path + [str(key)], child_effect, found)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            _walk_ops(item, path + [str(index)], in_effect, found)


def usage_ops(program) -> list[dict]:
    found: list[dict] = []
    _walk_ops(program, [], False, found)
    # 顶层 effects 直接属于效果语境
    for key in ('effects', 'costs'):
        if key in program:
            _walk_ops(program[key], [key], True, found)
    unique = []
    seen = set()
    for item in found:
        signature = (item['op'], item['kind'])
        if signature in seen:
            continue
        seen.add(signature)
        unique.append(item)
    return unique


def check_model(model_root, template_id: str) -> dict:
    """A 级：身份、属性、技能引用、哈希与编译一致性。"""
    from 世界模型.runtime_compiler import compile_character, digest, load_character
    from 武将SDK.models import load_definition

    root = Path(model_root)
    index = json.loads((root / '运行角色索引.json').read_text(encoding='utf8'))
    row = next((r for r in index['characters'] if r['template_id'] == template_id), None)
    problems: list[str] = []
    if row is None:
        return {'level': 'A', 'status': INVALID, 'problems': ['不在运行角色索引中']}
    runtime = load_character(root, template_id)
    if digest(runtime) != row['sha256']:
        problems.append('运行模型哈希与索引不一致')
    archive_path = next((root / (template_id + suffix)
                         for suffix in ('.source.json', '.json')
                         if (root / (template_id + suffix)).exists()), None)
    if archive_path is None:
        problems.append('缺少开发档案')
    else:
        archive = json.loads(archive_path.read_text(encoding='utf8'))
        try:
            if compile_character(archive) != runtime:
                problems.append('开发档案重新编译结果与运行模型不一致')
        except Exception as error:  # 编译失败必须显式记录
            problems.append('开发档案编译失败: ' + str(error))
    definition = load_definition(root, template_id)
    problems.extend(definition.problems())
    for skill in runtime['skills']:
        if skill.get('status') == 'EXECUTABLE' and not skill.get('card_needs'):
            problems.append('缺少 card_needs: ' + skill['skill_id'])
    return {'level': 'A', 'status': INVALID if problems else DONE,
            'problems': problems, 'runtime_sha256': row['sha256'],
            'skill_count': len(runtime['skills'])}


def check_skill(skill: dict, registries: dict) -> dict:
    """B 级：时机、契约、审核绑定与算子存在性。"""
    from 世界模型.program_registry import resolve_program
    from 世界模型.timing import contract_for, validate_contract

    problems: list[str] = []
    blocked: list[str] = []
    notes: list[str] = []
    if skill.get('granted_only'):
        notes.append('granted_only：需被授予后才生效')
    try:
        validate_contract(skill)
    except Exception as error:
        problems.append('时机契约非法: ' + str(error))
    program = skill.get('executable_ir') or {}
    try:
        contract = contract_for(program)
        if any(skill.get(key) != value for key, value in contract.items()):
            problems.append('activation_type/timing 与程序契约不一致')
    except Exception as error:
        problems.append('程序契约无法推导: ' + str(error))
    try:
        resolve_program(skill['skill_id'], skill['name'],
                        template_id=skill['_template_id'], general_id=skill['_general_id'],
                        executable_ir=program)
    except Exception as error:
        problems.append('审核绑定校验失败: ' + str(error))
    if 'conversion' in program:
        conversion = program['conversion']
        if not conversion.get('outputs'):
            problems.append('转化技能缺少 outputs')
        if conversion.get('count') != len(set(conversion.get('zones') or [])) and \
                not isinstance(conversion.get('count'), int):
            problems.append('转化材料数量非法')
    if program.get('active') and not (program.get('effects') or program.get('costs')):
        problems.append('主动技能没有效果或成本')
    limit = program.get('limit')
    if limit is not None:
        if isinstance(limit, int) and limit < 1:
            problems.append('技能次数上限非法')
        scope = program.get('limit_scope')
        if scope is None:
            notes.append('limit_scope 缺省，运行时按 PHASE/TURN 兜底')
        elif scope not in ('TURN', 'PHASE', 'ROUND', 'MATCH'):
            problems.append('技能次数作用域非法: ' + str(scope))
    known_effects = set(registries['effects'])
    known_expr = set(registries['expressions'])
    for item in usage_ops(program):
        if item['op'] not in known_effects and item['op'] not in known_expr:
            blocked.append('缺少规则算子: ' + item['op'] + ' @' + item['path'])
    try:
        from 世界模型.skill_branches import validate_branches
        validate_branches(skill)
    except Exception as error:
        problems.append('分支契约非法: ' + str(error))
    status = INVALID if problems else BLOCKED if blocked else DONE
    result = {'level': 'B', 'status': status, 'problems': problems,
              'blocked': blocked, 'notes': notes,
              'execution_test': {'status': 'NOT_RUN_IN_PHASE1', 'passed': None}}
    return result


def _drive_actions(world, steps: int = 14) -> list:
    """在引导世界上挑选动作序列（允许枚举，因为枚举本身可能写状态）。"""
    from 世界模型.agent_api import legal_actions

    actions = []
    for _ in range(steps):
        if world.match_state['ended']:
            break
        pending = getattr(world, '_agent_pending', None)
        players = [pending['owner']] if pending else [
            p for p in world.seat_order if world.players[p].alive]
        action = None
        for player in players:
            candidates = legal_actions(world, player)
            if candidates:
                action = candidates[0]
                break
        if action is None:
            break
        world.command('agent_action', action=copy.deepcopy(action))
        actions.append(copy.deepcopy(action))
    return actions


def _replay_actions(template_id: str, seed: int, actions: list):
    """在干净世界上只执行命令，不调用 legal_actions。"""
    from 世界模型 import GameWorld

    world = GameWorld([template_id] * 4, seed=seed, strict=True, card_rules=True)
    for action in actions:
        world.command('agent_action', action=copy.deepcopy(action))
    return world


def check_world(template_id: str, seed: int = 7) -> dict:
    """C/D 级：严格加载、合法动作、枚举纯度、克隆隔离与回放一致。"""
    from 世界模型 import GameWorld
    from 世界模型.agent_api import legal_actions
    from 世界模型.simulation_copy import simulation_world

    problems: list[str] = []
    warnings: list[str] = []
    detail: dict = {}
    try:
        guide = GameWorld([template_id] * 4, seed=seed, strict=True, card_rules=True)
        actions = _drive_actions(guide)
        world = _replay_actions(template_id, seed, actions)
        detail['applied_actions'] = len(actions)
        if world.digest() != guide.digest():
            warnings.append('legal_actions 枚举会改变世界状态（skill_state 惰性写入）')
        counts = {p: len(legal_actions(world, p))
                  for p in world.seat_order if world.players[p].alive}
        detail['legal_actions'] = counts
        if not world.match_state['ended'] and sum(counts.values()) == 0:
            problems.append('存在无合法动作的非终局状态')
        digest_before = world.digest()
        clone = simulation_world(world)
        if clone.digest() != digest_before:
            problems.append('克隆后摘要不一致')
        clone.write_mark('P1', 'SDK_PROBE', 1, 1)
        if world.digest() != digest_before:
            problems.append('分支写入污染了源世界')
        replay = world.replay()
        if replay.digest() != digest_before:
            problems.append('回放摘要不一致')
    except Exception as error:
        problems.append('世界级校验失败: ' + type(error).__name__ + ': ' + str(error))
    return {'level': 'CD', 'status': INVALID if problems else DONE,
            'problems': problems, 'warnings': warnings, 'detail': detail,
            'execution_test': {'status': 'NOT_RUN_IN_PHASE1', 'passed': None}}


def _match_lineup(root: Path, template_id: str) -> list[str]:
    """Seat the subject plus deterministic partners.

    Some skills require an opposite-gender legal target (for example a male
    target restriction). The lineup is derived from the subject's reviewed IR,
    never from a character name; the partner is the first executable male in
    the runtime index.
    """
    from 世界模型.runtime_compiler import load_character

    runtime = load_character(root, template_id)
    needs_male = any((skill.get('executable_ir') or {}).get('target', {}).get('male')
                     for skill in runtime['skills'])
    if not needs_male:
        return [template_id] * 4
    index = json.loads((root / '运行角色索引.json').read_text(encoding='utf8'))
    for row in index['characters']:
        if row['template_id'] == template_id:
            continue
        try:
            candidate = load_character(root, row['template_id'])
        except Exception:
            continue
        if candidate.get('base_state', {}).get('gender') == 'male':
            return [template_id, row['template_id'], row['template_id'], row['template_id']]
    return [template_id] * 4


def _prefer_skill(candidates: list) -> dict:
    """Choose a legal action while preferring explicit skill activation.

    This never widens legality; it only picks among actions the world already
    returned. Optional trigger answers are preferred only in their structured
    ``activate`` form; a decline-first policy is used after a cycle is found.
    """
    for action in candidates:
        answer = (action.get('parameters') or {}).get('answer')
        if isinstance(answer, dict) and answer.get('activate') is True:
            return action
    for action in candidates:
        if action.get('type') in ('ACTIVATE_SKILL', 'USE_SKILL_CARD'):
            return action
    return candidates[0]


def _start_match(world, limit: int = 12) -> None:
    """Start a match while declining optional triggers that demand a choice.

    Some generals offer an optional MATCH_START trigger. The validator has no
    decision policy at that point, so declining is the only rule-neutral choice;
    retries accumulate answers until the world accepts the command.
    """
    from 世界模型.standard_runtime import SkillChoiceRequired

    choices: dict = {}
    for _ in range(limit):
        try:
            world.command('start_match', skill_choices=choices)
            return
        except SkillChoiceRequired as need:
            # 同一技能可能在初始化发牌的多张牌上重复询问，必须一次给足“放弃”。
            choices[need.owner + ':' + need.skill] = [False] * 64
    raise RuntimeError('MATCH_START still needs explicit skill choices after ' + str(limit))


def _progress_signature(world, action) -> tuple:
    """Cheap semantic signature for cycle detection.

    ``world.digest()`` covers the whole event log, which never repeats, so it
    cannot detect a repeated state/action pair and costs O(events) per step.
    This signature keeps only observable rule state plus the action itself.
    """
    players = tuple(sorted(
        (pid, player.alive, player.hp, player.max_hp, player.chained,
         len(world.cards_in(pid, '手牌')),
         sum(1 for uid in player.equipment_slots.values() if uid))
        for pid, player in world.players.items()))
    return (world.turn_state.get('number'), world.turn_state.get('actor'),
            world.turn_state.get('extra'), world.phase_state.get('phase'),
            world.phase_state.get('number'), players,
            json.dumps(action, ensure_ascii=False, sort_keys=True))


def _passive_probes(root: Path, lineup: list[str], runtime: dict) -> list[dict]:
    """Direct probes for passive rules that emit no skill event."""
    from 世界模型 import GameWorld

    world = GameWorld(lineup, seed=101, strict=True, card_rules=True)
    _start_match(world)
    subject = next(p for p in world.seat_order
                   if world.players[p].character.template_id == runtime['template_id'])
    checks = []
    for skill in runtime['skills']:
        program = skill.get('executable_ir') or {}
        sid = skill['skill_id']
        for rule in program.get('distance_rules', []):
            if not rule.get('incoming'):
                continue
            others = [p for p in world.seat_order if p != subject and world.players[p].alive]
            if not others:
                continue
            observer = others[0]
            before = world.distance(observer, subject)
            disabled = world.players[subject].character.disabled_skills
            disabled.append(sid)
            after = world.distance(observer, subject)
            disabled.remove(sid)
            checks.append({'skill_id': sid, 'kind': 'INCOMING_DISTANCE',
                           'with_skill': before, 'without_skill': after,
                           'passed': before == after + 1})
        for query in program.get('queries', []):
            if query.get('property') != 'damage_resolution':
                continue
            targets = [p for p in world.seat_order
                       if p != subject and world.players[p].alive]
            if not targets:
                continue
            target = targets[0]
            event = world.damage(subject, target, amount=1)
            checks.append({'skill_id': sid, 'kind': 'DAMAGE_AS_HP_LOSS',
                           'converted': bool(event.payload.get('converted_to_lose_hp')),
                           'final_amount': event.payload.get('final_amount'),
                           'passed': bool(event.payload.get('converted_to_lose_hp'))
                                     and event.payload.get('final_amount') == 0})
    return checks


def check_match(model_root, template_id: str, seed: int = 11,
                max_steps: int = 600, max_rounds: int = 3,
                max_repeats: int = 6) -> dict:
    """E 级：真实对局，由 agent_api 合法动作驱动。

    只使用 `legal_actions` 返回的动作，不直接改规则；达到步数上限仍未有结果
    记为 PARTIAL，不冒充 COMPLETE。被动技能用定向探针验证。
    """
    from 世界模型 import GameWorld
    from 世界模型.agent_api import legal_actions
    from 世界模型.runtime_compiler import load_character

    root = Path(model_root)
    runtime = load_character(root, template_id)
    lineup = _match_lineup(root, template_id)
    problems: list[str] = []
    detail: dict = {'lineup': lineup, 'steps': 0, 'reached_cap': False}
    world = None
    try:
        world = GameWorld(lineup, seed=seed, strict=True, card_rules=True)
        world.max_rounds = max_rounds
        _start_match(world)
        counts: dict = {}
        pending_counts: dict = {}
        prefer_activate = True
        for _ in range(max_steps):
            if world.match_state['ended']:
                break
            pending = getattr(world, '_agent_pending', None)
            if pending is not None:
                key = (pending['owner'], pending['skill'], pending['kind'],
                       pending['stage'], world.phase_state['phase'],
                       world.phase_state.get('number'))
                pending_counts[key] = pending_counts.get(key, 0) + 1
                if pending_counts[key] > 20 and prefer_activate:
                    # A rules-legal optional trigger can be re-offered forever
                    # inside one phase (for example refilling a hand that the
                    # discard phase keeps trimming). Decline optional triggers
                    # from here on; legality is unchanged.
                    prefer_activate = False
                    detail['loop_guard_engaged'] = True
            players = [pending['owner']] if pending else [
                p for p in world.seat_order if world.players[p].alive]
            action = None
            for player in players:
                candidates = legal_actions(world, player)
                if candidates:
                    action = _prefer_skill(candidates) if prefer_activate else candidates[0]
                    break
            if action is None:
                problems.append('存在无合法动作的非终局状态')
                break
            signature = _progress_signature(world, action)
            counts[signature] = counts.get(signature, 0) + 1
            if counts[signature] > max_repeats:
                if prefer_activate:
                    # Optional-trigger activation can create a rules-legal but
                    # non-terminating resource cycle (for example repeatedly
                    # refilling a hand that the discard phase must trim).
                    # Switch to a decline-first policy instead of looping.
                    prefer_activate = False
                    detail['loop_guard_engaged'] = True
                    continue
                problems.append('检测到重复状态与动作，疑似无限触发')
                break
            world.command('agent_action', action=copy.deepcopy(action))
            detail['steps'] += 1
        else:
            detail['reached_cap'] = not world.match_state['ended']
        detail['ended'] = world.match_state['ended']
        detail['winner'] = world.match_state.get('winner')
        known = {skill['skill_id'] for skill in runtime['skills']}
        observed = set()
        for event in world.events:
            if event.skill in known:
                observed.add(event.skill)
            for choice in event.payload.get('skill_choices', []) or []:
                if choice.get('skill') in known:
                    observed.add(choice['skill'])
        for key in world.usage_counter:
            if isinstance(key, tuple) and len(key) > 1 and key[1] in known:
                observed.add(key[1])
        for player in world.players.values():
            for sid in player.character.skill_state:
                if sid in known:
                    observed.add(sid)
        detail['observed_skills'] = sorted(observed)
    except Exception as error:
        problems.append('真实对局异常: ' + type(error).__name__ + ': ' + str(error))
    probes = _passive_probes(root, lineup, runtime)
    detail['passive_probes'] = probes
    if any(not probe['passed'] for probe in probes):
        problems.append('被动技能探针未通过')
    status = INVALID if problems else (PARTIAL if detail['reached_cap'] else DONE)
    return {'level': 'E', 'status': status, 'problems': problems,
            'warnings': ['达到步数上限，对局未结束'] if detail['reached_cap'] else [],
            'detail': detail,
            'execution_test': {'status': 'RUN_IN_MATCH', 'passed': status == DONE}}


def validate_general(model_root, template_id: str, registries: dict, levels: str = 'ABCD') -> dict:
    from 世界模型.runtime_compiler import load_character

    root = Path(model_root)
    runtime = load_character(root, template_id)
    result = {'template_id': template_id, 'general_id': runtime['general_id'],
              'levels': {}, 'skills': []}
    if 'A' in levels:
        result['levels']['A'] = check_model(root, template_id)
    for skill in runtime['skills']:
        enriched = dict(skill, _template_id=runtime['template_id'], _general_id=runtime['general_id'])
        skill_result = {'skill_id': skill['skill_id'], 'name': skill['name'],
                        'activation_type': skill.get('activation_type')}
        if 'B' in levels:
            skill_result['B'] = check_skill(enriched, registries)
        result['skills'].append(skill_result)
    if 'CD' in levels or ('C' in levels or 'D' in levels):
        result['levels']['CD'] = check_world(template_id)
    if 'E' in levels:
        result['levels']['E'] = check_match(root, template_id)
    order = {INVALID: 0, BLOCKED: 1, PARTIAL: 2, NOT_TESTED: 3, DONE: 4}
    statuses = [value['status'] for value in result['levels'].values()]
    statuses += [row['B']['status'] for row in result['skills'] if 'B' in row]
    warnings = [item for value in result['levels'].values() for item in value.get('warnings', [])]
    warnings += [item for row in result['skills'] for item in (row.get('B') or {}).get('notes', [])]
    result['warnings'] = sorted(set(warnings))
    worst = min(statuses, key=lambda s: order[s]) if statuses else NOT_TESTED
    # E 级未运行时，A–D 全通过也只能是 PARTIAL；运行 E 后才允许 COMPLETE。
    result['status'] = worst if 'E' in levels else (PARTIAL if worst == DONE else worst)
    return result


def validate_all(model_root, levels: str = 'ABCD') -> dict:
    from 武将SDK.models import all_templates, runnable_templates

    root = Path(model_root)
    registries = op_registries()
    executed = [{'template_id': tid, **validate_general(root, tid, registries, levels)}
                for tid in runnable_templates(root)]
    uncompiled = [{'template_id': row['template_id'], 'name': row.get('name'),
                   'status': NOT_TESTED,
                   'reason': '未编译，无运行模型'}
                  for row in all_templates(root) if row.get('execution_status') != 'EXECUTABLE']
    summary: dict[str, int] = {}
    for row in executed:
        summary[row['status']] = summary.get(row['status'], 0) + 1
    return {'schema_version': 'general-sdk-validation/1.0',
            'levels': levels,
            'op_registry': {key: len(value) for key, value in registries.items() if isinstance(value, list)},
            'summary': summary,
            'executable_characters': len(executed),
            'executable_skills': sum(len(row['skills']) for row in executed),
            'uncompiled_characters': len(uncompiled),
            'characters': executed,
            'uncompiled': uncompiled}


def write_report(report: dict, path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
