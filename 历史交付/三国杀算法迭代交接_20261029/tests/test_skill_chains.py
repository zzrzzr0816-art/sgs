import unittest

from decision_engine.skill_chains import SkillChainCache
from world_model.rule_capabilities import RuleCapabilities


class SkillChainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.capabilities = RuleCapabilities()

    def test_whole_installed_ir_timing_branches_lifecycle_retained(self):
        caps = self.capabilities
        rows = caps.query()
        result = SkillChainCache().build(caps, {r['template_id'] for r in rows})
        self.assertEqual(len(result['chains']), len(rows))
        expected = {r['skill_id']: r for r in rows}
        for chain in result['chains']:
            with self.subTest(skill=chain['skill_id']):
                row = expected[chain['skill_id']]
                self.assertEqual(chain['capability'], row)
                self.assertEqual(chain['material_conditions'], row['card_needs']['requirements'])
                self.assertFalse(chain['executable_script'])
                self.assertEqual(chain['opponent_information']['status'], 'UNKNOWN')
        self.assertIsNone(result['window_first_seen_monotonic_ns'])

    def test_not_installed_templates_have_no_execution_chains(self):
        tid = next(r['template_id'] for r in self.capabilities.query(executable_only=False)
                   if not r['executable'])
        result = SkillChainCache().build(self.capabilities, [tid])
        self.assertEqual(result['chains'], [])
        self.assertEqual(result['unsupported_templates'], [tid])

    def test_cached_results_detached_and_versioned(self):
        cache = SkillChainCache()
        tid = self.capabilities.query()[0]['template_id']
        a = cache.build(self.capabilities, [tid])
        original = a['chains'][0]['capability']['skill_ir'].copy()
        a['chains'][0]['capability']['skill_ir'].clear()
        b = cache.build(self.capabilities, [tid])
        self.assertEqual(b['chains'][0]['capability']['skill_ir'], original)
        class Revised:
            ruleset_version = 'different'
            query = self.capabilities.query
        self.assertEqual(cache.build(Revised(), [tid])['ruleset_version'], 'different')
        self.assertEqual(cache.build(self.capabilities, [tid], planner_version='p2')['planner_version'], 'p2')

    def test_conditional_equipment_does_not_become_mandatory(self):
        rows = self.capabilities.query()
        result = SkillChainCache().build(self.capabilities, [r['template_id'] for r in rows])
        equipment = [n for c in result['chains'] for n in c['material_conditions']
                     if n['role'] == 'EQUIPMENT_SYNERGY']
        self.assertTrue(equipment)
        self.assertTrue(all(n['mandatory'] is False and n['conditions'] for n in equipment))
