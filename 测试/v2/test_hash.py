"""W03 状态哈希测试：相同观察、不同隐藏真实状态。"""
import copy
import unittest

from 决策引擎.v2.core import config as config_module
from 决策引擎.v2.core.hash import (
    belief_hash,
    canonical_json,
    configuration_hash,
    hash_value,
    information_set_hash,
    observation_hash,
)
from 世界模型 import GameWorld

LINEUP = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']


def dealt_world(seed=17):
    world = GameWorld(list(LINEUP), seed=seed)
    world.command('start_match')
    return world


class ObservationHashTests(unittest.TestCase):
    def test_same_observation_with_different_hidden_enemy_cards(self):
        w1 = dealt_world()
        w2 = copy.deepcopy(w1)
        hand_p2 = w2.zones[('HAND', 'P2', None)]
        hand_p3 = w2.zones[('HAND', 'P3', None)]
        hand_p2[0], hand_p3[0] = hand_p3[0], hand_p2[0]

        self.assertNotEqual(w1.digest(), w2.digest(), '隐藏真实状态必须不同')

        obs1 = w1.observe('P1')
        obs2 = w2.observe('P1')
        self.assertEqual(obs1, obs2, '敌方手牌交换不应改变 P1 的观察')
        self.assertEqual(observation_hash(obs1), observation_hash(obs2))
        self.assertEqual(information_set_hash(obs1), information_set_hash(obs2))
        self.assertNotIn('hand', obs1['players']['P2'])
        self.assertNotIn('hand', obs1['players']['P3'])
        self.assertIn('hand', obs1['players']['P4'])

    def test_enemy_hand_is_rejected(self):
        obs = dealt_world().observe('P1')
        leaked = copy.deepcopy(obs)
        leaked['players']['P2']['hand'] = []
        for function in (observation_hash, information_set_hash):
            with self.subTest(function=function.__name__):
                with self.assertRaises(Exception) as ctx:
                    function(leaked)
                self.assertEqual(getattr(ctx.exception, 'code', None), 'OBSERVATION_LEAK')

    def test_information_set_hash_ignores_cached_observation_hash(self):
        obs = dealt_world().observe('P1')
        base = information_set_hash(obs)
        cached = copy.deepcopy(obs)
        cached['observationHash'] = 'cached-value'
        self.assertEqual(information_set_hash(cached), base)

    def test_invalid_schema_is_rejected(self):
        with self.assertRaises(Exception) as ctx:
            observation_hash({'schema_version': 'unknown', 'viewer': 'P1', 'players': {}})
        self.assertEqual(getattr(ctx.exception, 'code', None), 'INTERNAL_ERROR')

    def test_hash_is_key_order_independent(self):
        value = {'b': [1, {'z': 2, 'a': 3}], 'a': None}
        reordered = {'a': None, 'b': [1, {'a': 3, 'z': 2}]}
        self.assertEqual(canonical_json(value), canonical_json(reordered))
        self.assertEqual(hash_value(value), hash_value(reordered))


class BeliefHashTests(unittest.TestCase):
    def _belief(self):
        return {
            'observationHash': 'obs-hash',
            'beliefVersion': 'b1',
            'ess': 1.5,
            'normalized': True,
            'particles': [
                {'particleId': 'p1', 'weight': 0.5, 'seed': 11, 'generation': 1,
                 'hiddenWorldHandle': {'secret': 'a'}},
                {'particleId': 'p2', 'weight': 0.5, 'seed': 12, 'generation': 1,
                 'hiddenWorldHandle': {'secret': 'b'}},
            ],
        }

    def test_order_and_handles_do_not_change_hash(self):
        belief = self._belief()
        base = belief_hash(belief)
        shuffled = copy.deepcopy(belief)
        shuffled['particles'].reverse()
        shuffled['particles'][0]['hiddenWorldHandle'] = {'secret': 'changed'}
        self.assertEqual(belief_hash(shuffled), base)

    def test_weight_change_changes_hash(self):
        belief = self._belief()
        base = belief_hash(belief)
        belief['particles'][0]['weight'] = 0.7
        self.assertNotEqual(belief_hash(belief), base)

    def test_duplicate_particle_is_rejected(self):
        belief = self._belief()
        belief['particles'][1]['particleId'] = 'p1'
        with self.assertRaises(Exception) as ctx:
            belief_hash(belief)
        self.assertEqual(getattr(ctx.exception, 'code', None), 'INVALID_PARTICLE')

    def test_empty_belief_is_rejected(self):
        with self.assertRaises(Exception) as ctx:
            belief_hash({'particles': []})
        self.assertEqual(getattr(ctx.exception, 'code', None), 'INVALID_PARTICLE')


class ConfigurationHashTests(unittest.TestCase):
    def test_matches_config_module_hash(self):
        config = config_module.default_config()
        self.assertEqual(configuration_hash(config), config_module.config_hash(config))


if __name__ == '__main__':
    unittest.main()
