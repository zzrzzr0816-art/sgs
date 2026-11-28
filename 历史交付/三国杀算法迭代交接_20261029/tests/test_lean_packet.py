import unittest
from decision_engine.lean_packet import lean_decision_packet,decode_candidate_table
class LeanPacketTests(unittest.TestCase):
    def test_candidate_table_lossless_missing_null_context_and_subcards(self):
        candidates=[{'candidate_id':'A1','type':'choose_cards','subcards':['c1','c2'],'context':{'x':1}}, {'candidate_id':'A2','type':'use_card','targets':None}]
        p={'visible_state':{},'skill_dossiers':[],'legal_candidates':candidates}
        self.assertEqual(decode_candidate_table(lean_decision_packet(p)['legal_candidate_table']),candidates)
    def test_skill_original_and_public_state_retained_without_mutation(self):
        from copy import deepcopy
        p={'visible_state':{'visible_hands':{'P1':[{'uid':'c','name':'桃'}]}},'skill_dossiers':[{'player':'P1','skills':[{'rule_text':'原文'}],'mechanism_notes':['note']}],'legal_candidates':[]}
        before=deepcopy(p);out=lean_decision_packet(p)
        self.assertEqual(out['visible_state'],p['visible_state']);self.assertEqual(out['skill_dossiers'][0]['skills'],p['skill_dossiers'][0]['skills']);self.assertEqual(p,before)
