import unittest
from copy import deepcopy
from pathlib import Path
from decision_engine.knowledge import KnowledgeLibrary
from decision_engine.model_policy import visible_information
from decision_engine.matchup import skill_dossiers
from decision_engine.rules import RuleLibrary
from decision_engine.lean_packet import lean_decision_packet
from scripts.test_ji_background_pilot import cases
from tests.test_boundary_resolution import fixture

ROOT=Path(__file__).resolve().parents[1]

class KnowledgeTests(unittest.TestCase):
    def setUp(self):self.knowledge=KnowledgeLibrary();self.library=RuleLibrary(ROOT/'generals')
    def context(self,state,actor,actions):
        v=visible_information(state,actor);return self.knowledge.context(v,actions,skill_dossiers(v,self.library))
    def test_only_present_role_correct_version_packs_and_no_private_data(self):
        case=cases()[1];k=self.context(case['snapshot'],'P1',case['legal_candidates'])
        self.assertEqual(len(k['SELF']),1);self.assertEqual(k['ALLY'],[]);self.assertEqual(k['ENEMY'],[])
        self.assertNotIn('attack',str(k));self.assertNotIn('draw0',str(k))
        flag=next(r for r in k['MISTAKES'] if r['pattern_id']=='FUTURE_REWARD_UNREACHABLE')
        self.assertEqual(flag['severity'],'CRITICAL');self.assertEqual(flag['candidate_ids'],['A001'])
        self.assertTrue(flag['current_facts']['discard_all_resources_if_activated'])
        self.assertNotIn('recommended_action',k)
    def test_role_comes_from_real_team_not_position_example(self):
        s=fixture();k=self.context(s,'P1',[])
        self.assertEqual(k['ALLY'][0]['player'],'P4')
        k=self.context(s,'P3',[]);jiao=next(r for r in k['ENEMY'] if r['player']=='P4')
        self.assertTrue(any('雷击' in t for t in jiao['knowledge']))
    def test_stale_source_and_revision_drop_pack(self):
        case=cases()[1];v=visible_information(case['snapshot'],'P1');d=skill_dossiers(v,self.library)
        next(x for x in d if x['player']=='P1')['source_sha256']='changed'
        k=self.knowledge.context(v,case['legal_candidates'],d);self.assertEqual(k['SELF'],[]);self.assertEqual(k['MISTAKES'],[])
        self.assertEqual(k['missing_packs'][0]['general_id'],'ji.张春华')
    def test_low_hp_does_not_make_all_skill_use_forbidden(self):
        case=cases()[0];k=self.context(case['snapshot'],'P1',case['legal_candidates'])
        self.assertEqual(k['MISTAKES'][0]['severity'],'CHECK')
        self.assertIn('警告不等于程序禁止',k['MISTAKES'][0]['uncertainty'])
    def test_lean_preserves_knowledge(self):
        k={'MISTAKES':[{'id':'example'}]};packet=lean_decision_packet({'decision_knowledge':k,'legal_candidates':[]})
        self.assertEqual(packet['decision_knowledge'],k)

if __name__=='__main__':unittest.main()
