import copy
import unittest
from scripts.benchmark_world_models import base,give,hp,pick
from decision_engine.aggressive_resource_search import AggressiveResourceSearch
from decision_engine.simulation_copy import simulation_world,branch
from decision_engine.hand_belief import HandBelief

class AggressiveTests(unittest.TestCase):
    def test_retained_attack_is_not_rewarded_twice(self):
        w=base();algo=AggressiveResourceSearch();before=algo.components(w,0)
        give(w,'杀');after=algo.components(w,0)
        self.assertEqual(after['resources']-before['resources'],1)
        self.assertEqual(after['play_opportunity'],before['play_opportunity'])
        w.turn_state['skip_phases']=['PLAY'];w._last_phase=-1
        self.assertLess(algo.components(w,0)['play_opportunity'],after['play_opportunity'])

    def test_hidden_assignment_invariance_and_conservation(self):
        w=base();give(w,'闪','P2');give(w,'桃','P3')
        other=copy.deepcopy(w)
        a=('HAND','P2',None);b=('HAND','P3',None)
        other.zones[a],other.zones[b]=other.zones[b],other.zones[a]
        other.zones[('DRAW_PILE',None,None)].reverse()
        algo=AggressiveResourceSearch()
        left,_=algo.sample_worlds(w,'P1',2);right,_=algo.sample_worlds(other,'P1',2)
        for x,y in zip(left,right):
            self.assertEqual(x.zones,y.zones)
            cards=[u for zone in x.zones.values() for u in zone]
            self.assertEqual(len(cards),len(set(cards)))
            self.assertEqual(set(cards),set(w.cards))

    def test_fast_branch_preserves_original_and_matches_step(self):
        w=base();u=give(w,'桃');hp(w,'P1',3)
        action=pick(w,'P1','USE_CARD',uid=u,targets=['P1'])
        before=w.digest();expected=copy.deepcopy(w);expected.step(action)
        actual=branch(simulation_world(w),action)
        self.assertEqual(actual.digest(),expected.digest())
        self.assertEqual(before,w.digest())

    def test_enemy_elimination_and_terminal_priority(self):
        w=base();algo=AggressiveResourceSearch();before=algo.components(w,0)
        hp(w,'P2',0)
        after=algo.components(w,0)
        self.assertEqual(after['elimination']-before['elimination'],100)
        hp(w,'P3',0)
        self.assertEqual(algo.components(w,0)['terminal'],1000000)

    def test_choice_all_families_and_no_mutation(self):
        w=base();give(w,'杀');give(w,'酒');hp(w,'P2',2)
        algo=AggressiveResourceSearch(samples=1,max_nodes=12)
        before=w.digest();action,report=algo.choose(w,'P1')
        self.assertIn(action,w.legal_actions('P1'))
        self.assertEqual(report['family_count'],report['evaluated_families'])
        self.assertEqual(before,w.digest())
        self.assertEqual(report['extra_actions'],algo.extra_actions)

    def test_large_budget_defaults_and_validation(self):
        algo=AggressiveResourceSearch()
        self.assertEqual(algo.max_nodes,1024)
        self.assertEqual(algo.extra_actions,6)
        self.assertEqual(algo.max_depth,128)
        self.assertEqual(algo.max_resolution_actions,256)
        self.assertEqual(algo.settings()['representatives_per_family'],2)
        with self.assertRaises(ValueError):AggressiveResourceSearch(max_nodes=0)

    def test_wounding_does_not_create_recovery_output_bonus(self):
        w=base();give(w,'桃');algo=AggressiveResourceSearch()
        before=algo.potential(w,'P1');hp(w,'P1',3)
        self.assertEqual(algo.potential(w,'P1'),before)

    def test_enemy_hand_changes_are_team_resource_changes(self):
        w=base();algo=AggressiveResourceSearch();before=algo.components(w,0)['resources']
        uid=give(w,'杀','P2')
        self.assertEqual(algo.components(w,0)['resources']-before,-1)
        w.command('move_cards',uids=[uid],zone='HAND',owner='P1')
        self.assertEqual(algo.components(w,0)['resources']-before,1)
        # Enemy loses one and own side gains one: transfer itself is +2.

    def test_quiescent_cache_matches_disabled_search(self):
        w=base();give(w,'杀');give(w,'酒');hp(w,'P2',2)
        cached=AggressiveResourceSearch(samples=1,max_nodes=160,extra_actions=2)
        plain=AggressiveResourceSearch(samples=1,max_nodes=160,extra_actions=2);plain.use_transpositions=False
        a,ra=cached.choose(w,'P1');b,rb=plain.choose(w,'P1')
        self.assertEqual(a,b);self.assertEqual(ra['selected_score'],rb['selected_score'])
        self.assertEqual(ra['selected_sample_plans'][0]['score'],sum(ra['selected_sample_plans'][0]['final_components'].values()))

    def test_rule_copy_is_readonly_and_original_is_isolated(self):
        w=base();trial=simulation_world(w)
        key=next(iter(trial.standard_runtime.installed))
        with self.assertRaises(TypeError):trial.standard_runtime.installed[key]['program']['effects']=[]
        self.assertFalse(getattr(w,'_disposable_search_branch',False))

    def test_lazy_search_actions_equal_full_legal_beam(self):
        w=base();give(w,'杀');give(w,'酒');give(w,'闪');give(w,'诸葛连弩')
        algo=AggressiveResourceSearch()
        pid,selected=algo.available(w,0,4)
        self.assertEqual(pid,'P1')
        self.assertEqual(selected,algo.ordered(w,w.legal_actions('P1'),0,4))

    def test_lazy_conversion_checks_ineligible_materials(self):
        from world_model import GameWorld
        from scripts.benchmark_world_models import clear
        w=GameWorld(['标/虎/赵云','标/猛/黄盖','标/猛/黄盖','标/猛/黄盖'])
        w.command('start_match');w.command('start_turn',player='P1');w.command('start_phase',phase='PLAY');clear(w)
        give(w,'桃');give(w,'无懈可击');give(w,'闪')
        algo=AggressiveResourceSearch(samples=1,max_nodes=64)
        _,selected=algo.available(w,0,4)
        self.assertEqual(selected,algo.ordered(w,w.legal_actions('P1'),0,4))

    def test_pass_is_soft_and_new_draw_resets(self):
        obs={'players':{'P2':{'hand_count':1}},'public_history':[]}
        catalog={'a':{'name':'闪'},'b':{'name':'杀'}}
        prior=HandBelief(obs,catalog).report()['players']['P2']['physical_response_probability']['闪']
        obs['public_history']=[{'event_type':'CARD_RESPONSE','source':'P2','data':{'responded':False,'requested_response':'闪'}}]
        posterior=HandBelief(obs,catalog).report()['players']['P2']['physical_response_probability']['闪']
        self.assertGreater(posterior,0);self.assertLess(posterior,prior)
        obs['public_history'].append({'event_type':'CARD_MOVE','data':{'to':['HAND','P2',None]}})
        self.assertFalse(HandBelief(obs,catalog).soft_passes['P2'])

    def test_wine_then_slash_elimination(self):
        w=base();give(w,'杀');wine=give(w,'酒');hp(w,'P2',2)
        action,report=AggressiveResourceSearch(samples=2,max_nodes=80,representatives=2).choose(w,'P1')
        self.assertEqual(action['parameters'].get('uid'),wine)
        self.assertGreater(report['rankings'][0]['score'],100)

    def test_end_play_projects_discard(self):
        w=base();[give(w,'杀') for _ in range(5)]
        algo=AggressiveResourceSearch(samples=1,max_nodes=80)
        raw=algo.value(w,0)
        trial=algo.apply(w,pick(w,'P1','END_PLAY_PHASE'))
        settled=algo.search(trial,0,0)
        self.assertLess(settled,raw)

    def test_public_full_hand_reveal_and_visible_loss(self):
        obs={'players':{'P2':{'hand_count':2}},'public_history':[
            {'event_type':'CARD_REVEAL','source':'P1','data':{'hand_owner':'P2','cards':[{'uid':'a'},{'uid':'b'}]}}]}
        catalog={'a':{'name':'闪'},'b':{'name':'杀'},'c':{'name':'桃'}}
        belief=HandBelief(obs,catalog)
        self.assertEqual(belief.known_hands['P2'],{'a','b'})
        samples=belief.select(10)
        self.assertTrue(all(set(s['hands']['P2'])=={'a','b'} for s in samples))
        obs['players']['P2']['hand_count']=1
        obs['public_history'].append({'event_type':'CARD_MOVE','data':{'cards':[{'uid':'a'}],
            'from_counts':[{'zone':'HAND','owner':'P2','count':1}],'to':['DISCARD_PILE',None,None]}})
        self.assertEqual(HandBelief(obs,catalog).known_hands['P2'],{'b'})

    def test_fire_attack_revealed_card_becomes_known(self):
        from test_card_rules import world,card,passes
        w=world();fire=card(w,'火攻');shown=card(w,'闪','P2','diamond')
        use=w.command('use_card',player='P1',uid=fire,targets=['P2']);passes(w)
        w.command('choose_fire_attack',player='P2',use_id=use,uid=shown)
        obs=w.observe('P1')
        self.assertNotIn('hand',obs['players']['P2'])
        algo=AggressiveResourceSearch();samples,report=algo.sample_worlds(w,'P1',8)
        self.assertIn(shown,report['players']['P2']['known_hand_cards'])
        self.assertTrue(all(shown in s.cards_in('P2','手牌') for s in samples))

if __name__=='__main__':unittest.main()
