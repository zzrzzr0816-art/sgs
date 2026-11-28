import unittest
from pathlib import Path
from decision_engine.draft_policy import DraftPolicy
from decision_engine.hand_combos import PROFILES, hand_combo_hints
from decision_engine.rules import RuleLibrary
from tests import test_mulligan

ROOT=Path(__file__).resolve().parents[1]

class HandComboTests(unittest.TestCase):
    def test_profiles_match_current_sources_without_enabling_execution(self):
        policy=DraftPolicy(None,RuleLibrary(ROOT/'generals'))
        for gid in PROFILES:
            entry=policy.entry(gid)
            self.assertIsNotNone(hand_combo_hints(entry))
            self.assertFalse(hand_combo_hints(entry)['execution_supported'])
            entry['source_sha256']='changed-version'
            self.assertIsNone(hand_combo_hints(entry))

    def test_refresh_packet_covers_public_enemies_without_exposing_their_cards(self):
        session=test_mulligan.MulliganTests().setup_session()
        for seat,gid in zip(('P1','P2','P3'),PROFILES):
            session.state['players'][seat]['general_id']=gid
        packet=session.packet('P1')
        self.assertEqual(set(packet['hand_combo_context']),{'P1','P2','P3'})
        self.assertEqual(set(packet['visible_hands']),{'P1','P4'})
        before=packet['hand_combo_context']
        session.state['hands']['P2'][0]['name']='enemy-secret'
        self.assertEqual(before,session.packet('P1')['hand_combo_context'])
        self.assertNotIn('enemy-secret',str(session.packet('P1')))
