import unittest

from decision_engine.local_lineup import analyze_lineup
from world_model.rule_capabilities import RuleCapabilities


class LocalLineupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.capabilities = RuleCapabilities()

    def test_draft_resource_channels_and_counterplay_are_conditional(self):
        assignments = {'P1': '标/主/刘备', 'P4': '标/主/孙权', 'P2': '标/主/曹操'}
        result = analyze_lineup(self.capabilities, assignments, {'P1': 0, 'P4': 0, 'P2': 1})
        channels = result['conditional_resource_channels']
        self.assertTrue(channels)
        self.assertTrue(all(c['source_actor'] == 'P1' and c['recipient_actor'] == 'P4' for c in channels))
        self.assertTrue(all(c['mandatory'] is False and c['gift_command'] is False for c in channels))
        self.assertTrue(all(c['net_team_card_gain'] is None for c in channels))
        self.assertTrue(result['counterplay_branches'])
        self.assertTrue(all(c['status'] == 'UNKNOWN_COUNTERPLAY' and not c['response_branches_pruned']
                            for c in result['counterplay_branches']))
        self.assertIsNone(result['selected_assignment'])
        self.assertEqual(result['strategy_payoff_evaluation'], 'NOT_IMPLEMENTED')
        self.assertEqual(result['model_api_calls'], 0)

    def test_partial_draft_unknown_and_explicit_teams(self):
        result = analyze_lineup(self.capabilities, {'P1': '标/主/孙权'}, {'P1': 'teamA'})
        self.assertIn('UNREVEALED_PICKS', result['unknown'])
        self.assertEqual(result['counterplay_branches'], [])
        with self.assertRaises(ValueError):
            analyze_lineup(self.capabilities, {'P1': '标/主/孙权'}, {})
