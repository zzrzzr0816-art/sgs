"""Read-only, evidence-bounded rule inventory for local planners.

This is metadata, never an action legality oracle. Build once, query detached
JSON copies. Installation probes do not prove execution of every skill branch.
No compilation output is written and no provider, game UI or vision is used.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from .core import GameWorld, UnsupportedRule
from .runtime_compiler import compile_character, digest, load_character, load_rule_character
from .skill_branches import resolve
from .timing import EVENTS, WINDOWS, QUERIES, PHASES, validate_contract

SCHEMA_VERSION = 'rule-capabilities/1.0'
ROOT = Path(__file__).resolve().parents[1]

# Narrow, authored mappings: a passing case proves only its stated scope.
TEST_SCOPES = {
    ('test_skill_phase_contracts.PhaseExecutionTests', 'test_all_standard_phase_events_execute_and_replay'):
        {'scope': 'SIX_PHASE_START_END_AND_REPLAY', 'timing_ids': [prefix + p for p in PHASES
                                                               for prefix in ('PHASE_START_', 'PHASE_END_')]},
    ('test_skill_phase_contracts.PhaseExecutionTests', 'test_phase_usage_key_changes_and_disabled_skill_is_not_legal'):
        {'scope': 'ZHIHENG_PHASE_QUOTA_EXTRA_TURN_DISABLE', 'skill_names': ['制衡']},
    ('test_skill_phase_contracts.PhaseExecutionTests', 'test_expiry_at_phase_and_turn_boundaries_is_executed'):
        {'scope': 'GENERIC_MODIFIER_EXPIRY_AND_REPLAY', 'timing_ids': ['PHASE_END', 'TURN_END']},
    ('test_skill_phase_contracts.PhaseExecutionTests', 'test_skipped_phase_does_not_emit_normal_start_or_end'):
        {'scope': 'SKIPPED_JUDGE_EVENT_AND_REPLAY', 'timing_ids': ['PHASE_SKIPPED']},
    ('test_timing_usage.TimingUsageTests', 'test_rende_counter_and_choice_are_children_of_real_move'):
        {'scope': 'RENDE_COUNTER_CHOICE_CAUSALITY_AND_REPLAY', 'skill_names': ['仁德']},
    ('test_turn_zone_lifecycle.TurnZoneTests', 'test_pending_dying_blocks_turn_end_and_preserves_processing'):
        {'scope': 'GENERIC_PENDING_DYING_BLOCKS_TURN_END', 'timing_ids': []},
}


def _walk(value, path=()):
    if isinstance(value, dict):
        yield list(path), value
        for key, child in value.items():
            yield from _walk(child, (*path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, (*path, index))


def _ref(file, symbol):
    return {'file': file, 'symbol': symbol, 'status': 'CODE_REFERENCE'}


def _emitter_references():
    """Literal calls only: registration/word presence is not emission evidence."""
    result = {}
    for name in ('core.py', 'card_rules.py', 'standard_runtime.py'):
        path = Path(__file__).with_name(name)
        tree = ast.parse(path.read_text(encoding='utf8'))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == '_stage' and len(node.args) >= 2
                    and isinstance(node.args[1], ast.Constant)
                    and node.args[1].value in EVENTS | WINDOWS | QUERIES):
                result.setdefault(node.args[1].value, []).append({
                    'file': '世界模型/' + name, 'line': node.lineno,
                    'status': 'LITERAL_STAGE_CALL_NOT_EXECUTION_PROOF'})
    return result


def _lifecycle(program):
    nodes = list(_walk(program))
    return {
        'explicit_usage': [dict(ir_path=path, **{k: n[k] for k in
            ('limit', 'limit_scope', 'phase_limit', 'scope', 'counter') if k in n})
            for path, n in nodes if 'limit' in n or 'phase_limit' in n or n.get('op') == 'COUNTER_ADD'],
        'explicit_expiry': [{'ir_path': p, 'expires': n['expires']} for p, n in nodes if 'expires' in n],
        'active_default_limit_scope': 'PHASE' if program.get('active') and program.get('limit') else None,
        'active_order': ['VALIDATE', 'SKILL_ACTIVATE', 'PHASE_ACTIVE_WINDOW',
                         'SKILL_ACTIVATE_STAGE', 'COSTS', 'USAGE_INCREMENT', 'EFFECTS', 'SKILL_END']
                        if program.get('active') else None,
        'suspension': {'status': 'CODE_REFERENCE_NOT_BRANCH_EXECUTION',
                       'pending': ['pending_skills', 'pending_uses', 'resolution_stack'],
                       'code': [_ref('世界模型/standard_runtime.py', 'StandardRuntime.activate'),
                                _ref('世界模型/standard_runtime.py', 'StandardRuntime.resume')]},
        'semantics_to_verify': ['EXTRA_PHASE', 'EXTRA_TURN', 'ROUND_COUNTER',
                                'SKIPPED_PHASE_EXPIRY', 'DEATH_PENDING_CONTINUATION',
                                'DISABLE_REENABLE_PERSISTENCE'],
        'verification_status': 'NOT_VERIFIED_PER_SKILL',
    }


def _branch_report(skill, installed):
    result = []
    routes = {'ACTIVE': 'activate', 'LIMITED': 'activate', 'TRANSFORMATION': 'use_conversion',
              'TRIGGERED_OPTIONAL': 'install', 'TRIGGERED_MANDATORY': 'install',
              'PASSIVE_MODIFIER': 'query', 'LOCKED': 'card_property'}
    for branch in skill['event_branches']:
        item = deepcopy(branch)
        item['bound_ir'] = deepcopy(resolve(skill['executable_ir'], branch['ir_path']))
        item['code_evidence'] = ([_ref('世界模型/core.py','GameWorld.rescue_skill')]
            if branch['activation_type']=='SPECIAL' and branch['timing']['event']=='DYING_RESPONSE' else
            [_ref('世界模型/core.py','GameWorld.response_allowed')] if branch['ir_path']==['blocked_opponent_responses'] else
            [_ref('世界模型/standard_runtime.py','StandardRuntime.' + routes[branch['activation_type']])])
        item['installation_status'] = 'INSTALLED_PROBE' if installed else 'NOT_INSTALLED'
        item['execution_test'] = {'status': 'NOT_VERIFIED_PER_BRANCH', 'passed': None}
        result.append(item)
    return result


class RuleCapabilities:
    """Snapshot actual runtime/source bindings and supplemental NOT_INSTALLED IR.

    A fresh build rejects stale/tampered runtime, source, or supplemental hashes.
    Consumers must compare ruleset_version and ask GameWorld.legal_actions for
    current legality; `executable` only means validated, installed rule slice.
    """

    def __init__(self, model_root=None):
        root = Path(model_root) if model_root is not None else ROOT / '武将建模'
        index = json.loads((root / '运行角色索引.json').read_text(encoding='utf8'))
        self._rows = []
        for entry in index['characters']:
            tid = entry['template_id']
            runtime = load_character(root, tid)
            source_path = root / (tid + '.source.json')
            source = json.loads(source_path.read_text(encoding='utf8'))
            if runtime != compile_character(source):
                raise UnsupportedRule('Runtime/source mismatch: ' + tid)
            # Probe the real installer against the verified snapshot, without a match.
            world = GameWorld([tid] * 4, strict=False, card_rules=False)
            world.templates[tid] = deepcopy(runtime)
            world.standard_runtime.install(world, 'P1')
            for skill in runtime['skills']:
                validate_contract(skill)
                sid = skill['skill_id']
                installed = ('P1', sid) in world.standard_runtime.installed
                if not installed and not skill.get('granted_only'):
                    raise UnsupportedRule('Installer did not install: ' + sid)
                row = {
                    'template_id': tid, 'skill_id': sid, 'name': skill['name'],
                    'execution_status': runtime['execution_status'], 'executable': True,
                    'source_evidence': {'path': tid + '.source.json', 'sha256': digest(source),
                                        'status': 'COMPILER_REVIEW_MATCH'},
                    'runtime_evidence': {'path': entry['path'], 'sha256': digest(runtime),
                                         'status': 'HASH_AND_INSTALLATION_VERIFIED'},
                    'activation_type': skill['activation_type'], 'skill_class': skill['skill_class'],
                    'skill_ir': deepcopy(skill['executable_ir']), 'timing': deepcopy(skill['timing']),
                    'branches': _branch_report(skill, installed),
                    'resolution_links': deepcopy(skill['resolution_links']),
                    'card_needs': deepcopy(skill['card_needs']),
                    'lifecycle': _lifecycle(skill['executable_ir']),
                    'missing_mechanisms': [],
                    'execution_test': {'status': 'NOT_VERIFIED_PER_SKILL', 'passed': None},
                }
                if skill.get('granted_only'):
                    # Present in the template but inert until an awakening or
                    # transfer installs it for the owner.
                    row['granted_only'] = True
                    row['installation_status'] = 'GATED_UNTIL_GAINED'
                self._rows.append(row)
        supplemental_index = root / '规则IR/索引.json'
        supplemental = json.loads(supplemental_index.read_text(encoding='utf8'))
        for entry in supplemental['characters']:
            model = load_rule_character(root, entry['template_id'])
            if model['execution_status'] != 'NOT_INSTALLED':
                raise UnsupportedRule('Supplemental promotion requires capability review')
            for skill in model['skills']:
                ir = skill['rule_ir']
                self._rows.append({
                    'template_id': model['template_id'], 'skill_id': skill['skill_id'],
                    'name': skill['name'], 'execution_status': 'NOT_INSTALLED', 'executable': False,
                    'source_evidence': {'sha256': ir['source_sha256'], 'status': 'ARCHIVED_SOURCE_BINDING'},
                    'runtime_evidence': {'path': entry['compiled_path'], 'sha256': digest(model),
                                         'status': 'SUPPLEMENTAL_HASH_ONLY'},
                    'skill_ir': deepcopy(ir), 'timing': [deepcopy(t) for b in ir['branches'] for t in b['timing']],
                    'branches': deepcopy(ir['branches']), 'card_needs': deepcopy(skill['card_needs']),
                    'missing_mechanisms': ['STRUCTURED_IR_INTERPRETER_NOT_INSTALLED'],
                    'rule_dependencies': deepcopy(ir.get('rule_dependencies', [])),
                    'execution_test': {'status': 'NOT_INSTALLED', 'passed': None},
                })
        code_hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in sorted(Path(__file__).parent.glob('*.py'))}
        test_hashes = {p: hashlib.sha256((ROOT / '测试' / (p + '.py')).read_bytes()).hexdigest()
                       for p in sorted({key[0].split('.')[0] for key in TEST_SCOPES})}
        from .program_registry import registry_fingerprint
        self.ruleset_version = digest({'index': index, 'supplemental': supplemental,
                                       'sources': [r['source_evidence'] for r in self._rows],
                                       'code': code_hashes, 'evidence_tests': test_hashes,
                                       'program_registry': registry_fingerprint()})
        self._emitters = _emitter_references()

    def query(self, *, template_id=None, skill_id=None, timing_id=None, phase=None, executable_only=True):
        """Exact IDs; empty result means no matched inventory, never illegal action.

        phase filters explicitly declared constraints only. Unconstrained response
        windows are not silently assigned to PLAY (use timing_id for those).
        """
        if timing_id is not None and timing_id not in EVENTS | WINDOWS | QUERIES:
            raise ValueError('Unknown standard timing ID: ' + timing_id)
        if phase is not None and phase not in PHASES:
            raise ValueError('Unknown phase: ' + phase)
        return deepcopy([r for r in self._rows
            if (not executable_only or r['executable'])
            and (template_id is None or r['template_id'] == template_id)
            and (skill_id is None or r['skill_id'] == skill_id)
            and (timing_id is None and phase is None or any(
                (timing_id is None or t['event'] == timing_id) and
                (phase is None or t.get('phase') == phase or t['event'] in
                 ('PHASE_START_' + phase, 'PHASE_END_' + phase)) for t in r['timing']))])

    def report(self, *, junit_path=None, tested_ruleset_version=None):
        """Optionally attach local runner evidence, never all-branch certification.

        Caller must retain the version captured BEFORE the run. JUnit is a local
        runner artifact, not authenticated proof; an absent/failed/skipped case
        never becomes a pass. Default inventory has no asserted test passes.
        """
        evidence = []
        artifact = None
        if junit_path is not None:
            if tested_ruleset_version != self.ruleset_version:
                raise ValueError('Test evidence ruleset version mismatch')
            data = Path(junit_path).read_bytes()
            artifact = {'path': str(junit_path), 'sha256': hashlib.sha256(data).hexdigest(),
                        'ruleset_version': tested_ruleset_version, 'origin': 'CALLER_LOCAL_JUNIT'}
            for case in ET.fromstring(data).iter('testcase'):
                key = ((case.get('classname') or '').removeprefix('tests.'), case.get('name'))
                if key not in TEST_SCOPES:
                    continue
                passed = not any(case.find(tag) is not None for tag in ('failure', 'error', 'skipped'))
                evidence.append(dict(deepcopy(TEST_SCOPES[key]), test_id='::'.join(key), passed=passed,
                                     status='RECORDED_PASS' if passed else 'NOT_PASSED'))
        rows = self.query(executable_only=False)
        for row in rows:
            row['focused_test_evidence'] = [deepcopy(e) for e in evidence
                                           if row['executable'] and row['name'] in e.get('skill_names', [])]
        matrix = []
        for node in sorted(EVENTS | WINDOWS | QUERIES):
            matched = self.query(timing_id=node)
            matrix.append({'timing_id': node, 'kind': 'EVENT' if node in EVENTS else
                           'WINDOW' if node in WINDOWS else 'QUERY',
                           'registered': True, 'installed_skill_ids': [r['skill_id'] for r in matched],
                           'declared_skill_ids': [r['skill_id'] for r in rows if any(t['event'] == node for t in r['timing'])],
                           'emitter_code': deepcopy(self._emitters.get(node, [])),
                           'focused_test_evidence': [deepcopy(e) for e in evidence if node in e.get('timing_ids', [])],
                           'execution_test': {'status': 'NOT_VERIFIED_PER_TIMING', 'passed': None}})
        installed = [r for r in rows if r['executable']]
        return {'schema_version': SCHEMA_VERSION, 'ruleset_version': self.ruleset_version,
                'semantics': 'INVENTORY_NOT_LEGALITY_OR_STRATEGY',
                'counts': {'runtime_characters': len({r['template_id'] for r in installed}),
                           'runtime_skills': len(installed), 'runtime_card_needs': sum('card_needs' in r for r in installed),
                           'not_installed_characters': len({r['template_id'] for r in rows if not r['executable']}),
                           'not_installed_skills': len(rows) - len(installed)},
                'skills': rows, 'timing_matrix': matrix,
                'test_artifact': artifact, 'focused_execution_evidence': evidence,
                'phase_matrix': [{'phase': p, 'explicit_installed_skill_ids': [r['skill_id'] for r in self.query(phase=p)],
                                  'execution_test_status': 'NOT_VERIFIED_PER_PHASE'} for p in PHASES],
                'lifecycle_code': [_ref('世界模型/core.py', 'GameWorld.end_phase'),
                                   _ref('世界模型/core.py', 'GameWorld.end_turn'),
                                   _ref('世界模型/standard_runtime.py', 'StandardRuntime.enabled'),
                                   _ref('世界模型/standard_runtime.py', 'StandardRuntime.resume')],
                'limitations': ['INSTALLATION_IS_NOT_BRANCH_EXECUTION', 'REGISTRY_IS_NOT_IMPLEMENTATION',
                                'QUERY_IS_NOT_CURRENT_LEGAL_ACTIONS', 'NO_VISUAL_OR_LIVE_GAME_EVIDENCE']}
