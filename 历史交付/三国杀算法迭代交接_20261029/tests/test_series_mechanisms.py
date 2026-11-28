import unittest
import copy
import hashlib
import json
from pathlib import Path
from world_model.core import RuleError
from world_model.series_mechanisms import (
    resolve_zhulu, strong_attack_plan, fenwu_limit, fenwu_available, WillState, GrowthState,
)


class SeriesMechanismTests(unittest.TestCase):
    def test_zhulu_two_to_many_and_ties(self):
        self.assertEqual(resolve_zhulu({'P1': 7, 'P2': 8})['winner'], 'P2')
        result = resolve_zhulu({'P1': 13, 'P2': 13, 'P3': 12, 'P4': 1})
        self.assertIsNone(result['winner'])
        self.assertEqual(len(result['non_winners']), 4)
        result = resolve_zhulu({str(i): i + 1 for i in range(8)})
        self.assertEqual(result['winner'], '7')
        self.assertEqual(resolve_zhulu({'P1': 15, 'P2': 13})['winner'], 'P1')

    def test_invalid_pindian_is_rejected(self):
        for ranks in ({'P1': 3}, {'P1': None, 'P2': 7}, {'P1': True, 'P2': 7}):
            with self.assertRaises(RuleError):
                resolve_zhulu(ranks)

    def test_strong_attack_order_and_deletion(self):
        options = ['TRADE', 'COLLECT', 'VULNERABLE', 'STRONG']
        result = strong_attack_plan(options, 'STRONG', 'COLLECT')
        self.assertEqual(result['execution_order'], ['STRONG', 'TRADE', 'COLLECT', 'VULNERABLE'])
        self.assertEqual(result['delete_after_resolution'], 'COLLECT')
        self.assertEqual(result['remaining_options'], ['TRADE', 'VULNERABLE', 'STRONG'])
        second = strong_attack_plan(result['remaining_options'], 'STRONG', 'TRADE')
        with self.assertRaises(RuleError):
            strong_attack_plan(second['remaining_options'], 'STRONG', 'VULNERABLE')
        with self.assertRaises(RuleError):
            strong_attack_plan(options, 'STRONG', 'STRONG')
        self.assertEqual(len(options), 4)

    def test_fenwu_dynamic_round_budget_and_cap(self):
        self.assertEqual(fenwu_limit(0, 0), 1)
        self.assertFalse(fenwu_available(1, 0, 0))
        self.assertTrue(fenwu_available(1, 1, 0))
        self.assertEqual(fenwu_limit(2, 1), 4)
        self.assertEqual(fenwu_limit(10, 20), 5)
        self.assertFalse(fenwu_available(5, 10, 20))
        for value in (-1, True, 1.5):
            with self.assertRaises(RuleError):
                fenwu_limit(value, 0)

    def test_will_once_per_match_and_explicit_unlimited_override(self):
        state = WillState()
        self.assertEqual(state.mode, 'XI')
        state = state.shift()
        self.assertEqual(state.mode, 'JIN')
        with self.assertRaises(RuleError):
            state.shift()
        self.assertEqual(state.shift(unlimited=True).mode, 'XI')

    def test_growth_first_use_then_advance_and_match_limit(self):
        state = GrowthState().activate(2)
        with self.assertRaises(RuleError):
            state.activate(2)
        state = state.advance().activate(2)
        with self.assertRaises(RuleError):
            state.advance().activate(2)
        self.assertEqual(state.uses, 2)

    def test_screenshot_archive_and_compiler_bindings(self):
        from world_model.runtime_compiler import load_rule_character, digest
        root = Path(__file__).resolve().parents[1]
        evidence = json.loads((root / '模型/规则IR/机制来源.json').read_text(encoding='utf8'))
        records = {r['mechanism_id']: r for r in evidence['mechanisms']}
        self.assertEqual(set(records), {'ZHULU', 'QIANGGONG', 'YIZHI', 'CHENGQI_JINXUE', 'FENWU'})
        for record in records.values():
            self.assertEqual(hashlib.sha256((root / record['image_path']).read_bytes()).hexdigest(),
                             record['image_sha256'])
        model = load_rule_character(root / '模型', '极/武/极典韦')
        self.assertEqual(model['mechanism_contracts']['FENWU']['evidence_sha256'], digest(records['FENWU']))
        needs = next(s for s in model['skills'] if s['name'] == '勍躯')['card_needs']['requirements']
        self.assertTrue(any(n['role'] == 'JUDGMENT_SUPPORT' for n in needs))
        model = load_rule_character(root / '模型', '极/权/极曹操')
        needs = next(s for s in model['skills'] if s['name'] == '得鹿')['card_needs']['requirements']
        self.assertTrue(any(n['role'] == 'PINDIAN_MATERIAL' for n in needs))

    def test_new_ir_mechanism_shape_is_fail_closed(self):
        from world_model.runtime_compiler import load_rule_character
        from world_model.structured_ir import validate_rule_ir
        from world_model.core import UnsupportedRule
        root = Path(__file__).resolve().parents[1] / '模型'
        model = load_rule_character(root, '极/权/极曹操')
        ir = copy.deepcopy(next(s for s in model['skills'] if s['name'] == '得鹿')['rule_ir'])
        ir['branches'][0]['effects'][0]['reveal'] = 'SEQUENTIAL'
        with self.assertRaises(UnsupportedRule):
            validate_rule_ir(ir)
