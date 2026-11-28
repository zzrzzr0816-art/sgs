import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from 世界模型.core import UnsupportedRule
from 世界模型.rule_capabilities import RuleCapabilities, ROOT
from 世界模型.timing import EVENTS, WINDOWS, QUERIES, PHASES


class CapabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = RuleCapabilities()

    def test_inventory_separates_installed_and_supplemental(self):
        report = self.catalog.report()
        index = json.loads((ROOT / '武将建模/运行角色索引.json').read_text(encoding='utf8'))
        installed_skills = sum(len(json.loads((ROOT / '武将建模' / row['path']).read_text(encoding='utf8'))['skills'])
                               for row in index['characters'])
        counts = report['counts']
        self.assertEqual(counts['runtime_characters'], len(index['characters']))
        self.assertEqual(counts['runtime_skills'], installed_skills)
        self.assertEqual(counts['runtime_card_needs'], installed_skills)
        # The supplemental 极 layer is a separate archive and must never be
        # promoted into the runtime inventory by counting.
        self.assertEqual(counts['not_installed_characters'], 44)
        self.assertEqual(counts['not_installed_skills'], 98)
        self.assertEqual(len(self.catalog.query()), installed_skills)
        archive = [r for r in self.catalog.query(executable_only=False) if not r['executable']]
        self.assertEqual(len(archive), 98)
        self.assertTrue(all(r['execution_status'] == 'NOT_INSTALLED' for r in archive))
        self.assertTrue(all(r['missing_mechanisms'] for r in archive))
        self.assertFalse(self.catalog.query(template_id='限定/竹/司马师'))

    def test_query_requires_same_timing_entry_for_phase_constraint(self):
        rende = self.catalog.query(template_id='标/主/刘备')[0]
        self.assertEqual(len(rende['branches']), 3)
        self.assertEqual(len(self.catalog.query(skill_id=rende['skill_id'], timing_id='AFTER_CARD_MOVE')), 1)
        self.assertFalse(self.catalog.query(skill_id=rende['skill_id'], timing_id='AFTER_CARD_MOVE', phase='PLAY'))
        self.assertEqual(len(self.catalog.query(skill_id=rende['skill_id'], timing_id='PHASE_ACTIVE_WINDOW', phase='PLAY')), 1)
        # A phase filter also matches skills bound to that phase's start/end
        # event; anything else (a plain response window, a card-move trigger)
        # must not leak into a phase query.
        judge = self.catalog.query(phase='JUDGE')
        self.assertTrue(all(any(t.get('phase') == 'JUDGE'
                                or t['event'] in ('PHASE_START_JUDGE', 'PHASE_END_JUDGE')
                                for t in row['timing']) for row in judge))
        with self.assertRaises(ValueError):
            self.catalog.query(timing_id='PLAY')
        with self.assertRaises(ValueError):
            self.catalog.query(phase='UNKNOWN')

    def test_inventory_never_promotes_registered_word_to_execution(self):
        report = self.catalog.report()
        self.assertEqual({r['timing_id'] for r in report['timing_matrix']}, EVENTS | WINDOWS | QUERIES)
        self.assertEqual([r['phase'] for r in report['phase_matrix']], list(PHASES))
        for row in report['timing_matrix']:
            self.assertIsNone(row['execution_test']['passed'])
            for ref in row['emitter_code']:
                text = (ROOT / ref['file']).read_text(encoding='utf8').splitlines()[ref['line'] - 1]
                self.assertIn('_stage', text)
                self.assertIn(row['timing_id'], text)
        for skill in self.catalog.query():
            self.assertIsNone(skill['execution_test']['passed'])
            self.assertTrue(all(b['execution_test']['passed'] is None for b in skill['branches']))
            self.assertEqual(skill['runtime_evidence']['status'], 'HASH_AND_INSTALLATION_VERIFIED')

    def test_preserves_full_ir_branches_and_conditional_equipment(self):
        rows = self.catalog.query()
        for row in rows:
            for branch in row['branches']:
                current = row['skill_ir']
                for key in branch['ir_path']:
                    current = current[key]
                self.assertEqual(current, branch['bound_ir'])
            for requirement in row['card_needs']['requirements']:
                if requirement['role'] == 'EQUIPMENT_SYNERGY':
                    self.assertFalse(requirement['mandatory'])
        self.assertTrue(any(r['resolution_links'] for r in rows))
        rende = next(r for r in rows if r['name'] == '仁德')
        self.assertTrue(any(n.get('scope') == 'PHASE' and n.get('counter') == 'cards_given'
                            for n in rende['lifecycle']['explicit_usage']))

    def test_detached_json_and_stable_version(self):
        rows = self.catalog.query()
        rows[0]['skill_ir'].clear()
        rows[0]['card_needs'].clear()
        self.assertTrue(self.catalog.query()[0]['skill_ir'])
        report = self.catalog.report()
        json.dumps(report, ensure_ascii=False)
        report['skills'].clear()
        self.assertEqual(len(self.catalog.query()), len(self.catalog.query()))
        self.assertEqual(len(self.catalog.query()), len(rows))
        self.assertEqual(self.catalog.ruleset_version, RuleCapabilities().ruleset_version)

    def test_build_is_read_only_and_does_not_compile_all(self):
        with patch('世界模型.runtime_compiler.compile_all', side_effect=AssertionError('write compiler')):
            with patch.object(Path, 'write_text', side_effect=AssertionError('write')):
                RuleCapabilities()

    def test_hash_tamper_fails_closed_without_regeneration(self):
        root = ROOT / '武将建模'
        index = json.loads((root / '运行角色索引.json').read_text(encoding='utf8'))
        first = index['characters'][0]
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            (target / '运行角色索引.json').write_text(json.dumps({'characters': [first]}), encoding='utf8')
            runtime_path = target / first['path']
            runtime_path.parent.mkdir(parents=True)
            runtime = json.loads((root / first['path']).read_text(encoding='utf8'))
            runtime['base_state']['max_hp'] = 99
            runtime_path.write_text(json.dumps(runtime), encoding='utf8')
            with self.assertRaises(UnsupportedRule):
                RuleCapabilities(target)

    def test_junit_evidence_is_version_bound_and_scope_limited(self):
        # Synthetic JUnit tests attachment semantics only, not execution coverage.
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'synthetic.xml'
            path.write_text('''<testsuite>
              <testcase classname="tests.test_skill_phase_contracts.PhaseExecutionTests" name="test_all_standard_phase_events_execute_and_replay"/>
              <testcase classname="test_skill_phase_contracts.PhaseExecutionTests" name="test_expiry_at_phase_and_turn_boundaries_is_executed"><failure/></testcase>
              <testcase classname="test_skill_phase_contracts.PhaseExecutionTests" name="test_skipped_phase_does_not_emit_normal_start_or_end"><skipped/></testcase>
              <testcase classname="unmapped" name="unknown"/>
            </testsuite>''', encoding='utf8')
            with self.assertRaises(ValueError):
                self.catalog.report(junit_path=path, tested_ruleset_version='stale')
            report = self.catalog.report(junit_path=path, tested_ruleset_version=self.catalog.ruleset_version)
            self.assertEqual([e['passed'] for e in report['focused_execution_evidence']], [True, False, False])
            self.assertTrue(all(r['execution_test']['passed'] is None for r in report['skills']))
            node = next(r for r in report['timing_matrix'] if r['timing_id'] == 'PHASE_START_JUDGE')
            self.assertEqual(node['focused_test_evidence'][0]['scope'], 'SIX_PHASE_START_END_AND_REPLAY')
            self.assertTrue(node['focused_test_evidence'][0]['passed'])
            self.assertFalse(self.catalog.report()['focused_execution_evidence'])
