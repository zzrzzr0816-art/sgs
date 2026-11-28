import json
import unittest
from copy import deepcopy
from pathlib import Path
from 决策引擎.strategy_handbook import load_handbook,strategy_hints
from 决策引擎.draft_policy import DraftPolicy
from 决策引擎.rules import RuleLibrary
ROOT=Path(__file__).resolve().parents[1]

class HandbookTests(unittest.TestCase):
    def test_all_catalog_versions_match_without_conflicts(self):
        h=load_handbook();manifest=json.loads((ROOT/'文档资料/general-catalog.json').read_text(encoding='utf-8'))
        self.assertEqual(set(h['entries']),{e['general_id'] for e in manifest['entries']})
        self.assertEqual(h['issues'],[])
        for row in manifest['entries']:
            entry=json.loads((ROOT/row['file']).read_text(encoding='utf-8'))
            self.assertIsNotNone(strategy_hints(entry))
    def test_changed_source_rejects_stale_advice(self):
        entry=json.loads((ROOT/'武将统计/limited.谋刘赪.json').read_text(encoding='utf-8'))
        changed=deepcopy(entry);changed['source']['sha256']='changed'
        self.assertIsNone(strategy_hints(changed))
        self.assertIsNone(strategy_hints({'general_id':'unknown','source':{'sha256':'x'}}))
    def test_draft_exposes_hints_without_enabling_unimplemented_skills(self):
        draft=DraftPolicy(None,RuleLibrary(ROOT/'武将统计'))
        row=draft.entry('myth.张角')
        self.assertFalse(row['execution_supported'])
        self.assertEqual({t['tag'] for t in row['strategy_hints']['tags']},{'判定','改判'})
        self.assertEqual(row['strategy_hints']['evidence_status'],'user_supplied_strategy_inference')

if __name__=='__main__':unittest.main()
