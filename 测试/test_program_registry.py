"""Exact reviewed IDs; temporary compilation never writes project assets."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from 世界模型 import GameWorld, UnsupportedRule
from 世界模型.program_registry import binding_for, registry_fingerprint, resolve_program
from 世界模型.runtime_compiler import compile_all, compile_character, digest, load_character
from 世界模型.standard_runtime import PROGRAMS
from 世界模型.rule_capabilities import RuleCapabilities

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / '武将建模'


def source(tid='标/谋/周瑜'):
    return json.loads((MODELS / (tid + '.source.json')).read_text(encoding='utf8'))


class RegistryTests(unittest.TestCase):
    def resolve(self, model, skill=None):
        s = skill or model['skills'][0]
        return resolve_program(s['skill_id'], s['name'], template_id=model['template_id'],
                               general_id=model['general_id'], executable_ir=s['executable_ir'],
                               source_text=s.get('source_text'))

    def test_exact_id_source_name_and_program_binding(self):
        m = source()
        for s in m['skills']:
            b = binding_for(s['skill_id'])
            self.assertEqual(b['source_text_sha256'], hashlib.sha256(s['source_text'].encode('utf8')).hexdigest())
            self.assertEqual(b['program_sha256'], digest(s['executable_ir']))
            self.assertEqual(self.resolve(m, s), s['executable_ir'])
            with self.assertRaises(UnsupportedRule):
                resolve_program('limited.谋周瑜.skill_' + ('2' if s['name'] == '反间' else '1'),
                                s['name'], template_id='限定/谋/谋周瑜', general_id='limited.谋周瑜',
                                executable_ir=s['executable_ir'], source_text=s['source_text'])
        self.assertEqual(len(registry_fingerprint()), 64)

    def test_unknown_same_name_and_prefix_ids_never_fallback(self):
        m = source()
        for sid in ('unknown', 'standard.zhou_yu.skill_999', 'standard.zhou_yu.skill_1.extra'):
            s = copy.deepcopy(m['skills'][0]); s['skill_id'] = sid
            with self.subTest(sid=sid), self.assertRaises(UnsupportedRule):
                self.resolve(m, s)

    def test_compiler_rejects_source_identity_or_ir_drift_with_and_without_review(self):
        for kind in ('skill_id', 'name', 'source_text', 'executable_ir', 'template_id', 'general_id'):
            for review in (True, False):
                m = source()
                if kind in ('template_id', 'general_id'):
                    m[kind] += '.wrong'
                elif kind == 'executable_ir':
                    m['skills'][0]['executable_ir']['effects'][0]['unexpected'] = True
                else:
                    m['skills'][0][kind] += '.wrong'
                with self.subTest(kind=kind, review=review), self.assertRaises(UnsupportedRule):
                    compile_character(m, review=review)

    def test_definition_library_changes_cannot_reauthorize_binding(self):
        m = source()
        changed = copy.deepcopy(PROGRAMS['反间'])
        changed['limit'] = 99
        with patch.dict(PROGRAMS, {'反间': changed}):
            with self.assertRaises(UnsupportedRule):
                self.resolve(m)
            # Even a caller copying the altered definition must fail its reviewed hash.
            m['skills'][0]['executable_ir'] = changed
            with self.assertRaises(UnsupportedRule):
                self.resolve(m)

    def test_registry_returns_detached_data(self):
        m = source()
        first = self.resolve(m)
        first.clear()
        b = binding_for(m['skills'][0]['skill_id']); b['name'] = 'changed'
        self.assertEqual(self.resolve(m), m['skills'][0]['executable_ir'])
        self.assertEqual(binding_for(m['skills'][0]['skill_id'])['name'], '反间')

    def test_all_27_runtime_compiles_and_installs_identically(self):
        index = json.loads((MODELS / '运行角色索引.json').read_text(encoding='utf8'))
        count = 0
        for entry in index['characters']:
            tid = entry['template_id']
            runtime = load_character(MODELS, tid)
            self.assertEqual(compile_character(source(tid)), runtime)
            self.assertEqual(compile_character(source(tid), review=False), runtime)
            w = GameWorld([tid] * 4, card_rules=False)
            for skill in runtime['skills']:
                if skill.get('granted_only'):
                    # Inert until gained; the reviewed binding is still compiled.
                    self.assertNotIn(('P1', skill['skill_id']), w.standard_runtime.installed)
                    count += 1
                    continue
                installed = w.standard_runtime.installed[('P1', skill['skill_id'])]
                self.assertEqual(installed['program'], skill['executable_ir'])
                self.assertEqual(installed['program_sha256'], digest(skill['executable_ir']))
                self.assertIn('card_needs', skill)
                count += 1
        self.assertEqual(len(index['characters']),
                         len(json.loads((MODELS / '运行角色索引.json').read_text(encoding='utf8'))['characters']))
        self.assertEqual(count, sum(len(load_character(MODELS, e['template_id'])['skills'])
                                    for e in index['characters']))

    def test_install_rejects_forged_id_renamed_skill_and_cross_template_graft(self):
        for mode in ('unknown_id', 'mou_same_name', 'renamed', 'ir', 'template', 'general', 'source_prose'):
            w = GameWorld(['标/谋/周瑜'] * 4, strict=False, card_rules=False)
            model = w.templates['标/谋/周瑜']
            if mode == 'template':
                model['template_id'] = '限定/谋/谋周瑜'
            elif mode == 'general':
                model['general_id'] = 'limited.谋周瑜'
            elif mode == 'source_prose':
                model['skills'][0]['source_text'] = source()['skills'][0]['source_text']
            elif mode == 'ir':
                model['skills'][0]['executable_ir']['limit'] = 99
            elif mode == 'renamed':
                model['skills'][0]['name'] = '英姿'
            else:
                model['skills'][0]['skill_id'] = 'unknown' if mode == 'unknown_id' else 'limited.谋周瑜.skill_2'
            with self.subTest(mode=mode), self.assertRaises(UnsupportedRule):
                w.standard_runtime.install(w, 'P1')
            self.assertFalse(w.standard_runtime.installed)
            self.assertFalse(w._native_skill_ids)

    def test_partial_baiyi_stays_blocked_and_reviewed_mou_is_executable(self):
        b = binding_for('myriad.司马师.skill_2')
        self.assertNotEqual(b['template_execution_status_at_review'], 'EXECUTABLE')
        with self.assertRaises(UnsupportedRule):
            GameWorld(['万象/兑/司马师'] * 4)
        world = GameWorld(['限定/谋/谋周瑜'] * 4)
        self.assertEqual(len(world.standard_runtime.installed), 8)
        m = source('限定/谋/谋周瑜')
        inspected = compile_character(m, review=False)
        self.assertEqual(inspected['execution_status'], 'EXECUTABLE')
        self.assertTrue(all(s['status'] == 'EXECUTABLE' for s in inspected['skills']))

    def test_compile_all_only_in_temp_copy_preserves_every_original_runtime_byte(self):
        index = json.loads((MODELS / '运行角色索引.json').read_text(encoding='utf8'))
        originals = {e['path']: (MODELS / e['path']).read_bytes() for e in index['characters']}
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            (target / '世界').mkdir()
            shutil.copyfile(MODELS / '角色索引.json', target / '角色索引.json')
            for entry in index['characters']:
                relative = entry['template_id'] + '.source.json'
                (target / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(MODELS / relative, target / relative)
            compiled = compile_all(target)
            self.assertEqual(len(compiled), len(index['characters']))
            self.assertEqual(sum(r['skill_count'] for r in compiled),
                             sum(len(load_character(MODELS, e['template_id'])['skills'])
                                 for e in index['characters']))
            for relative, data in originals.items():
                self.assertEqual((target / relative).read_bytes(), data)
                self.assertEqual((MODELS / relative).read_bytes(), data)
            self.assertEqual((target / '运行角色索引.json').read_bytes(),
                             (MODELS / '运行角色索引.json').read_bytes())

    def test_registry_data_invalidates_capability_version_without_python_changes(self):
        import 世界模型.program_registry as registry
        original = registry.REGISTRY_PATH.read_bytes()
        before = RuleCapabilities().ruleset_version
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'registry.json'
            # Harmless representation change remains valid, yet invalidates the fingerprint.
            path.write_bytes(original + b'\n')
            with patch.object(registry, 'REGISTRY_PATH', path):
                self.assertNotEqual(registry_fingerprint(), hashlib.sha256(original).hexdigest())
                self.assertNotEqual(RuleCapabilities().ruleset_version, before)
                altered = json.loads(original)
                altered['bindings'][0]['source_text_sha256'] = '0' * 64
                path.write_text(json.dumps(altered, ensure_ascii=False), encoding='utf8')
                entry = altered['bindings'][0]
                m = json.loads((MODELS / (entry['template_id'] + ('.source.json' if
                    (MODELS / (entry['template_id'] + '.source.json')).exists() else '.json'))).read_text(encoding='utf8'))
                with self.assertRaises(UnsupportedRule):
                    compile_character(m)
                altered['bindings'].append(copy.deepcopy(altered['bindings'][0]))
                path.write_text(json.dumps(altered), encoding='utf8')
                with self.assertRaises(UnsupportedRule):
                    registry_fingerprint()

    def test_observe_legal_step_and_replay_keep_runtime_card_needs(self):
        w = GameWorld(['标/主/刘备', '标/谋/周瑜', '标/虎/关羽', '标/虎/张飞'])
        w.command('start_match')
        obs = w.observe('P1')
        for model in obs['character_models'].values():
            for skill in model['skills']:
                self.assertIn('card_needs', skill)
        actions = w.legal_actions('P1')
        self.assertTrue(actions)
        w.step(actions[0])
        self.assertEqual(w.digest(), w.replay().digest())
