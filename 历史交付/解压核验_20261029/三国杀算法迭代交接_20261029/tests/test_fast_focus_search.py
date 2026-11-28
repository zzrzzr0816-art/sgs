import unittest
from unittest.mock import patch
from scripts.benchmark_world_models import base,give,hp
from decision_engine.fast_focus_search import FastFocusSearch


class FastFocusTests(unittest.TestCase):
    def test_low_hp_outside_attack_range_is_not_targeted(self):
        w=base();give(w,'杀');hp(w,'P3',1)
        a,_=FastFocusSearch().choose(w,'P1')
        self.assertEqual(a['parameters'].get('targets'),['P2'])

    def test_attack_low_hp_enemy_and_preserve_world(self):
        w=base();give(w,'杀');w.command('equip',player='P1',uid=give(w,'青龙偃月刀'));hp(w,'P2',4);hp(w,'P3',2)
        before=w.digest()
        a,r=FastFocusSearch(decision_ms=5000).choose(w,'P1')
        self.assertEqual(a['parameters']['targets'],['P3'])
        self.assertIn(a,w.legal_actions('P1'));self.assertEqual(w.digest(),before)
        self.assertLessEqual(r['evaluated_candidates'],6)

    def test_expired_budget_uses_legal_public_fallback(self):
        w=base();give(w,'杀');w.command('equip',player='P1',uid=give(w,'青龙偃月刀'));hp(w,'P2',4);hp(w,'P3',1)
        algo=FastFocusSearch()
        with patch.object(algo,'check_deadline',side_effect=TimeoutError('decision_search_budget')):
            a,r=algo.choose(w,'P1')
        self.assertEqual(a['parameters']['targets'],['P3'])
        self.assertTrue(r['time_limit_reached']);self.assertEqual(r['decision_method'],'PUBLIC_HEURISTIC_FALLBACK')
        self.assertEqual(r['evaluated_candidates'],0);self.assertIsNone(r['selected_score'])

    def test_focus_does_not_reward_attacking_ally(self):
        w=base();give(w,'杀');hp(w,'P4',1);hp(w,'P2',2)
        algo=FastFocusSearch();actions=w.legal_actions('P1')
        attack=next(a for a in actions if a['parameters'].get('targets')==['P4'])
        self.assertEqual(algo.focus(w,attack,0),0)
        a,_=algo.choose(w,'P1');self.assertNotEqual(a['parameters'].get('targets'),['P4'])

    def test_no_attack_material_does_not_drink_wine_for_focus(self):
        w=base();give(w,'酒')
        a,_=FastFocusSearch().choose(w,'P1')
        self.assertEqual(a['type'],'END_PLAY_PHASE')

if __name__=='__main__':unittest.main()
