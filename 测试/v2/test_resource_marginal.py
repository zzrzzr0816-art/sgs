"""W11 资源边际价值测试。"""
import hashlib
import json
import unittest

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.action_adapter import ActionSemantic, ResourceCost
from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.core.errors import EngineError
from 决策引擎.v2.evaluation.resource_marginal import (
    action_resources,
    compute_marginals,
    summarize,
)
from 决策引擎.v2.runtime.decision_engine import MinimalDecisionEngine
from 决策引擎.v2.skills import load_skill_catalog
from 世界模型 import GameWorld

MODEL_ROOT = '武将建模'

# 出牌/拼点阶段的边际价值由阶段管线给出，来源可能是搜索或精确战术求解；
# 测试只要求来源是该管线中的一种可解释方法，不绑定具体实现。
SEARCH_SOURCES = ('SEARCH', 'TACTICAL', 'HTN', 'V2_BASE_UTILITY')


def make_config(particles=2):
    # 固定迭代上限，避免墙钟 deadline 让单次决策耗时过长。
    # 迭代数必须能让搜索覆盖至少 MIN_SEARCH_ROOT_ACTIONS 个根动作，
    # 否则出牌阶段会按设计退回 HTN，本文件就测不到搜索的边际价值表。
    return apply_overrides(default_config(), {
        'belief': {'particleCount': particles},
        'runtime': {'normalBudgetMs': 5000, 'complexBudgetMs': 10000},
        'search': {'iterationLimit': 32},
    })


def semantic(kind, cards=(), skill=None, option=None, costs=()):
    payload = {'kind': kind, 'cards': list(cards), 'skill': skill, 'option': option,
               'costs': [cost.to_dict() for cost in costs]}
    identity = json.dumps(payload, sort_keys=True)
    digest = hashlib.sha256(identity.encode('utf8')).hexdigest()[:16]
    return ActionSemantic(
        semanticId=f'{kind}:{digest}',
        kind=kind,
        cardIds=tuple(cards),
        skillId=skill,
        optionId=option,
        targetIds=(),
        declaredCosts=tuple(costs),
        phaseId='PLAY',
    )


def play_position(lineup, seed=17):
    world = GameWorld(list(lineup), seed=seed)
    world.command('start_match')
    for _ in range(400):
        for pid in world.players:
            actions = world.legal_actions(pid)
            if not actions:
                continue
            obs = world.observe(pid)
            if (pid == 'P1' and obs['phase']['phase'] == 'PLAY'
                    and any(a['type'] == 'END_PLAY_PHASE' for a in actions)):
                return world
            world.step(actions[0] if len(actions) == 1 else choose_action(obs, actions)[0])
            break
        else:
            break
    raise AssertionError('未到达 P1 出牌阶段')


class SyntheticMarginalTests(unittest.TestCase):
    def test_counterfactual_constraint_computes_difference(self):
        use = semantic('USE_CARD', cards=['c1'])
        end = semantic('END_PLAY_PHASE')
        values = {use.semanticId: [0.5, 0.5], end.semanticId: [0.2, 0.2]}
        result = compute_marginals([use, end], values, baseline_value=0.1)
        resource = next(item for item in result['resources']
                        if item['resourceType'] == 'CARD')
        self.assertEqual(resource['resourceId'], 'c1')
        self.assertEqual(resource['dependentActions'], [use.semanticId])
        self.assertEqual(resource['alternativeActions'], [end.semanticId])
        self.assertAlmostEqual(resource['marginalValue'], 0.3)
        self.assertAlmostEqual(result['availableValue'], 0.5)
        self.assertEqual(result['candidateOrder'][0]['semanticId'], use.semanticId)
        self.assertEqual(len(result['resources']), 1)

    def test_action_without_resources(self):
        self.assertEqual(action_resources(semantic('END_PLAY_PHASE')), [])

    def test_declared_cost_becomes_resource(self):
        cost = ResourceCost('CARD', 'c9', 1, True)
        resources = action_resources(semantic('PAY_COST', costs=[cost]))
        self.assertEqual([(item['resourceType'], item['resourceId'],
                           item['costType']) for item in resources],
                         [('CARD', 'c9', 'DECLARED')])

    def test_all_actions_consuming_resource_fall_back_to_baseline(self):
        only = semantic('USE_CARD', cards=['c1'])
        result = compute_marginals([only], {only.semanticId: [0.6, 0.4]},
                                   baseline_value=0.25)
        resource = result['resources'][0]
        self.assertEqual(resource['alternativeActions'], [])
        self.assertAlmostEqual(resource['unavailableValue'], 0.25)
        self.assertAlmostEqual(resource['marginalValue'], 0.25)
        self.assertEqual(resource['confidence']['particles'], 1)

    def test_confidence_records_per_particle_statistics(self):
        use = semantic('USE_CARD', cards=['c1'])
        end = semantic('END_PLAY_PHASE')
        values = {use.semanticId: [0.4, 0.6, 0.5], end.semanticId: [0.1, 0.3, 0.5]}
        result = compute_marginals([use, end], values, baseline_value=0.2)
        confidence = result['resources'][0]['confidence']
        self.assertEqual(confidence['particles'], 3)
        self.assertAlmostEqual(confidence['mean'], (0.3 + 0.3 + 0.0) / 3)
        self.assertEqual(confidence['wins'], 2)
        self.assertEqual(confidence['ties'], 1)
        self.assertGreater(confidence['std'], 0.0)

    def test_marginal_is_non_negative_and_clamped(self):
        use = semantic('USE_CARD', cards=['c1'])
        end = semantic('END_PLAY_PHASE')
        values = {use.semanticId: [-0.2], end.semanticId: [0.0]}
        result = compute_marginals([use, end], values, baseline_value=0.0)
        self.assertGreaterEqual(result['resources'][0]['marginalValue'], 0.0)
        self.assertLessEqual(result['resources'][0]['marginalValue'], 2.0)

    def test_empty_action_set_is_rejected(self):
        with self.assertRaises(EngineError) as ctx:
            compute_marginals([], {}, baseline_value=0.0)
        self.assertEqual(ctx.exception.code, 'INTERNAL_ERROR')


class RealPositionMarginalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_skill_catalog(MODEL_ROOT)

    def _decide(self, lineup, seed=17, particle_count=2):
        world = play_position(lineup, seed=seed)
        before = (world.digest(), len(world.commands))
        adapter = SimulatorAdapter(rule_version='test-rule-v1')
        engine = MinimalDecisionEngine(adapter, make_config(particle_count),
                                       seed=6, particle_count=particle_count,
                                       skill_catalog=self.catalog)
        action, record = engine.decide(world, 'P1')
        self.assertIsNotNone(action)
        return world, before, record, engine

    def test_jishangxiang_selection_card_has_marginal_value(self):
        world, before, record, engine = self._decide(
            ['极/武/极孙尚香', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉'])
        self.assertIn(record['source'], SEARCH_SOURCES)
        self.assertTrue(record['resourceMarginals'])
        self.assertEqual((world.digest(), len(world.commands)), before)
        for item in record['resourceMarginals']:
            self.assertGreater(item['marginalValue'], 0.0)
        card_resources = [item for item in record['resourceMarginals']
                          if item['resourceType'] == 'CARD']
        self.assertTrue(card_resources)
        selected = record['selectedSemanticId']
        self.assertIn(selected, record['qValues'])

    def test_pindian_contest_card_is_a_dependent_resource(self):
        world = play_position(
            ['极/权/极董卓', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉'])
        skill = next(action for action in world.legal_actions('P1')
                     if action['type'] == 'ACTIVATE_SKILL'
                     and action['parameters'].get('skill') == 'ji.董卓.skill_1')
        world.step(skill)
        before = (world.digest(), len(world.commands))
        choices = world.legal_actions('P1')
        self.assertTrue(choices)
        self.assertTrue(all(action['type'] == 'CHOOSE' for action in choices))
        answers = {action['parameters']['answer']: action for action in choices}
        self.assertTrue(answers)

        adapter = SimulatorAdapter(rule_version='test-rule-v1')
        engine = MinimalDecisionEngine(adapter, make_config(2), seed=6,
                                       particle_count=2, skill_catalog=self.catalog)
        action, record = engine.decide(world, 'P1')
        self.assertIsNotNone(action)
        self.assertIn(record['source'], SEARCH_SOURCES)
        self.assertEqual((world.digest(), len(world.commands)), before)

        cards = [item for item in record['resourceDependencies']
                 if item['resourceType'] == 'CARD']
        self.assertEqual(len(cards), len(answers))
        for item in cards:
            self.assertIn(item['resourceId'], answers)
            self.assertEqual(len(item['dependentActions']), 1)
        selected_card = next(item for item in cards
                             if item['dependentActions'] == [record['selectedSemanticId']])
        self.assertEqual(action['parameters']['answer'], selected_card['resourceId'])
        self.assertGreaterEqual(selected_card['marginalValue'], 0.0)
        self.assertEqual([item['resourceType'] for item in record['resourceDependencies']
                          if item['resourceId'] == action['parameters']['answer']],
                         ['CARD'])

    def test_jieweiyan_is_executable_and_weiyan_resources_are_not_fabricated(self):
        character = self.catalog.for_character('界限/风界/界魏延')
        self.assertIsNotNone(character)
        self.assertEqual(character['irSources'], ['RUNTIME_EXECUTABLE_IR'])

        character = self.catalog.for_character('神话/风/魏延')
        self.assertIsNotNone(character)
        self.assertEqual(character['irSources'], ['RUNTIME_EXECUTABLE_IR'])
        for skill in character['skills']:
            self.assertIn('irreversibleEffects', skill['missingFields'])
            self.assertEqual(skill['irreversibleEffects'], [])
            self.assertEqual(skill['resourceRequirements'], [])
            resources = action_resources(
                semantic('ACTIVATE_SKILL', skill=skill['skillId']), self.catalog)
            self.assertEqual([item['resourceType'] for item in resources],
                             ['SKILL_USE'])

    def test_summary_keeps_only_positive_resources(self):
        use = semantic('USE_CARD', cards=['c1'])
        end = semantic('END_PLAY_PHASE')
        result = compute_marginals([use, end],
                                   {use.semanticId: [0.5], end.semanticId: [0.5]},
                                   baseline_value=0.0)
        self.assertEqual(summarize(result), [])


if __name__ == '__main__':
    unittest.main()
