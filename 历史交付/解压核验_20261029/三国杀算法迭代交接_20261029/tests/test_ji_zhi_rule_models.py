import copy
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from scripts.ji_zhi_rule_specs import RULES, SKIPPED
from scripts.model_ji_zhi import build
from world_model import GameWorld, UnsupportedRule
from world_model.runtime_compiler import compile_rule_models, digest, load_rule_character
from world_model.structured_ir import validate_rule_ir

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / '模型'


class JiZhiRuleModelTests(unittest.TestCase):
    def setUp(self):
        self.index = json.loads((MODELS / '规则IR/索引.json').read_text(encoding='utf8'))

    def compiled(self, name):
        row = next(r for r in self.index['characters'] if r['name'] == name)
        return json.loads((MODELS / row['compiled_path']).read_text(encoding='utf8'))

    def skill(self, name, skill):
        return next(s for s in self.compiled(name)['skills'] if s['name'] == skill)

    def test_exact_source_coverage_and_explicit_execution_boundary(self):
        catalog = json.loads((MODELS / '角色索引.json').read_text(encoding='utf8'))
        rows = [r for r in catalog['characters'] if r['template_id'].split('/')[0] in ('极', '志')]
        self.assertEqual((len(RULES), len(SKIPPED)), (44, 1))
        self.assertEqual(sum(r['skill_count'] for r in self.index['characters']), 98)
        self.assertEqual(sum(r['skill_count'] for r in self.index['skipped']), 2)
        self.assertEqual({r['template_id'] for r in rows},
                         {r['template_id'] for r in self.index['characters'] + self.index['skipped']})
        for row in self.index['characters']:
            model = self.compiled(row['name'])
            original = json.loads((MODELS / row['original_source_path']).read_text(encoding='utf8'))
            self.assertEqual(model['base_state'], original['base_state'])
            self.assertEqual([s['skill_id'] for s in model['skills']], [s['skill_id'] for s in original['skills']])
            self.assertFalse(model['game_runtime_compatible'])
            self.assertEqual(model['execution_status'], 'NOT_INSTALLED')
            self.assertNotIn('source', model)
            for s in model['skills']:
                self.assertNotIn('source_text', s)
                validate_rule_ir(s['rule_ir'])
                self.assertEqual(s['card_needs']['semantics'], 'DECISION_SUPPORT_NOT_LEGALITY_OR_GIFT_COMMAND')
            installed=json.loads((MODELS/'运行角色索引.json').read_text(encoding='utf8'))
            if row['template_id'] in {r['template_id'] for r in installed['characters']}:
                # Authoring IR stays separate even after a reviewed executable
                # program is installed through the runtime compiler.
                world=GameWorld([row['template_id']]*4)
                self.assertEqual(len(world.standard_runtime.installed),len(model['skills'])*4)
            else:
                with self.assertRaises(UnsupportedRule):
                    GameWorld([row['template_id']] * 4)

    def test_skipped_models_are_unchanged_and_not_generated(self):
        for row in self.index['skipped']:
            path = MODELS / row['source_path']
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), row['source_file_sha256'])
            for folder in ['来源', '编译']:
                self.assertFalse((MODELS / '规则IR' / folder / (row['template_id'] + '.json')).exists())

    def test_source_tamper_does_not_replace_compiled_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = copy.deepcopy(self.index)
            row = index['characters'][0]
            index['characters'] = [row]
            (root / '规则IR').mkdir()
            shutil.copyfile(MODELS / '规则IR/机制来源.json', root / '规则IR/机制来源.json')
            for key in ('source_path', 'original_source_path', 'compiled_path'):
                target = root / row[key]
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(MODELS / row[key], target)
            source = json.loads((root / row['source_path']).read_text(encoding='utf8'))
            source['skills'][0]['source_text'] += 'changed'
            row['source_sha256'] = digest(source)
            (root / row['source_path']).write_text(json.dumps(source), encoding='utf8')
            (root / '规则IR/索引.json').write_text(json.dumps(index), encoding='utf8')
            before = (root / row['compiled_path']).read_bytes()
            with self.assertRaises(UnsupportedRule):
                compile_rule_models(root)
            self.assertEqual((root / row['compiled_path']).read_bytes(), before)

    def test_ai_packet_never_reads_source_and_preserves_all_branches(self):
        from world_model.agent_api import structured_rule_packet
        read = Path.read_text
        def guarded(path, *args, **kwargs):
            if '来源' in path.parts or path.name == '角色索引.json':
                raise AssertionError('AI packet tried to read authoring prose')
            return read(path, *args, **kwargs)
        tids = [r['template_id'] for r in self.index['characters']]
        with patch.object(Path, 'read_text', guarded):
            packet = structured_rule_packet(MODELS, tids + tids[:1])
        self.assertEqual(len(packet['character_models']), 44)
        for row in self.index['characters']:
            self.assertEqual(packet['character_models'][row['template_id']], self.compiled(row['name']))

    def test_compiled_model_tamper_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            row = self.index['characters'][0]
            (root / '规则IR').mkdir()
            shutil.copyfile(MODELS / '规则IR/索引.json', root / '规则IR/索引.json')
            path = root / row['compiled_path']
            path.parent.mkdir(parents=True)
            model = self.compiled(row['name'])
            model['skills'][0]['rule_ir']['branches'][0]['effects'] = []
            path.write_text(json.dumps(model), encoding='utf8')
            with self.assertRaises(UnsupportedRule):
                load_rule_character(root, row['template_id'])

    def test_unknown_event_and_effect_are_rejected(self):
        good = self.skill('极孙策', '平江')['rule_ir']
        for field in ('event', 'effect', 'scope'):
            bad = copy.deepcopy(good)
            b = bad['branches'][0]
            if field == 'event':
                b['timing'][0]['event'] = 'CUSTOM_UNREGISTERED'
            elif field == 'effect':
                b['effects'][0]['op'] = 'INFER_FROM_TEXT'
            else:
                b['usage_limits'][0]['scope'] = 'FOREVERISH'
            with self.assertRaises(UnsupportedRule):
                validate_rule_ir(bad)

    def test_response_and_rescue_branches_are_preserved_without_playing_permission(self):
        model = self.skill('极蔡文姬', '悲笳')['rule_ir']
        events = {t['event'] for b in model['branches'] for t in b['timing']}
        self.assertTrue({'PHASE_ACTIVE_WINDOW', 'RESPONSE_WINDOW_OPEN', 'DYING_RESPONSE'} <= events)
        self.assertTrue(all('杀' not in t.get('responses', [])
                            for b in model['branches'] for t in b['timing']))
        self.assertEqual(self.skill('极大乔', '相知')['rule_ir']['state']['rhythm']['initial'], 'PING')
        self.assertEqual(self.skill('志曹操', '贰材')['rule_ir']['state']['will']['initial'], 'XI')

    def test_dependencies_keep_cost_direction_and_conditional_equipment(self):
        needs = self.skill('极蔡文姬', '悲笳')['card_needs']['requirements']
        self.assertTrue(any(n['role'] == 'CONVERSION_MATERIAL' for n in needs))
        # Basic-card output is a family query; this model does not invent a forced crossbow gift.
        for model in [self.compiled(r['name']) for r in self.index['characters']]:
            for skill in model['skills']:
                for need in skill['card_needs']['requirements']:
                    if need['role'] == 'EQUIPMENT_SYNERGY':
                        self.assertFalse(need['mandatory'])
                        self.assertIn('SLASH_QUOTA_IS_BOTTLENECK', need['conditions'])
        self.assertTrue(any(n['role'] == 'OTHER_PLAYER_SELECTION'
                            for n in self.skill('极荀彧', '先识')['card_needs']['requirements']))
        for n in self.skill('极张春华', '情逝')['card_needs']['requirements']:
            if n['role'] == 'TRIGGER_CARD':
                self.assertNotEqual(n.get('resource_direction'), 'GIFT_COMMAND')

    def test_rebuild_is_deterministic_and_preserves_existing_game_index(self):
        original = (MODELS / '运行角色索引.json').read_bytes()
        before = {p: p.read_bytes() for p in (MODELS / '规则IR').rglob('*') if p.is_file()}
        build()
        self.assertEqual(original, (MODELS / '运行角色索引.json').read_bytes())
        self.assertTrue(all(p.read_bytes() == data for p, data in before.items()))


if __name__ == '__main__':
    unittest.main()
