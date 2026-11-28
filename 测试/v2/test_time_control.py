"""W17 时间控制与 Anytime 搜索测试。

验收项（规范 15）：

1. Anytime：每次决策先建立已验证的合法基线动作，预算不足时返回它；
2. 预算：普通/复杂档位、尾部预留、P99 估计、无样本时不阻止首轮；
3. 超时保护：工作窗口用尽即停止扩展，返回此前已验证的动作；
4. Fallback 六级优先级，且最终一定落在规则引擎给出的合法动作上。
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.core.errors import EngineError, ErrorCode
from 决策引擎.v2.htn import TaskContext
from 决策引擎.v2.runtime.budget import SearchBudget
from 决策引擎.v2.runtime.decision_engine import MinimalDecisionEngine
from 决策引擎.v2.runtime.fallback_policy import (
    AVOID_IMMEDIATE_LOSS,
    FORCED_RESCUE,
    IMMEDIATE_WIN,
    POLICY_BASELINE,
    SAFE_FIRST_LEGAL,
    SEARCH_BEST,
    choose_fallback,
)
from 决策引擎.v2.runtime.phases import METHOD_FALLBACK
from 决策引擎.v2.search import ISMCTSSearch, STATUS_PRIOR
from 测试.v2.test_phase_pipeline import adapter, context, make_config
from 测试.v2.test_tactical import aoe_world, attack_world, position


def is_legal(world, actor, action):
    if action is None:
        return False
    return any(action.get('action_id') == item.get('action_id')
               and action.get('type') == item.get('type')
               for item in adapter().raw_actions(world, actor))


class SearchBudgetTest(unittest.TestCase):
    def test_reserve_keeps_tail_for_action_selection(self):
        budget = SearchBudget(200)
        self.assertAlmostEqual(budget.reserve_ms, 30.0, places=6)
        self.assertAlmostEqual(
            (budget.work_deadline - budget.started) * 1000.0, 170.0, places=3)

    def test_first_iteration_is_allowed_without_samples(self):
        budget = SearchBudget(200)
        self.assertTrue(budget.can_start_next())
        self.assertIsNone(budget.cut_off_reason)

    def test_p99_estimate_stops_iteration_that_cannot_fit(self):
        budget = SearchBudget(200)
        budget.record_iteration(120.0)
        now = budget.started + 0.15  # 工作窗口只剩 20ms，容不下 120ms 的迭代
        self.assertFalse(budget.can_start_next(now))
        self.assertEqual(budget.cut_off_reason,
                         'INSUFFICIENT_BUDGET_FOR_ITERATION')

    def test_expired_work_window_reports_deadline(self):
        budget = SearchBudget(200)
        self.assertFalse(budget.can_start_next(budget.started + 0.20))
        self.assertEqual(budget.cut_off_reason, 'WORK_DEADLINE')

    def test_p99_uses_ninety_ninth_percentile(self):
        budget = SearchBudget(1000)
        for value in range(1, 101):
            budget.record_transition(float(value))
        self.assertAlmostEqual(budget.p99_transition_ms, 99.0, places=3)

    def test_diagnostics_snapshot_is_json_friendly(self):
        budget = SearchBudget(200)
        budget.record_iteration(10.0)
        payload = budget.to_dict()
        self.assertEqual(payload['transitionSamples'], 0)
        self.assertEqual(payload['iterationSamples'], 1)
        self.assertIn('cutOffReason', payload)


class AnytimeSearchTest(unittest.TestCase):
    def test_search_finishes_iterations_within_budget_and_reports_baseline(self):
        world, actor = position('w17-attack', attack_world)
        config = make_config()
        ctx = context(world, actor, config)
        result = ISMCTSSearch(adapter(), config, seed=5).decide(
            ctx, max_iterations=2, deadline_ms=60000)
        self.assertIsNotNone(result.action)
        self.assertTrue(is_legal(world, actor, result.action))
        self.assertEqual(result.iterations, 2)
        self.assertFalse(result.diagnostics['cutOff'])
        self.assertEqual(result.diagnostics['budget']['iterationSamples'], 2)
        self.assertGreater(result.diagnostics['budget']['p99IterationMs'], 0.0)
        self.assertIsNotNone(result.diagnostics['baselineSemanticId'])

    def test_exhausted_budget_returns_verified_prior_action(self):
        world, actor = position('w17-attack', attack_world)
        config = make_config()
        ctx = context(world, actor, config)
        result = ISMCTSSearch(adapter(), config, seed=5).decide(
            ctx, max_iterations=4, deadline_ms=1)
        self.assertEqual(result.status, STATUS_PRIOR)
        self.assertEqual(result.iterations, 0)
        self.assertTrue(is_legal(world, actor, result.action))
        self.assertTrue(result.diagnostics['cutOff'])
        self.assertEqual(result.diagnostics['cutOffReason'], 'WORK_DEADLINE')

    def test_iteration_limit_caps_a_long_budget(self):
        world, actor = position('w17-attack', attack_world)
        config = make_config()
        ctx = context(world, actor, config)
        result = ISMCTSSearch(adapter(), config, seed=5).decide(
            ctx, max_iterations=3, deadline_ms=60000)
        self.assertEqual(result.iterations, 3)
        self.assertEqual(result.diagnostics['iterationLimit'], 3)


class _Semantic:
    def __init__(self, semantic_id, kind, action, cards=()):
        self.semanticId = semantic_id
        self.kind = kind
        self.action = action
        self.cardIds = list(cards)


class _StubCtx:
    def __init__(self, semantics, hp=3, config=None):
        self.world = SimpleNamespace(players={'P1': SimpleNamespace(hp=hp)})
        self.actor = 'P1'
        self.config = config or {}
        self.semantics = semantics

    def legal_semantics(self):
        return list(self.semantics)

    def resolve(self, semantic):
        return semantic.action

    def semantic(self, semantic_id):
        return next((item for item in self.semantics
                     if item.semanticId == semantic_id), None)

    def name_of(self, uid):
        return '桃'


class _StubAdapter:
    def __init__(self, actions):
        self.actions = actions

    def raw_actions(self, world, actor):
        return list(self.actions)

    def raw_observation(self, world, actor):
        return {'players': {actor: {'hand': []}}, 'phase': {'phase': 'PLAY'}}


class FallbackPriorityTest(unittest.TestCase):
    def setUp(self):
        self.use = {'action_id': 'a-use', 'type': 'USE_CARD',
                    'parameters': {'uid': 'c1'}}
        self.end = {'action_id': 'a-end', 'type': 'END_PLAY_PHASE',
                    'parameters': {}}

    def test_immediate_win_has_highest_priority(self):
        win = _Semantic('s-win', 'USE_CARD', self.use)
        ctx = _StubCtx([win], config={'tactical': {'maxMs': 50}})
        solved = SimpleNamespace(diagnostics={'forcedWins': ['s-win'],
                                              'lethal': True})
        with mock.patch('决策引擎.v2.tactical.kill_lines',
                        return_value=solved):
            action, info = choose_fallback(None, 'P1', _StubAdapter([self.use]),
                                           ctx=ctx)
        self.assertEqual(info['source'], IMMEDIATE_WIN)
        self.assertEqual(action['action_id'], 'a-use')

    def test_forced_rescue_when_only_rescue_is_legal(self):
        rescue = _Semantic('s-rescue', 'RESCUE', self.use)
        ctx = _StubCtx([rescue])
        action, info = choose_fallback(None, 'P1', _StubAdapter([self.use]),
                                       ctx=ctx)
        self.assertEqual(info['source'], FORCED_RESCUE)
        self.assertEqual(action['action_id'], 'a-use')

    def test_self_rescue_when_dying(self):
        rescue = _Semantic('s-self', 'USE_CARD', self.use, cards=['c1'])
        ctx = _StubCtx([rescue], hp=0)
        action, info = choose_fallback(None, 'P1', _StubAdapter([self.use]),
                                       ctx=ctx)
        self.assertEqual(info['source'], AVOID_IMMEDIATE_LOSS)
        self.assertEqual(action['action_id'], 'a-use')

    def test_search_best_is_used_before_policy_baseline(self):
        use = _Semantic('s-use', 'USE_CARD', self.use)
        ctx = _StubCtx([use])
        action, info = choose_fallback(None, 'P1', _StubAdapter([self.use]),
                                       ctx=ctx, baseline=self.use)
        self.assertEqual(info['source'], SEARCH_BEST)
        self.assertIs(action, self.use)

    def test_policy_baseline_without_context(self):
        adapter_stub = _StubAdapter([self.use, self.end])
        with mock.patch(
                '决策引擎.v2.runtime.fallback_policy.choose_action',
                return_value=(self.end, {'policy': 'test'})):
            action, info = choose_fallback(None, 'P1', adapter_stub)
        self.assertEqual(info['source'], POLICY_BASELINE)
        self.assertEqual(action['action_id'], 'a-end')

    def test_safe_legal_action_when_policy_raises(self):
        adapter_stub = _StubAdapter([self.use, self.end])
        with mock.patch(
                '决策引擎.v2.runtime.fallback_policy.choose_action',
                side_effect=RuntimeError('boom')):
            action, info = choose_fallback(None, 'P1', adapter_stub)
        self.assertEqual(info['source'], SAFE_FIRST_LEGAL)
        self.assertEqual(action['type'], 'END_PLAY_PHASE')
        self.assertIn('boom', info['error'])

    def test_local_win_check_returns_legal_action_on_real_board(self):
        world, actor = position('w17-aoe', aoe_world)
        config = make_config()
        ctx = context(world, actor, config)
        action, info = choose_fallback(world, actor, adapter(), ctx=ctx)
        self.assertTrue(is_legal(world, actor, action))
        self.assertIn(info['source'], (IMMEDIATE_WIN, SEARCH_BEST,
                                       POLICY_BASELINE, SAFE_FIRST_LEGAL))


class EngineFallbackGuardTest(unittest.TestCase):
    def test_pipeline_error_falls_back_to_legal_action(self):
        world, actor = position('w17-attack', attack_world)
        engine = MinimalDecisionEngine(adapter(), make_config(), seed=11,
                                       particle_count=2)
        with mock.patch(
                '决策引擎.v2.runtime.decision_engine.PhasePipeline.decide',
                side_effect=EngineError(ErrorCode.INTERNAL_ERROR, 'boom')):
            action, record = engine.decide(world, actor)
        self.assertEqual(record['source'], METHOD_FALLBACK)
        self.assertTrue(is_legal(world, actor, action))
        self.assertIn(record['phaseDiagnostics']['fallbackSource'],
                      (SEARCH_BEST, POLICY_BASELINE, SAFE_FIRST_LEGAL))

    def test_fallback_disabled_propagates_error(self):
        world, actor = position('w17-attack', attack_world)
        config = apply_overrides(make_config(),
                                 {'runtime': {'fallbackEnabled': False}})
        engine = MinimalDecisionEngine(adapter(), config, seed=11,
                                       particle_count=2)
        with mock.patch(
                '决策引擎.v2.runtime.decision_engine.PhasePipeline.decide',
                side_effect=EngineError(ErrorCode.INTERNAL_ERROR, 'boom')):
            with self.assertRaises(EngineError):
                engine.decide(world, actor)


class PhaseBudgetSelectionTest(unittest.TestCase):
    def test_complex_play_position_gets_larger_budget(self):
        from 决策引擎.v2.runtime.phases import PhasePipeline

        config = make_config()
        pipeline = PhasePipeline(adapter(), config, seed=7, particle_count=2)
        self.assertEqual(pipeline._budget('PLAY', [1, 2, 3]),
                         config['runtime']['complexBudgetMs'])
        self.assertEqual(pipeline._budget('PLAY', [1, 2]),
                         config['runtime']['normalBudgetMs'])
        self.assertEqual(pipeline._budget('DISCARD', [1, 2, 3]),
                         config['runtime']['normalBudgetMs'])


if __name__ == '__main__':
    unittest.main()
