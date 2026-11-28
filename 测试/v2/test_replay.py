"""W18 日志与回放测试。

验收项（规范第十六部分、W18、第十九部分第 6 条）：

1. 逐条记录包含 DecisionTrace 规定字段；
2. 日志可写盘、可读回、summary 可统计；
3. 同一局面按日志重新执行，逐步核对 Observation/合法动作；
4. 相同种子重跑策略，决策记录（含 qValues）完全一致；
5. 篡改日志能被回放识别。
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.runtime.decision_engine import MinimalDecisionEngine
from 决策引擎.v2.runtime.decision_trace import TRACE_SCHEMA
from 决策引擎.v2.runtime.replay import (
    REPLAY_SCHEMA,
    compare_records,
    play_match,
    read_artifact,
    replay_match,
    replay_policy,
    write_artifact,
)
from 测试.v2.test_tactical import attack_world, position

LINEUP = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']
REQUIRED_FIELDS = (
    'decisionId', 'algorithmVersion', 'configHash', 'ruleVersion',
    'observationHash', 'randomSeed', 'candidateActions', 'actionValues',
    'selectedAction', 'searchIterations', 'searchDepth', 'elapsedMs',
    'fallbackUsed', 'fallbackReason',
)


def make_config(**sections):
    overrides = {
        'belief': {'particleCount': 2},
        'runtime': {'normalBudgetMs': 60000, 'complexBudgetMs': 120000},
        'search': {'iterationLimit': 2, 'maxDecisionDepth': 6,
                   'maxForcedTransitions': 32, 'rolloutHorizon': 8},
        'tactical': {'maxStates': 2048, 'maxMs': 2000},
        'htn': {'maxCandidates': 8, 'simulationMaxSteps': 40},
    }
    overrides.update(sections)
    return apply_overrides(default_config(), overrides)


class TraceRecordTest(unittest.TestCase):
    def setUp(self):
        self.adapter = SimulatorAdapter(rule_version='test-rule-v1')
        self.config = make_config()

    def test_record_contains_spec_fields(self):
        world, actor = position('w18-attack', attack_world)
        engine = MinimalDecisionEngine(self.adapter, self.config, seed=3,
                                       particle_count=2)
        _, record = engine.decide(world, actor)
        for field in REQUIRED_FIELDS:
            self.assertIn(field, record, msg=field)
        self.assertTrue(record['decisionId'].startswith(engine.trace.traceId))
        self.assertEqual(record['randomSeed'], engine.trace.seed * 100000 + 1)
        self.assertEqual(record['algorithmVersion'],
                         'v2.0/al-ismcts/v1')
        self.assertEqual(len(record['configHash']), 64)
        self.assertEqual(len(record['ruleVersion']), 64)
        self.assertEqual(len(record['candidateActions']),
                         record['legalActionCount'])
        self.assertEqual(record['candidateActions'][0]['semanticId'],
                         record['legalSemanticIds'][0])
        values = [entry['value'] for entry in record['actionValues']]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertFalse(record['fallbackUsed'])

    def test_selected_action_matches_semantic(self):
        world, actor = position('w18-attack', attack_world)
        engine = MinimalDecisionEngine(self.adapter, self.config, seed=3,
                                       particle_count=2)
        _, record = engine.decide(world, actor)
        self.assertIsNotNone(record['selectedAction'])
        self.assertEqual(record['selectedAction']['semanticId'],
                         record['selectedSemanticId'])

    def test_trace_roundtrip_and_summary(self):
        world, actor = position('w18-attack', attack_world)
        engine = MinimalDecisionEngine(self.adapter, self.config, seed=3,
                                       particle_count=2)
        engine.decide(world, actor)
        payload = engine.trace.to_dict()
        self.assertEqual(payload['schemaVersion'], TRACE_SCHEMA)
        self.assertEqual(payload['traceId'], engine.trace.traceId)
        self.assertEqual(len(payload['records']), 1)
        summary = engine.trace.summary()
        self.assertEqual(summary['records'], 1)
        self.assertEqual(summary['maxSearchDepth'],
                         payload['records'][0]['searchDepth'])
        with tempfile.TemporaryDirectory() as folder:
            path = engine.trace.write_json(Path(folder) / 'trace.json')
            loaded = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertEqual(loaded['records'][0]['decisionId'],
                         payload['records'][0]['decisionId'])


class MatchReplayTest(unittest.TestCase):
    def setUp(self):
        self.adapter = SimulatorAdapter(rule_version='test-rule-v1')
        self.config = make_config()

    def _artifact(self, max_decisions=8):
        artifact, result = play_match(
            self.adapter, self.config, LINEUP, match_seed=5,
            max_decisions=max_decisions, particle_count=2)
        return artifact, result

    def test_match_replay_reproduces_every_logged_step(self):
        artifact, result = self._artifact()
        self.assertEqual(artifact['schemaVersion'], REPLAY_SCHEMA)
        self.assertGreater(len(artifact['trace']['records']), 0)
        report = replay_match(artifact, self.adapter)
        self.assertEqual(report['mismatches'], [])
        self.assertTrue(report['matched'])
        self.assertTrue(report['finalDigestMatched'])
        self.assertEqual(report['records'], len(result['records']))

    def test_replay_detects_tampered_observation(self):
        artifact, _ = self._artifact()
        tampered = copy.deepcopy(artifact)
        tampered['trace']['records'][0]['observationHash'] = 'f' * 64
        report = replay_match(tampered, self.adapter)
        self.assertFalse(report['matched'])
        self.assertEqual(report['mismatches'][0]['field'], 'observationHash')
        self.assertEqual(report['mismatches'][0]['index'], 0)

    def test_replay_detects_tampered_selection(self):
        artifact, _ = self._artifact()
        tampered = copy.deepcopy(artifact)
        record = tampered['trace']['records'][0]
        record['selectedSemanticId'] = 'not-a-real-semantic'
        record['selectedActionId'] = 'not-a-real-action'
        report = replay_match(tampered, self.adapter)
        self.assertFalse(report['matched'])
        self.assertEqual(report['mismatches'][0]['field'], 'selectedSemanticId')

    def test_policy_replay_is_exactly_reproducible(self):
        artifact, _ = self._artifact()
        report = replay_policy(artifact, self.adapter, self.config)
        self.assertEqual(report['mismatches'], [])
        self.assertTrue(report['matched'])
        self.assertTrue(report['configMatches'])
        self.assertTrue(report['finalDigestMatched'])

    def test_policy_replay_flags_config_mismatch(self):
        artifact, _ = self._artifact()
        other = make_config(belief={'particleCount': 3})
        report = replay_policy(artifact, self.adapter, other)
        self.assertFalse(report['configMatches'])
        self.assertIn('mismatches', report)

    def test_artifact_roundtrip(self):
        artifact, _ = self._artifact(max_decisions=4)
        with tempfile.TemporaryDirectory() as folder:
            path = write_artifact(Path(folder) / 'match.json', artifact)
            loaded = read_artifact(path)
        self.assertEqual(loaded['lineup'], artifact['lineup'])
        self.assertEqual(loaded['trace']['records'][0]['decisionId'],
                         artifact['trace']['records'][0]['decisionId'])
        self.assertTrue(replay_match(loaded, self.adapter)['matched'])

    def test_compare_records_reports_value_difference(self):
        artifact, _ = self._artifact(max_decisions=3)
        records = copy.deepcopy(artifact['trace']['records'])
        mutated = copy.deepcopy(records)
        mutated[-1]['qValues'] = {'fake': 0.123}
        mismatches = compare_records(records, mutated, include_values=True)
        self.assertEqual([item['field'] for item in mismatches], ['qValues'])
        self.assertEqual(compare_records(records, mutated,
                                         include_values=False), [])


if __name__ == '__main__':
    unittest.main()
