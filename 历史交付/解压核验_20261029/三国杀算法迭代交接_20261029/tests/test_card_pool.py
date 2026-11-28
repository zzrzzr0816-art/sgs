import hashlib
import unittest
from copy import deepcopy
from pathlib import Path
from decision_engine.card_pool import CardPool
from scripts.import_card_pool import build_catalog

ROOT=Path(__file__).resolve().parents[1]

class CardPoolTests(unittest.TestCase):
    def setUp(self):
        self.pool=CardPool.load(ROOT/'cards/golden_2v2.json')
    def test_source_roundtrip(self):
        self.assertEqual(self.pool.catalog,build_catalog(ROOT/'三国杀2v2黄金牌库.xlsx'))
    def test_totals(self):
        self.assertEqual(len(self.pool.by_name),43)
        self.assertEqual(len(self.pool.matching_copies()),160)
        for suit in ('spade','heart','club','diamond'):
            self.assertEqual(len(self.pool.matching_copies(suit=suit)),40)
    def test_duplicate_ranks_preserved(self):
        self.assertEqual(len(self.pool.matching_copies('桃','heart',6)),2)
        self.assertEqual(len(self.pool.matching_copies('杀','club',8)),2)
        self.assertEqual(len(self.pool.matching_copies(suit='spade',rank=2)),4)
    def test_provisional_copy(self):
        pending=[c for c in self.pool.catalog['copies'] if c['verification_status']=='pending_screenshot']
        self.assertEqual(len(pending),1)
        self.assertEqual(pending[0]['source_token'],'♣8*')
    def test_corrected_fire_slash(self):
        self.assertEqual(len(self.pool.matching_copies('火杀')),5)
        d=self.pool.catalog['comparison_discrepancies']
        self.assertEqual(len(d),1)
        self.assertEqual(d[0]['comparison_quantity'],6)
    def test_rule_conflicts_preserved(self):
        self.assertTrue(self.pool.by_name['桃']['rule_conflicts'])
        self.assertTrue(self.pool.by_name['闪']['rule_conflicts'])
        self.assertTrue(self.pool.by_name['杀']['rule_conflicts'])
    def test_invalid_duplicate_copy_rejected(self):
        c=deepcopy(self.pool.catalog);c['copies'][1]['catalog_copy_id']=c['copies'][0]['catalog_copy_id']
        with self.assertRaises(ValueError):CardPool(c)
    def test_invalid_rank_rejected(self):
        c=deepcopy(self.pool.catalog);c['copies'][0]['printed_rank']=14
        with self.assertRaises(ValueError):CardPool(c)

if __name__=='__main__':unittest.main()
