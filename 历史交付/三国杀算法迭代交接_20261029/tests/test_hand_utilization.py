import unittest
from decision_engine.hand_utilization import hand_utilization_context
from decision_engine.model_policy import visible_information
from decision_engine.match_demo import initial_state
from decision_engine.decision_packet import compact_decision_packet

class HandUtilizationTests(unittest.TestCase):
    def view(self):return visible_information(initial_state(1),'P1')
    def test_full_health_recovery_does_not_score(self):
        v=self.view();v['visible_hands']['P1']=[{'uid':'t','name':'桃'}]
        a={'candidate_id':'A','type':'use_card','card_uid':'t','effective_card_name':'桃','targets':['P1']}
        r=hand_utilization_context(v,[a])['candidate_hand_accounts'][0]
        self.assertEqual(r['conditional_process_points'][0]['effective_recovery'],0)
        self.assertEqual(r['conditional_process_points'][0]['points'],-1)
    def test_recast_is_not_net_draw_profit(self):
        v=self.view();v['visible_hands']['P1']=[{'uid':'t','name':'铁索连环'},{'uid':'p','name':'桃'}]
        a={'candidate_id':'A','type':'recast_card','card_uid':'t','targets':[]}
        e=hand_utilization_context(v,[a]);r=e['candidate_hand_accounts'][0]
        self.assertEqual(r['conditional_process_points'][0]['net_card_points'],0)
        self.assertEqual(r['remaining_uses']['rescue_peaches'],1);self.assertIsNone(r['realized_utilization'])
        self.assertEqual(e['legal_cost_coverage'],.5)
        self.assertIn('hand_utilization_context',compact_decision_packet({'hand_utilization_context':e}))
    def test_display_card_is_not_a_cost(self):
        v=self.view();v['visible_hands']['P1']=[{'uid':'t','name':'桃'}]
        r=hand_utilization_context(v,[{'candidate_id':'A','type':'choose_cards','subcards':['t'],'targets':[]}])
        self.assertEqual(r['candidate_hand_accounts'][0]['known_hand_cost'],0)

    def test_grouping_preserves_every_candidate_and_does_not_mutate(self):
        from copy import deepcopy
        v=self.view();v['visible_hands']['P1']=[{'uid':'t','name':'铁索连环'}]
        choices=[{'candidate_id':cid,'type':'recast_card','card_uid':'t','targets':[]} for cid in ('A1','A2')]
        context=hand_utilization_context(v,choices);original=deepcopy(context)
        compact=compact_decision_packet({'hand_utilization_context':context})['hand_utilization_context']
        self.assertEqual(context,original)
        self.assertEqual(len(compact['candidate_account_groups']),1)
        self.assertEqual(compact['candidate_account_groups'][0]['candidate_ids'],['A1','A2'])
