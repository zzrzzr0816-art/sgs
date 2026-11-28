import unittest
from world_model import GameWorld
from scripts.benchmark_world_models import base,give,clear,pick,hp,settle
from decision_engine.transfer_plans import active_transfer_options,need_value,structural_gain
from decision_engine.fast_focus_search import FastFocusSearch


class RecipientPlanTests(unittest.TestCase):
    def test_crossbow_is_conditional_bundle_for_red_conversion(self):
        w=GameWorld(['标/主/刘备','标/猛/黄盖','标/猛/黄盖','标/虎/关羽'])
        w.command('start_match');w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY');clear(w)
        bow=give(w,'诸葛连弩',suit='club');a=give(w,'桃',suit='heart');b=give(w,'闪',suit='heart')
        self.assertEqual(need_value(w,'P4',bow),0)
        self.assertEqual(need_value(w,'P4',bow,[a,b]),1)
        plans=next(iter(active_transfer_options(w,'P1').values()))
        self.assertTrue(any(p['target']=='P4' and set(p['cards'])=={bow,a,b} for p in plans))

    def test_batch_slashes_for_teammate_and_preserve_reserve_option(self):
        w=base(liu=True);a=give(w,'杀');b=give(w,'火杀');d=give(w,'闪');n=give(w,'无懈可击')
        plans=next(iter(active_transfer_options(w,'P1').values()))
        self.assertTrue(any(p['target']=='P4' and set(p['cards'])=={a,b} for p in plans))
        self.assertTrue(all(d not in p['cards'] and n not in p['cards'] for p in plans))
        actions=FastFocusSearch().root_actions(w,'P1')
        full=w.legal_actions('P1')
        self.assertTrue(all(a in full for a in actions))
        self.assertLess(len(actions),len(full))

    def test_zhenji_needs_black_material_including_wine_not_red_wine(self):
        w=GameWorld(['标/主/刘备','标/猛/黄盖','标/猛/黄盖','标/华/甄姬'])
        w.command('start_match');w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY');clear(w)
        black=give(w,'酒',suit='club');red=give(w,'酒',suit='diamond')
        self.assertEqual(need_value(w,'P4',black),1)
        self.assertEqual(need_value(w,'P4',red),0)
        plans=next(iter(active_transfer_options(w,'P1').values()))
        self.assertTrue(any(p['target']=='P4' and p['cards']==[black] for p in plans))

    def test_declared_empty_hand_protection_can_be_broken_by_transfer(self):
        w=base(liu=True);give(w,'杀');gift=give(w,'酒')
        data=next(d for (owner,_),d in w.standard_runtime.installed.items() if owner=='P2')
        data['program']['queries']=[{'property':'prohibited_names','value':['杀','决斗'],
            'when':{'op':'EQ','args':[{'op':'HAND_COUNT','args':[{'ref':'owner'}]},0]}}]
        self.assertFalse(w.target_allowed('P1','P2',w.cards_in('P1','手牌')[0]))
        before=w.digest()
        self.assertGreater(structural_gain(w,'P1','P2',[gift]),0)
        self.assertEqual(w.digest(),before)
        options=next(iter(active_transfer_options(w,'P1').values()))
        self.assertTrue(any(p['target']=='P2' and p['cards']==[gift] for p in options))
        w.command('move_cards',uids=[gift],zone='HAND',owner='P2',actor='P1')
        self.assertTrue(w.target_allowed('P1','P2',w.cards_in('P1','手牌')[0]))

    def test_overflow_wine_without_legal_slash_is_not_a_discard_escape(self):
        w=base(liu=True);wine=give(w,'酒');give(w,'闪');give(w,'闪');hp(w,'P1',1)
        a,_=FastFocusSearch().choose(w,'P1')
        self.assertNotEqual(a['parameters'].get('uid'),wine)

    def test_fast_wine_slash_can_still_be_chosen_for_actual_elimination(self):
        w=base();wine=give(w,'酒');give(w,'杀');hp(w,'P2',2)
        a,_=FastFocusSearch(decision_ms=5000,max_nodes=120).choose(w,'P1')
        self.assertEqual(a['parameters'].get('uid'),wine)

if __name__=='__main__':unittest.main()
