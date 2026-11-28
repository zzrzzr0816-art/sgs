"""W10 技能 IR Adapter 测试。"""
import json
import unittest

from 决策引擎.v2.core.errors import EngineError
from 决策引擎.v2.skills.skill_ir_adapter import (
    SCHEMA_VERSION,
    load_skill_catalog,
)
from 世界模型.timing import ACTIVATION_TYPES, EVENTS, QUERIES, WINDOWS

MODEL_ROOT = '武将建模'
KNOWN_TIMINGS = set(EVENTS) | set(WINDOWS) | set(QUERIES)


class SkillCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_skill_catalog(MODEL_ROOT)

    def test_loads_all_executable_characters(self):
        ids = self.catalog.character_ids()
        self.assertEqual(len(ids), self.catalog.diagnostics['runtimeCharacters'])
        self.assertGreaterEqual(len(ids), 73)
        for template_id in ids:
            character = self.catalog.for_character(template_id)
            self.assertTrue(character['executable'])
            self.assertTrue(character['skills'], msg=template_id)
            self.assertTrue(character['irSources'])

    def test_every_skill_timing_is_standard(self):
        for template_id in self.catalog.character_ids():
            for skill in self.catalog.skills(template_id):
                self.assertTrue(skill['timingEvents'], msg=skill['skillId'])
                for event in skill['timingEvents']:
                    self.assertIn(event, KNOWN_TIMINGS, msg=skill['skillId'])
                for branch in skill['branches']:
                    self.assertTrue(branch['branchId'])
                    self.assertIn(branch['activationType'], ACTIVATION_TYPES,
                                  msg=skill['skillId'])
                    self.assertTrue(branch['timing'], msg=skill['skillId'])
                    for entry in branch['timing']:
                        self.assertIn(entry['event'], KNOWN_TIMINGS)

    def test_supplemental_ir_skills_are_complete(self):
        complete = [skill for template_id in self.catalog.character_ids()
                    for skill in self.catalog.skills(template_id)
                    if skill['irSource'] == 'SUPPLEMENTAL_RULE_IR']
        self.assertGreater(len(complete), 0)
        for skill in complete:
            self.assertEqual(skill['missingFields'], [], msg=skill['skillId'])
            self.assertTrue(skill['branches'], msg=skill['skillId'])
            self.assertIsInstance(skill['resourceRequirements'], list)

    def test_no_unclassified_effect_ops(self):
        self.assertEqual(self.catalog.diagnostics['unclassifiedEffectOps'], [])
        strict = load_skill_catalog(MODEL_ROOT, strict_effects=True)
        self.assertEqual(strict.diagnostics['unclassifiedEffectOps'], [])

    def test_nonexecutable_focus_characters_are_blocked(self):
        blocked = self.catalog.blocked
        # 随武将逐个建模，可执行角色增加、被阻断角色减少；这里是当前快照。
        self.assertEqual(len(blocked), 39)
        self.assertEqual(len(self.catalog.blocked_for('志')), 7)
        self.assertEqual(len(self.catalog.blocked_for('极')), 8)
        self.assertEqual(len(self.catalog.blocked_for('谋')), 24)
        for entry in blocked:
            self.assertEqual(entry['reason'], 'BLOCKED_SKILL_IR')
            # 谋系列以 限定/谋/ 落库，系列名与路径首段不必相同。
            self.assertIn(entry['series'], entry['templateId'].split('/')[:2],
                          msg=entry['templateId'])
            self.assertTrue(entry['detail'])
        self.assertTrue(all(entry['hasRuleIr'] for entry in self.catalog.blocked_for('志')))
        coverage = self.catalog.diagnostics['seriesCoverage']
        self.assertEqual(coverage['志']['executable'], 0)
        self.assertEqual(coverage['谋']['modeled'], 26)
        self.assertEqual(coverage['谋']['executable'], 2)

    def test_guandi_yihan_and_wuwei_extraction(self):
        skills = {skill['name']: skill for skill in self.catalog.skills('极/武/极关羽')}
        yihan = skills['翊汉']
        self.assertEqual(yihan['irSource'], 'SUPPLEMENTAL_RULE_IR')
        self.assertEqual(yihan['timingEvents'], ['PHASE_ACTIVE_WINDOW'])
        self.assertEqual(yihan['usageLimits'][0]['count'], 1)
        self.assertEqual(yihan['usageLimits'][0]['scope'], 'PHASE')
        ops = {item['op'] for item in yihan['irreversibleEffects']}
        self.assertEqual(ops, {'REVEAL', 'MOVE_CARDS', 'USE_CARD'})
        roles = {item['role'] for item in yihan['resourceRequirements']}
        self.assertIn('TRIGGER_CARD', roles)

        wuwei = skills['武威']
        self.assertEqual(wuwei['timingEvents'], ['PHASE_ACTIVE_WINDOW'])
        roles = {item['role'] for item in wuwei['resourceRequirements']}
        self.assertIn('ACTIVE_SELECTION', roles)
        ops = {item['op'] for item in wuwei['irreversibleEffects']}
        self.assertEqual(ops, {'DISCARD', 'DAMAGE'})

    def test_zhouyu_fenli_declares_mark_cost(self):
        skills = {skill['name']: skill for skill in self.catalog.skills('极/智/极周瑜')}
        fenli = skills['焚离']
        self.assertTrue(any(cost.get('op') == 'ADD_MARK'
                            and cost.get('mark') == '谋略值'
                            and cost.get('value') == -2 for cost in fenli['costs']))
        self.assertEqual(fenli['usageLimits'][0]['scope'], 'PHASE')

    def test_branch_choice_costs_are_not_collapsed(self):
        skills = {skill['name']: skill for skill in self.catalog.skills('极/智/极王异')}
        zuoqing = skills['佐卿']
        choose_costs = [cost for cost in zuoqing['costs'] if cost.get('op') == 'CHOOSE']
        self.assertTrue(choose_costs)
        self.assertEqual(set(choose_costs[0]['cases']), {'LOSE_HP', 'DISCARD_EQUIPMENT'})
        irreversible = {item['op'] for item in zuoqing['irreversibleEffects']}
        self.assertEqual(irreversible, {'SUBSCRIBE', 'DRAW', 'FIND_GAIN'})
        categories = {item['category'] for item in zuoqing['irreversibleEffects']}
        self.assertEqual(categories, {'TEMPORAL', 'RESOURCE', 'CARD'})

    def test_runtime_only_skill_reports_missing_fields(self):
        character = self.catalog.for_character('标/主/刘备')
        self.assertEqual(character['irSources'], ['RUNTIME_EXECUTABLE_IR'])
        skills = self.catalog.skills('标/主/刘备')
        self.assertTrue(skills)
        for skill in skills:
            self.assertIn('irreversibleEffects', skill['missingFields'])
            self.assertEqual(skill['irreversibleEffects'], [])
            self.assertTrue(skill['branches'])
            self.assertTrue(all(branch['irSource'] == 'RUNTIME_EXECUTABLE_IR'
                                for branch in skill['branches']))

    def test_catalog_is_deterministic_and_serializable(self):
        first = self.catalog.to_dict()
        second = load_skill_catalog(MODEL_ROOT).to_dict()
        self.assertEqual(first['schemaVersion'], SCHEMA_VERSION)
        self.assertEqual(first['fingerprint'], second['fingerprint'])
        self.assertEqual(json.dumps(first, sort_keys=True, ensure_ascii=False),
                         json.dumps(second, sort_keys=True, ensure_ascii=False))

    def test_strict_mode_raises_on_unknown_effect_op(self):
        import 决策引擎.v2.skills.skill_ir_adapter as module
        original = module._NON_MUTATING_EFFECT_OPS
        module._NON_MUTATING_EFFECT_OPS = frozenset()
        try:
            with self.assertRaises(EngineError) as ctx:
                load_skill_catalog(MODEL_ROOT, strict_effects=True)
            self.assertEqual(ctx.exception.code, 'INTERNAL_ERROR')
            self.assertIn('ops', ctx.exception.details)
        finally:
            module._NON_MUTATING_EFFECT_OPS = original


if __name__ == '__main__':
    unittest.main()
