import unittest
from decision_engine.benchmark import run_benchmark
class BenchmarkTests(unittest.TestCase):
    def test_failures_and_fallbacks_are_not_llm_successes(self):
        class Policy:
            def choose(self,*args):return {'candidate_id':'B'},{'source':'deadline_fallback'}
        case={'case_id':'x','snapshot':{},'actor':'P1','legal_candidates':[{'candidate_id':'A'},{'candidate_id':'B'}],'recommended':['A'],'acceptable':['B'],'severe':[]}
        m=run_benchmark(case,Policy,2)['metrics']
        self.assertEqual(m['acceptable_rate'],0);self.assertEqual(m['failure_or_fallback_rate'],1)
    def test_overlapping_severe_labels_rejected(self):
        case={'case_id':'x','snapshot':{},'actor':'P1','legal_candidates':[{'candidate_id':'A'}],'recommended':['A'],'acceptable':[],'severe':['A']}
        with self.assertRaises(ValueError):run_benchmark(case,lambda:None)
