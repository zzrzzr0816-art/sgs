import unittest
from pathlib import Path
from decision_engine.matchup import skill_dossiers,matchup_facts
from decision_engine.model_policy import visible_information
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator
from decision_engine.rules import RuleLibrary
from decision_engine.planning import validate_plan

class MatchupTests(unittest.TestCase):
    def setup_view(self):
        s=initial_state(20261005);s['players']['P1']['general_id']='standard.huang_zhong'
        s['hands']['P1']=[{'uid':'s','name':'杀'},{'uid':'d1','name':'闪'},{'uid':'d2','name':'闪'}]
        s['hands']['P2']=[{'uid':'hidden1','name':'闪'},{'uid':'hidden2','name':'桃'}]
        s['hands']['P3']=[{'uid':'x'+str(i),'name':'杀'} for i in range(3)]
        sim=ResolutionSimulator(s);v=visible_information(sim.state,'P1')
        ds=skill_dossiers(v,RuleLibrary(Path(__file__).resolve().parents[1]/'generals'))
        return sim,v,ds
    def test_all_sides_skills_included_without_hidden_hands(self):
        _,v,ds=self.setup_view()
        self.assertEqual({d['player'] for d in ds},{'P1','P2','P3','P4'})
        self.assertEqual(next(d for d in ds if d['player']=='P2')['skills'][0]['display_name'],'咆哮')
        self.assertNotIn('hidden1',str(ds)+str(v))
    def test_liegong_counts_after_cost_and_per_target(self):
        sim,v,ds=self.setup_view();facts=matchup_facts(v,sim.legal_actions('P1'),ds)
        checks={r['target']:r for r in facts['current_attack_checks']}
        self.assertEqual(checks['P2']['source_hand_count_after_cost'],2)
        self.assertTrue(checks['P2']['liegong_forbids_dodge'])
        self.assertFalse(checks['P3']['liegong_forbids_dodge'])
    def test_unimplemented_variant_keeps_mechanism_rules_without_enabling(self):
        _,v,_=self.setup_view();v['players']['P1']['general_id']='zhi.曹操'
        ds=skill_dossiers(v,RuleLibrary(Path(__file__).resolve().parents[1]/'generals'))
        d=next(d for d in ds if d['player']=='P1')
        self.assertFalse(d['execution_supported']);self.assertEqual(len(d['skills']),3)
        self.assertTrue(d['mechanism_notes'])
    def test_missing_player_and_wrong_skill_analysis_rejected(self):
        _,v,ds=self.setup_view()
        result={'routes':[{'first_candidate_id':p,'plan':'进攻','gain':'压血','risk':'响应','replan_when':'新牌'} for p in ('a','b')],
                'preferred_candidate_id':'a','matchup_analysis':[{'player':d['player'],'skill_ids':[s['skill_id'] for s in d['skills']],
                    'threat_or_synergy':'比较技能条件','response_plan':'响应后修订'} for d in ds]}
        validate_plan(result,['a','b'],ds)
        result['matchup_analysis'][0]['skill_ids']=['fictional']
        with self.assertRaises(ValueError):validate_plan(result,['a','b'],ds)
        result['matchup_analysis'].pop()
        with self.assertRaises(ValueError):validate_plan(result,['a','b'],ds)

if __name__=='__main__':unittest.main()
