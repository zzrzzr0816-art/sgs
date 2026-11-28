import unittest
from decision_engine.team_value import team_accounts
from decision_engine.model_policy import visible_information
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator

class TeamValueTests(unittest.TestCase):
    def view(self):
        sim=ResolutionSimulator(initial_state(20261005))
        return visible_information(sim.state,'P1')
    def test_public_totals_and_order_do_not_expose_enemy_cards(self):
        v=self.view();r=team_accounts(v,[])
        self.assertEqual(r['public_totals']['our_team']['hp'],8)
        self.assertEqual(r['public_totals']['our_team']['hand_cards'],9)
        self.assertEqual(r['next_normal_turn_order'],['P2','P3','P4','P1'])
        self.assertEqual(set(r['visible_teammate_hands']),{'P4'})
        self.assertNotIn('enemy_hands',r)
    def test_same_team_transfer_is_distinguished(self):
        v=self.view()
        actions=[{'candidate_id':p,'type':'use_card','actor':'P1','targets':[p],
                  'effective_card_name':'顺手牵羊'} for p in ('P2','P4')]
        rows=team_accounts(v,actions)['candidate_accounts']
        self.assertEqual(rows[0]['branches']['resolves']['target_team'],'enemy_team')
        self.assertEqual(rows[1]['branches']['resolves']['target_team'],'our_team')
        self.assertEqual(rows[1]['branches']['resolves']['source_hand_delta'],0)
    def test_missing_enemy_count_stays_unknown(self):
        v=self.view();v['players']['P2'].pop('hand_count')
        self.assertIsNone(team_accounts(v,[])['public_totals']['enemy_team']['hand_cards'])
    def test_draw_and_loss_are_separate_conditional_units(self):
        v=self.view();actions=[{'candidate_id':'K','type':'activate_skill','actor':'P1','targets':[],
                               'source_skill':'standard.huang_gai.skill_1'}]
        row=team_accounts(v,actions)['candidate_accounts'][0]
        self.assertEqual(row['branches']['survives'],{'our_team_hp_delta':-1,'our_team_hand_delta':2})
        self.assertIsInstance(row['branches']['dies'],str)
    def test_nullified_draw_does_not_count_as_gain(self):
        v=self.view();a={'candidate_id':'W','type':'use_card','actor':'P1','targets':['P1'],
                        'effective_card_name':'无中生有'}
        row=team_accounts(v,[a])['candidate_accounts'][0]
        self.assertEqual(row['branches']['resolves']['our_team_hand_delta'],1)
        self.assertEqual(row['branches']['nullified']['our_team_hand_delta'],-1)

if __name__=='__main__':unittest.main()
