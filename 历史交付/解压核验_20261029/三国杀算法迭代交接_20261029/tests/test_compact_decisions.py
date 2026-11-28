import unittest
from unittest.mock import patch
from decision_engine.model_policy import AIConfig
from decision_engine.decision_packet import compact_decision_packet

class CompactTests(unittest.TestCase):
    def test_environment_runtime_defaults(self):
        with patch.dict('os.environ',{'DEEPSEEK_API_KEY':'test','DEEPSEEK_BASE_URL':'https://api.deepseek.com/v1'},clear=True):
            config=AIConfig.from_env()
            self.assertTrue(config.realtime_actions)
            self.assertFalse(config.realtime_reasoning)
            self.assertTrue(config.compact_decisions)
            self.assertEqual(config.action_budget_seconds,7)

    def test_compaction_retains_full_skills_actions_and_response_facts(self):
        original={'rules':['duplicated'],'skill_dossiers':[{'skills':[{'rule_text':'full text'}],'strategy_hints':'large inference'}],
                  'legal_candidates':[{'candidate_id':'A001'}],'response_focus':{'fact':'show is not discard'},
                  'hand_combo_context':{'P1':'combo'}}
        packet=compact_decision_packet(original)
        self.assertEqual(packet['skill_dossiers'][0]['skills'],original['skill_dossiers'][0]['skills'])
        self.assertEqual(packet['legal_candidates'],original['legal_candidates'])
        self.assertEqual(packet['response_focus'],original['response_focus'])
        self.assertNotIn('rules',packet)
        self.assertIn('strategy_hints',original['skill_dossiers'][0])
