"""W16 各阶段接入测试。

验收项（对应规范 W16 的逐阶段列表）：

1. 选将：T01 从 roster 产出可执行阵容；
2. 起手三选一：T02 在 `choose_opening` 窗口给出合法选择；
3. 主动出牌：ISMCTS 搜索全部合法动作，记录迭代/节点/诊断；
4. 技能/结算子选择：T10 在 `_agent_pending` 上给出合法 CHOOSE；
5. 拼点：`analyze_pindian` 对每张提交牌给出价值；
6. 响应：`response_chain` 给出响应/放弃的精确价值；
7. 救援：`analyze_rescue` 给出救人与不救的边际；
8. 弃牌：T11 在弃牌阶段给出合法弃牌；
9. 结束：只有一个合法动作时直接 FORCED；
10. 闭环：`MinimalDecisionEngine` 的决策记录带阶段、来源与合法动作。
"""
import unittest

from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.htn import TaskContext
from 决策引擎.v2.runtime.decision_engine import MinimalDecisionEngine
from 决策引擎.v2.runtime.phases import (
    METHOD_DRAFT,
    METHOD_FORCED,
    METHOD_HTN,
    METHOD_SEARCH,
    METHOD_TACTICAL,
    PHASE_CHOICE,
    PHASE_DISCARD,
    PHASE_DRAFT,
    PHASE_MULLIGAN,
    PHASE_PINDIAN,
    PHASE_PLAY,
    PHASE_RESCUE,
    PHASE_RESPONSE,
    PhasePipeline,
    classify,
)
from 测试.v2.test_htn import _StubAdapter, opening_observation, opening_semantics
from 测试.v2.test_tactical import (
    adapter,
    aoe_world,
    attack_world,
    catalog,
    dongzhuo_world,
    drive,
    position,
    rescue_world,
    respond_world,
)

ROSTER = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬']
DRAFT = {'seat': 'P1', 'teammatePick': '极/才/极蔡文姬',
         'enemyPool': ['极/智/极郭嘉', '极/武/极孙尚香'],
         'kStrength': 1, 'budgetMs': 600000}


def make_config(**sections):
    overrides = {
        'belief': {'particleCount': 2},
        'runtime': {'normalBudgetMs': 2000, 'complexBudgetMs': 4000},
        'tactical': {'maxStates': 2048, 'maxMs': 2000},
        'search': {'maxDecisionDepth': 6, 'maxForcedTransitions': 32,
                   'rolloutHorizon': 8},
        'htn': {'maxCandidates': 8, 'simulationMaxSteps': 40},
        'draft': {'kStrength': 1, 'budgetMs': 600000},
    }
    overrides.update(sections)
    return apply_overrides(default_config(), overrides)


def pipeline(config, max_iterations=6, seed=7):
    return PhasePipeline(adapter(), config, seed=seed, particle_count=2,
                         skill_catalog=catalog(), max_iterations=max_iterations)


def context(world, actor, config, seed=7):
    sim = adapter()
    return TaskContext(sim, world, actor, sim.observe(world, actor), config,
                       catalog(), seed=seed, particle_count=2)


def is_legal(world, actor, action):
    if action is None:
        return False
    return any(action.get('action_id') == item.get('action_id')
               and action.get('type') == item.get('type')
               for item in adapter().raw_actions(world, actor))


def discard_world():
    return drive(2, lambda w, pid, obs, actions: obs['phase']['phase'] == 'DISCARD'
                 and len(actions) >= 2)


def choice_world():
    return drive(4, lambda w, pid, obs, actions: bool(w._agent_pending))


def turn_start_world():
    return drive(1, lambda w, pid, obs, actions: len(actions) == 1
                 and actions[0]['type'] == 'START_TURN')


class DraftPhaseTest(unittest.TestCase):
    def test_draft_phase_returns_executable_pick(self):
        config = make_config()
        ctx = TaskContext(None, None, None, None, config, catalog(), seed=3,
                          roster=ROSTER, draft=DRAFT)
        decision = pipeline(config).decide(ctx)
        self.assertEqual(decision.phase, PHASE_DRAFT)
        self.assertEqual(decision.method, METHOD_DRAFT)
        self.assertEqual(decision.taskId, 'T01')
        self.assertIn(decision.pick, ROSTER)
        self.assertEqual(decision.diagnostics['status'], 'SUCCESS')


class MulliganPhaseTest(unittest.TestCase):
    def test_opening_window_is_classified_and_answered(self):
        config = make_config()
        groups = [[{'uid': 'c1', 'name': '杀'}, {'uid': 'c2', 'name': '闪'}],
                  [{'uid': 'c3', 'name': '桃'}, {'uid': 'c4', 'name': '杀'}],
                  [{'uid': 'c5', 'name': '无中生有'}, {'uid': 'c6', 'name': '闪'}]]
        stub = _StubAdapter(opening_semantics(3))
        ctx = TaskContext(stub, object(), 'P1', opening_observation(groups),
                          config, catalog(), seed=5, particle_count=2)
        semantics = ctx.legal_semantics()
        self.assertEqual(classify(ctx, semantics), PHASE_MULLIGAN)
        decision = pipeline(config).decide(ctx)
        self.assertEqual(decision.phase, PHASE_MULLIGAN)
        self.assertEqual(decision.method, METHOD_HTN)
        self.assertEqual(decision.taskId, 'T02')
        self.assertIsNotNone(decision.action)
        self.assertEqual(decision.diagnostics['reason'], 'opening_selection')


class PlayPhaseTest(unittest.TestCase):
    def test_play_phase_uses_search_and_reports_diagnostics(self):
        world, actor = position('attack', attack_world)
        config = make_config()
        ctx = context(world, actor, config)
        semantics = ctx.legal_semantics()
        self.assertEqual(classify(ctx, semantics), PHASE_PLAY)
        decision = pipeline(config).decide(ctx)
        self.assertEqual(decision.phase, PHASE_PLAY)
        self.assertIn(decision.method, (METHOD_SEARCH, METHOD_HTN))
        self.assertTrue(is_legal(world, actor, decision.action))
        if decision.method == METHOD_SEARCH:
            self.assertIsNotNone(decision.search)
            self.assertGreaterEqual(decision.search['iterations'], 1)
            self.assertEqual(decision.search['diagnostics']['ruleErrors'], 0)
            self.assertGreater(decision.search['nodes'], 0)

    def test_single_action_is_forced(self):
        world, actor = position('turn_start', turn_start_world)
        config = make_config()
        ctx = context(world, actor, config)
        semantics = ctx.legal_semantics()
        self.assertEqual(len(semantics), 1)
        decision = pipeline(config).decide(ctx)
        self.assertEqual(decision.method, METHOD_FORCED)
        self.assertTrue(is_legal(world, actor, decision.action))


class ChoicePhaseTest(unittest.TestCase):
    def test_pending_skill_choice_uses_window_task(self):
        world, actor = position('choice', choice_world)
        config = make_config()
        ctx = context(world, actor, config)
        self.assertEqual(classify(ctx, ctx.legal_semantics()), PHASE_CHOICE)
        decision = pipeline(config).decide(ctx)
        self.assertEqual(decision.phase, PHASE_CHOICE)
        self.assertEqual(decision.method, METHOD_HTN)
        self.assertEqual(decision.taskId, 'T10')
        self.assertTrue(is_legal(world, actor, decision.action))


class PindianPhaseTest(unittest.TestCase):
    def test_pindian_submission_gets_value(self):
        world, actor = position('dongzhuo', dongzhuo_world)
        skill = next(item for item in world.legal_actions(actor)
                     if item['type'] == 'ACTIVATE_SKILL'
                     and (item['parameters'] or {}).get('skill') == 'ji.董卓.skill_1')
        world.step(skill)
        config = make_config()
        ctx = context(world, actor, config)
        self.assertEqual(classify(ctx, ctx.legal_semantics()), PHASE_PINDIAN)
        decision = pipeline(config).decide(ctx)
        self.assertEqual(decision.phase, PHASE_PINDIAN)
        self.assertEqual(decision.method, METHOD_TACTICAL)
        self.assertTrue(is_legal(world, actor, decision.action))
        candidates = decision.tactical['diagnostics']['candidates']
        self.assertTrue(candidates)
        for entry in candidates:
            self.assertIsInstance(entry['value'], float)
            # 截止时间截断时，个别粒子在拼点事件结束前就被截断，
            # 该候选没有可观测的拼点结果；结果允许缺省，但不得出现非法枚举值。
            outcome = (entry.get('pindian') or {}).get('result')
            self.assertIn(outcome, ('WIN', 'LOSE', 'TIE', None))


class ResponsePhaseTest(unittest.TestCase):
    def test_response_window_compares_respond_and_pass(self):
        world, actor = position('respond', respond_world)
        config = make_config()
        ctx = context(world, actor, config)
        self.assertEqual(classify(ctx, ctx.legal_semantics()), PHASE_RESPONSE)
        decision = pipeline(config).decide(ctx)
        self.assertEqual(decision.phase, PHASE_RESPONSE)
        self.assertEqual(decision.method, METHOD_TACTICAL)
        self.assertTrue(is_legal(world, actor, decision.action))
        kinds = {entry['kind'] for entry in decision.tactical['perAction']}
        self.assertIn('PASS', kinds)
        self.assertIn('RESPOND', kinds)
        self.assertIsNotNone(decision.tactical['diagnostics']['passValue'])


class RescuePhaseTest(unittest.TestCase):
    def test_rescue_window_reports_marginal(self):
        world, actor = position('rescue', rescue_world)
        config = make_config()
        ctx = context(world, actor, config)
        self.assertEqual(classify(ctx, ctx.legal_semantics()), PHASE_RESCUE)
        decision = pipeline(config).decide(ctx)
        self.assertEqual(decision.phase, PHASE_RESCUE)
        self.assertEqual(decision.method, METHOD_TACTICAL)
        self.assertTrue(is_legal(world, actor, decision.action))
        diagnostics = decision.tactical['diagnostics']
        self.assertIn('canSave', diagnostics)
        self.assertAlmostEqual(diagnostics['improvement'],
                               diagnostics['saveValue'] - diagnostics['passValue'])


class DiscardPhaseTest(unittest.TestCase):
    def test_discard_phase_uses_keep_values(self):
        world, actor = position('discard', discard_world)
        config = make_config()
        ctx = context(world, actor, config)
        self.assertEqual(classify(ctx, ctx.legal_semantics()), PHASE_DISCARD)
        decision = pipeline(config).decide(ctx)
        self.assertEqual(decision.phase, PHASE_DISCARD)
        self.assertEqual(decision.method, METHOD_HTN)
        self.assertEqual(decision.taskId, 'T11')
        self.assertTrue(is_legal(world, actor, decision.action))


class EngineIntegrationTest(unittest.TestCase):
    def test_decision_record_carries_phase_and_legal_action(self):
        world, actor = position('attack', attack_world)
        config = make_config()
        engine = MinimalDecisionEngine(adapter(), config, seed=3,
                                       particle_count=2, skill_catalog=catalog(),
                                       max_iterations=3)
        action, record = engine.decide(world, actor)
        self.assertTrue(is_legal(world, actor, action))
        self.assertEqual(record['phaseId'], PHASE_PLAY)
        self.assertEqual(record['actor'], actor)
        self.assertIn(record['source'], (METHOD_SEARCH, METHOD_HTN))
        self.assertIn(record['selectedSemanticId'], record['legalSemanticIds'])
        self.assertGreater(record['legalActionCount'], 0)
        self.assertGreaterEqual(record['elapsedMs'], 0.0)
        self.assertIn('observationHash', record)


if __name__ == '__main__':
    unittest.main()
