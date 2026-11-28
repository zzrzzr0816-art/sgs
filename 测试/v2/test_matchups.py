"""W20 Matchup 评估框架的单元测试（评估规模参数已缩小）。"""
import math
import unittest

from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.verification.matchups import (
    MATCHUPS,
    TEAM_A_SEATS,
    evaluate,
    holm_bonferroni,
    mcnemar_exact,
    paired_bootstrap,
    percentile,
    play_evaluation_game,
    required_sample_size,
    wilson_interval,
)
from 决策引擎.v2.verification.roster import coverage_config

SEED = 20261101
MAX_STEPS = 16


class StatisticsTest(unittest.TestCase):
    def test_wilson_interval_bounds(self):
        interval = wilson_interval(50, 100)
        self.assertAlmostEqual(interval['low'], 0.404, places=3)
        self.assertAlmostEqual(interval['high'], 0.596, places=3)
        self.assertTrue(interval['available'])
        empty = wilson_interval(0, 0)
        self.assertFalse(empty['available'])
        self.assertEqual((empty['low'], empty['high']), (0.0, 1.0))
        extremes = wilson_interval(10, 10)
        self.assertAlmostEqual(extremes['high'], 1.0, places=9)
        self.assertAlmostEqual(extremes['low'], 0.722, places=3)

    def test_mcnemar_exact_matches_binomial(self):
        result = mcnemar_exact(1, 9)
        expected = 2 * (math.comb(10, 0) + math.comb(10, 1)) / 2 ** 10
        self.assertAlmostEqual(result['pValue'], expected, places=9)
        self.assertEqual(result['discordant'], 10)
        self.assertEqual(mcnemar_exact(0, 0)['pValue'], 1.0)

    def test_holm_bonferroni_is_monotone(self):
        adjusted = holm_bonferroni([0.01, 0.04, 0.03])
        self.assertAlmostEqual(adjusted[0], 0.03)
        self.assertAlmostEqual(adjusted[1], 0.06)
        self.assertAlmostEqual(adjusted[2], 0.06)

    def test_percentile_uses_nearest_rank(self):
        values = [float(index) for index in range(1, 101)]
        self.assertEqual(percentile(values, 0.50), 50.0)
        self.assertEqual(percentile(values, 0.99), 99.0)
        self.assertEqual(percentile(values, 1.0), 100.0)
        self.assertEqual(percentile([], 0.95), 0.0)

    def test_required_sample_size(self):
        plan = required_sample_size(0.5, delta=0.10)
        self.assertEqual(plan['perGroup'], 393)
        self.assertEqual(required_sample_size(0.5, delta=0.05)['perGroup'], 1570)

    def test_paired_bootstrap_is_deterministic(self):
        blocks = [[1, 1], [0, 1], [1, 0], [1, 1]]
        first = paired_bootstrap(blocks, rounds=200, seed=7)
        second = paired_bootstrap(blocks, rounds=200, seed=7)
        self.assertEqual(first, second)
        self.assertLessEqual(first['low'], first['high'])
        self.assertEqual(paired_bootstrap([], rounds=10)['low'], 0.0)


class EvaluationHarnessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = evaluate(config=coverage_config(),
                              matchups=MATCHUPS[:1], seeds=(SEED,),
                              max_steps=MAX_STEPS, workers=1,
                              ablations={'NO_TACTICAL': {'tactical': {'maxStates': 1,
                                                                      'maxMs': 1}}},
                              ablation_seeds=(SEED,))

    def test_report_structure(self):
        report = self.report
        self.assertEqual(report['schemaVersion'], 'sgs-v2-matchup/1.0')
        self.assertEqual(len(report['configHash']), 64)
        self.assertEqual(report['seeds'], [SEED])
        self.assertEqual(len(report['matchups']), 1)
        matchup = report['matchups'][0]
        self.assertEqual(matchup['id'], 'M01')
        self.assertEqual(set(matchup['bySeat']), {'P1P4', 'P2P3'})
        self.assertIn('pValue', matchup['mcnemar'])
        self.assertIn('holmAdjustedP', matchup['mcnemar'])
        self.assertEqual(set(report['groups']), {'bySeries', 'bySeat',
                                                 'byOpponentStrength'})
        self.assertEqual(set(report['latency']),
                         {'samples', 'p50Ms', 'p95Ms', 'p99Ms'})
        self.assertLessEqual(report['latency']['p50Ms'],
                             report['latency']['p99Ms'])

    def test_games_are_legal_and_mirrored(self):
        games = self.report['games']
        self.assertEqual(len(games), 2)
        self.assertEqual({tuple(sorted(game['v2Seats'])) for game in games},
                         {tuple(sorted(TEAM_A_SEATS)), ('P2', 'P3')})
        for game in games:
            self.assertEqual(game['illegalActions'], 0)
            self.assertEqual(game['errors'], [])
            self.assertEqual(game['ruleErrors'], 0)
        self.assertEqual(self.report['overall']['unfinished'], 2)
        self.assertIsNone(self.report['overall']['rate'])

    def test_ablation_reports_delta(self):
        ablation = self.report['ablation']
        self.assertEqual(set(ablation), {'NO_TACTICAL', 'FULL'})
        self.assertIn('deltaVsFull', ablation['NO_TACTICAL'])
        self.assertIn('latency', ablation['NO_TACTICAL'])

    def test_play_game_is_reproducible(self):
        config = coverage_config()
        lineup = ['极/武/极关羽', '标/主/曹操', '标/虎/张飞', '极/智/极诸葛亮']
        first = play_evaluation_game(SimulatorAdapter(), config, lineup,
                                     TEAM_A_SEATS, SEED, max_steps=10)
        second = play_evaluation_game(SimulatorAdapter(), config, lineup,
                                      TEAM_A_SEATS, SEED, max_steps=10)
        for key in ('steps', 'v2Decisions', 'winnerTeam', 'v2Win',
                    'illegalActions', 'ruleErrors'):
            self.assertEqual(first[key], second[key], msg=key)


if __name__ == '__main__':
    unittest.main()
