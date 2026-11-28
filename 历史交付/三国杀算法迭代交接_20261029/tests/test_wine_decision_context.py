import unittest
from scripts.benchmark_world_models import base,give,hp,pick
from decision_engine.aggressive_resource_search import AggressiveResourceSearch
from decision_engine.fast_focus_search import FastFocusSearch


class WineDecisionContextTests(unittest.TestCase):
    def test_wounded_active_wine_has_no_recovery_estimate_or_effect(self):
        w=base();wine=give(w,'酒');hp(w,'P1',2)
        action=pick(w,'P1','USE_CARD',uid=wine,targets=['P1'])
        for algo in (AggressiveResourceSearch(),FastFocusSearch()):
            self.assertEqual(algo.hint(w,action,0),-1)
        w.step(action)
        self.assertEqual(w.players['P1'].hp,2)
        self.assertEqual(w.players['P1'].wine_bonus,1)

    def test_active_wine_hint_does_not_increase_when_wounded(self):
        w=base();wine=give(w,'酒');give(w,'杀')
        action=pick(w,'P1','USE_CARD',uid=wine,targets=['P1'])
        algo=FastFocusSearch();healthy=algo.hint(w,action,0)
        self.assertEqual(healthy,-1)
        hp(w,'P1',2)
        self.assertEqual(algo.hint(w,action,0),healthy)

    def test_drinking_with_slash_has_only_card_cost_until_damage(self):
        w=base();wine=give(w,'酒');give(w,'杀')
        algo=AggressiveResourceSearch();before=algo.value(w,0)
        w.step(pick(w,'P1','USE_CARD',uid=wine,targets=['P1']))
        self.assertLess(algo.value(w,0),before)
        self.assertEqual(w.players['P1'].wine_bonus,1)

    def test_dying_wine_recovers_without_attack_bonus_estimate_or_effect(self):
        w=base();wine=give(w,'酒');give(w,'杀')
        w.command('lose_hp',target='P1',amount=4)
        action=pick(w,'P1','RESCUE',uid=wine,target='P1')
        self.assertEqual(FastFocusSearch().hint(w,action,0),1)
        w.step(action)
        self.assertEqual(w.players['P1'].hp,1)
        self.assertEqual(w.players['P1'].wine_bonus,0)

    def test_wounded_actor_without_slash_does_not_choose_wine(self):
        w=base();give(w,'酒');hp(w,'P1',2)
        action,_=FastFocusSearch().choose(w,'P1')
        self.assertEqual(action['type'],'END_PLAY_PHASE')

if __name__=='__main__':unittest.main()
