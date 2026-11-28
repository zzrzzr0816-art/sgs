import unittest
from scripts.benchmark_world_models import base,give,hp,pick
from decision_engine.trial_resource_search import TrialResourceSearch


class TrialResourceTests(unittest.TestCase):
    def test_one_hp_equals_two_cards(self):
        w=base();hp(w,'P1',3);uid=give(w,'桃')
        algo=TrialResourceSearch();before=algo.value(w,0)
        w.step(pick(w,'P1','USE_CARD',uid=uid,targets=['P1']))
        # Recover 1 HP (+2), spend 1 card (-1).
        self.assertEqual(algo.value(w,0)-before,1)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_hidden_hand_reassignment_and_draw_order_do_not_leak(self):
        w=base();give(w,'闪','P2');give(w,'桃','P3')
        import copy
        other=copy.deepcopy(w)
        keys=[('HAND','P2',None),('HAND','P3',None)]
        other.zones[keys[0]],other.zones[keys[1]]=other.zones[keys[1]],other.zones[keys[0]]
        other.zones[('DRAW_PILE',None,None)].reverse()
        algo=TrialResourceSearch()
        a=algo.sample(w,'P1',17);b=algo.sample(other,'P1',17)
        for key in keys+[('DRAW_PILE',None,None)]:self.assertEqual(a.zones[key],b.zones[key])


if __name__=='__main__':unittest.main()
