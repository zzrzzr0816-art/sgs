import unittest
from scripts.benchmark_world_models import base,give,hp,pick,settle
from decision_engine.aggressive_resource_search import AggressiveResourceSearch


class TeamNetResourceScoreTests(unittest.TestCase):
    def test_damage_is_two_per_hp_on_enemy_and_minus_two_on_ally(self):
        for target,expected in [('P2',2),('P4',-2)]:
            w=base();algo=AggressiveResourceSearch();before=algo.value(w,0)
            w.command('damage',source='P1',target=target,amount=1)
            self.assertEqual(algo.value(w,0)-before,expected)

    def test_ally_damage_then_three_cards_is_net_plus_one(self):
        w=base();algo=AggressiveResourceSearch();before=algo.value(w,0)
        w.command('damage',source='P1',target='P4',amount=1)
        for name in ['闪','桃','杀']:give(w,name,'P4')
        self.assertEqual(algo.value(w,0)-before,1)

    def test_enemy_card_gain_and_recovery_are_negative(self):
        w=base();algo=AggressiveResourceSearch();before=algo.value(w,0)
        give(w,'闪','P2');self.assertEqual(algo.value(w,0)-before,-1)
        hp(w,'P2',3);before=algo.value(w,0)
        w.command('recover',target='P2',source='P2',amount=1)
        self.assertEqual(algo.value(w,0)-before,-2)

    def test_wine_slash_actual_damage_is_double_without_extra_reward(self):
        for wine_used,expected in [(False,2),(True,4)]:
            w=base();algo=AggressiveResourceSearch();slash=give(w,'杀')
            if wine_used:
                wine=give(w,'酒');w.step(pick(w,'P1','USE_CARD',uid=wine,targets=['P1']))
            before=algo.value(w,0)
            w.step(pick(w,'P1','USE_CARD',uid=slash,targets=['P2']));settle(w)
            # Using the Slash costs one card; damage is the remaining change.
            self.assertEqual(algo.value(w,0)-before+1,expected)

if __name__=='__main__':unittest.main()
