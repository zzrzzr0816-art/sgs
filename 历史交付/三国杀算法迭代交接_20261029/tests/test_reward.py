from copy import deepcopy
import unittest
from decision_engine.reward import public_snapshot,settled_reward,reward_contract
from decision_engine.match_demo import initial_state,run_match
from decision_engine.resolution import ResolutionSimulator

class RewardTests(unittest.TestCase):
    def start(self):return public_snapshot(ResolutionSimulator(initial_state(20261005)).state)
    def test_terminal_win_cannot_be_outweighed_by_cards(self):
        before=self.start();after=deepcopy(before)
        for p in ('P2','P3'):after[p]['alive']=False
        after['P1']['hand_count']=0
        won=settled_reward(before,after,['P1','P4'])
        gain=deepcopy(before);gain['P1']['hand_count']=10000
        drew=settled_reward(before,gain,['P1','P4'])
        self.assertEqual(won['terminal_reward'],1);self.assertEqual(drew['terminal_reward'],0)
        self.assertEqual(won['enemy_eliminated'],['P2','P3'])
    def test_own_team_loss_stays_loss_despite_enemy_elimination(self):
        before=self.start();after=deepcopy(before)
        for p in ('P1','P4','P2'):after[p]['alive']=False
        r=settled_reward(before,after,['P1','P4'])
        self.assertEqual(r['terminal_reward'],-1);self.assertEqual(r['enemy_eliminated'],['P2'])
    def test_dying_and_successful_rescue_not_elimination(self):
        before=self.start();after=deepcopy(before);after['P2']['hp']=0
        r=settled_reward(before,after,['P1','P4'])
        self.assertEqual(r['enemy_eliminated'],[]);self.assertEqual(r['outcome'],'ongoing')
        after['P2']['hp']=1
        self.assertEqual(settled_reward(before,after,['P1','P4'])['enemy_eliminated'],[])
    def test_gross_draw_and_net_gain_are_not_added(self):
        before=self.start();after=deepcopy(before)
        events=[{'timing_id':'cards_drawn','actor':'P1','card_uids':['a','b','c']}]
        r=settled_reward(before,after,['P1','P4'],events)
        self.assertEqual(r['events']['our_team']['gross_drawn'],3)
        self.assertEqual(r['net_public_resources']['our_team']['hand_delta'],0)
        self.assertEqual(r['terminal_reward'],0)
    def test_hp_loss_does_not_count_as_damage(self):
        before=self.start();after=deepcopy(before);after['P1']['hp']-=1;after['P1']['hand_count']+=2
        r=settled_reward(before,after,['P1','P4'],[{'timing_id':'hp_lost','target':'P1','amount':1}])
        self.assertEqual(r['events']['our_team']['damage_taken'],0)
        self.assertEqual(r['events']['our_team']['hp_lost'],1)
        self.assertEqual(r['net_public_resources']['our_team']['hand_delta'],2)
    def test_unknown_counts_are_not_treated_as_zero(self):
        before=self.start();before['P2']['hand_count']=None
        r=settled_reward(before,deepcopy(before),['P1','P4'])
        self.assertIsNone(r['net_public_resources']['enemy_team']['hand_delta'])
    def test_real_executor_terminal_rewards_opposite_teams(self):
        report,_=run_match()
        rewards={tuple(r['team']):r['result'] for r in report['team_rewards']}
        self.assertEqual(rewards[tuple(report['winning_team'])]['terminal_reward'],1)
        self.assertEqual(sorted(r['terminal_reward'] for r in rewards.values()),[-1,1])
    def test_contract_is_not_a_mutable_global_or_learning_claim(self):
        r=reward_contract();r['terminal_reward']['team_win']=100
        self.assertEqual(reward_contract()['terminal_reward']['team_win'],1)
        self.assertIn('尚未',reward_contract()['learning_status'])

if __name__=='__main__':unittest.main()
