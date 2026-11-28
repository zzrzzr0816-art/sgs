import hashlib
import json
import unittest
from pathlib import Path
from decision_engine.rules import RuleLibrary
from scripts.import_generals import parse_file

ROOT = Path(__file__).resolve().parents[1]

class CatalogTests(unittest.TestCase):
    def test_every_source_has_exact_entry(self):
        library = RuleLibrary(ROOT/'generals')
        sources = sorted((ROOT/'武将文本').rglob('*.txt'))
        self.assertEqual(len(library.entries), len(sources))
        for path in sources:
            entry = parse_file(path)
            loaded = library.get_general(entry['general_id'], product_id=entry['product_id'],
                ruleset_version=entry['ruleset_version'], mode_id=entry['mode_id'], skill_revision=entry['skill_revision'])
            self.assertEqual(loaded, entry)
            self.assertEqual(loaded['source']['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertEqual(loaded['source']['raw_text'], path.read_bytes().decode('utf-8-sig'))
    def test_inner_card_brackets_are_not_skill_headers(self):
        entry = parse_file(ROOT/'武将文本/标/虎/关羽.txt')
        self.assertEqual([s['display_name'] for s in entry['skills']], ['武圣','青龙'])
        self.assertIn('【青龙偃月刀】', entry['skills'][1]['rule_text'])
    def test_unique_skill_ids_and_pending_status(self):
        entries = RuleLibrary(ROOT/'generals').entries.values()
        ids = [s['skill_id'] for e in entries for s in e['skills']]
        self.assertEqual(len(ids),sum(len(parse_file(p)['skills']) for p in (ROOT/'武将文本').rglob('*.txt')))
        self.assertEqual(len(set(ids)),len(ids))
        for e in entries:
            self.assertEqual(e['verification_status'],'pending')
            self.assertIsNone(e['max_hp'])
            for s in e['skills']:
                self.assertEqual(s['execution_status'],'not_implemented')
                self.assertTrue(s['interpretation_draft']['requires_manual_review'])
    def test_wrong_revision_never_falls_back(self):
        library = RuleLibrary(ROOT/'generals')
        self.assertIsNone(library.get_general('standard.cao_cao',product_id='wechat_miniprogram_target',
            ruleset_version='user_text_20261005',mode_id='2v2',skill_revision='other'))
    def test_variants_have_distinct_ids(self):
        paths=[ROOT/'武将文本/标/主/孙权.txt',ROOT/'武将文本/极/权/极孙权.txt',ROOT/'武将文本/志/立/志孙权.txt']
        entries=[parse_file(p) for p in paths]
        self.assertEqual([e['general_id'] for e in entries],['standard.sun_quan','ji.孙权','zhi.孙权'])
        self.assertEqual(len({s['skill_id'] for e in entries for s in e['skills']}),sum(len(e['skills']) for e in entries))
    def test_truncated_text_and_mechanism_notes_are_preserved(self):
        from unittest.mock import patch
        original='志曹操\n\n【贰材】 若你已失去所有游戏开始时或上\n【济时】 弃一张牌视为桃。\n（注：贰材正文截断。）\n'
        with patch.object(Path,'read_bytes',return_value=original.encode('utf-8')):
            e=parse_file(ROOT/'武将文本/志/悖/志曹操.txt')
        self.assertTrue(any('截断' in s for s in e['source_issues']))
        self.assertIn('若你已失去所有游戏开始时或上',e['skills'][0]['rule_text'])
        self.assertNotIn('（注：',e['skills'][-1]['rule_text'])
        self.assertIn('（注：',e['source']['raw_text'])
        self.assertTrue(all(s['execution_status']=='not_implemented' for s in e['skills']))
    def test_loading_catalog_does_not_enable_unknown_skills(self):
        self.assertTrue(RuleLibrary(ROOT/'generals').blockers({'P1':{'alive':True,'general_id':'standard.zhang_fei'}}))
    def test_manifest_matches_files(self):
        manifest=json.loads((ROOT/'docs/general-catalog.json').read_text(encoding='utf-8'))
        sources=list((ROOT/'武将文本').rglob('*.txt'))
        self.assertEqual(manifest['general_count'],len(sources))
        self.assertEqual(manifest['skill_count'],sum(len(parse_file(p)['skills']) for p in sources))
        for e in manifest['entries']:
            self.assertTrue((ROOT/e['file']).exists())
            self.assertEqual(e['source_sha256'],hashlib.sha256((ROOT/e['source']).read_bytes()).hexdigest())

if __name__=='__main__':
    unittest.main()
