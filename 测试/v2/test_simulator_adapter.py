"""W05 模拟器 Adapter 测试。"""
import copy
import unittest

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.action_adapter import ActionSemantic
from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 世界模型 import GameWorld

LINEUP = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']


def play_position(seed=17):
    world = GameWorld(list(LINEUP), seed=seed)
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


class StubWorld:
    def __init__(self, ended, winner):
        self.match_state = {'ended': ended, 'winner': winner}


class SimulatorAdapterTests(unittest.TestCase):
    def setUp(self):
        self.adapter = SimulatorAdapter(rule_version='test-rule-v1')
        self.world = play_position()

    def test_observation_structure_and_private_split(self):
        obs = self.adapter.observe(self.world, 'P1')
        self.assertEqual(obs['observerId'], 'P1')
        self.assertEqual(obs['teamId'], 'A')
        self.assertEqual(obs['phase'], 'PLAY')
        self.assertEqual(obs['ruleVersion'], 'test-rule-v1')
        self.assertEqual(len(obs['observationHash']), 64)
        self.assertNotIn('hand', obs['publicState']['players']['P2'])
        self.assertNotIn('hand', obs['publicState']['players']['P3'])
        raw = self.adapter.raw_observation(self.world, 'P1')
        self.assertEqual(len(obs['ownPrivateState']['hand']),
                         len(raw['players']['P1']['hand']))
        self.assertEqual(len(obs['ownPrivateState']['teammateHands']['P4']),
                         len(raw['players']['P4']['hand']))
        self.assertEqual(len(obs['knownCards']),
                         len(raw['players']['P1']['hand']) + len(raw['players']['P4']['hand']))
        self.assertIsInstance(obs['deckConstraints']['drawPileCount'], int)
        self.assertTrue(obs['deckConstraints']['unknownOrder'])

    def test_same_observation_across_hidden_worlds_has_same_root_actions(self):
        other = copy.deepcopy(self.world)
        hand_p2 = other.zones[('HAND', 'P2', None)]
        hand_p3 = other.zones[('HAND', 'P3', None)]
        hand_p2[0], hand_p3[0] = hand_p3[0], hand_p2[0]
        self.assertNotEqual(self.world.digest(), other.digest())

        first = self.adapter.observe(self.world, 'P1')
        second = self.adapter.observe(other, 'P1')
        self.assertEqual(first['observationHash'], second['observationHash'])
        self.assertEqual(first['publicState'], second['publicState'])
        self.assertEqual(first['ownPrivateState'], second['ownPrivateState'])
        self.assertEqual(self.adapter.hash_observable_state(first),
                         self.adapter.hash_observable_state(second))
        self.assertEqual(self.adapter.root_semantic_ids(self.world, 'P1'),
                         self.adapter.root_semantic_ids(other, 'P1'))

    def test_legal_actions_are_semantic(self):
        semantics = self.adapter.legal_actions(self.world, 'P1')
        raw = self.adapter.raw_actions(self.world, 'P1')
        self.assertEqual(len(semantics), len(raw))
        self.assertTrue(all(isinstance(item, ActionSemantic) for item in semantics))
        self.assertEqual(len({item.semanticId for item in semantics}),
                         len({item.semanticId for item in semantics}))

    def test_apply_semantic_action(self):
        semantic = next(item for item in self.adapter.legal_actions(self.world, 'P1')
                        if item.kind == 'END_PLAY_PHASE')
        before = len(self.world.commands)
        result = self.adapter.apply_action(self.world, semantic, seed=99)
        self.assertTrue(result.applied)
        self.assertFalse(result.terminal)
        self.assertIsNone(result.winnerTeam)
        self.assertFalse(result.seedHonored)
        self.assertGreater(result.revision, before)
        self.assertNotEqual(self.adapter.current_phase(self.world), 'PLAY')

    def test_clone_world_is_independent(self):
        clone = self.adapter.clone_world(self.world)
        semantic = next(item for item in self.adapter.legal_actions(clone, 'P1')
                        if item.kind == 'END_PLAY_PHASE')
        self.adapter.apply_action(clone, semantic)
        self.assertEqual(self.adapter.current_phase(self.world), 'PLAY')
        self.assertNotEqual(clone.digest(), self.world.digest())

    def test_terminal_result_mapping(self):
        self.assertEqual(self.adapter.terminal_result(StubWorld(False, None), 'A'), 0.0)
        self.assertEqual(self.adapter.terminal_result(StubWorld(True, 0), 'A'), 1.0)
        self.assertEqual(self.adapter.terminal_result(StubWorld(True, 1), 'A'), -1.0)
        self.assertEqual(self.adapter.terminal_result(StubWorld(True, 1), 'B'), 1.0)

    def test_invalid_semantic_action_is_rejected(self):
        semantic = next(item for item in self.adapter.legal_actions(self.world, 'P1')
                        if item.kind == 'USE_CARD')
        bogus = ActionSemantic(
            semanticId='USE_CARD:000000000000000000000000',
            kind='USE_CARD', cardIds=('missing',), skillId=None, optionId=None,
            targetIds=(), declaredCosts=(), phaseId='PLAY')
        with self.assertRaises(Exception) as ctx:
            self.adapter.apply_action(self.world, bogus)
        self.assertEqual(getattr(ctx.exception, 'code', None), 'INVALID_ACTION')
        self.assertTrue(semantic.semanticId)

    def test_materialize_belief(self):
        obs = self.adapter.observe(self.world, 'P1')
        handle = {'secret': 1}
        self.assertIs(self.adapter.materialize_belief(
            obs, {'particleId': 'p1', 'hiddenWorldHandle': handle}), handle)
        with self.assertRaises(Exception) as ctx:
            self.adapter.materialize_belief(obs, {'particleId': 'p2'})
        self.assertEqual(getattr(ctx.exception, 'code', None), 'INVALID_PARTICLE')


if __name__ == '__main__':
    unittest.main()
