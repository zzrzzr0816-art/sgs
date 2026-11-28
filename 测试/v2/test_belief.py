"""W07 Belief Particle 测试：粒子生成、归一化、ESS、重采样、materialize、牌库守恒。"""
import copy
import unittest

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.belief.belief_update import (
    maybe_resample,
    resample_belief,
    update_belief,
)
from 决策引擎.v2.belief.particle_materializer import materialize, materialize_all
from 决策引擎.v2.belief.particle_sampler import (
    knowledge_partition,
    sample_belief,
    uniformly_weighted,
    validate_conservation,
)
from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.core.errors import EngineError
from 世界模型 import GameWorld

LINEUP = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']
SEED = 17


def play_position(seed=SEED):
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


def make_config(particles=8, systematic=True, ratio=0.5):
    return apply_overrides(default_config(), {
        'belief': {'particleCount': particles,
                   'systematicResampling': systematic,
                   'essResampleRatio': ratio},
        'runtime': {'normalBudgetMs': 5000, 'complexBudgetMs': 10000},
    })


class ParticleSamplingTests(unittest.TestCase):
    def setUp(self):
        self.adapter = SimulatorAdapter(rule_version='test-rule-v1')
        self.world = play_position()
        self.observation = self.adapter.observe(self.world, 'P1')

    def test_sampling_ignores_true_enemy_hand_assignment(self):
        other = copy.deepcopy(self.world)
        hand_p2 = other.zones[('HAND', 'P2', None)]
        hand_p3 = other.zones[('HAND', 'P3', None)]
        hand_p2[0], hand_p3[0] = hand_p3[0], hand_p2[0]
        other_observation = self.adapter.observe(other, 'P1')
        self.assertEqual(self.observation['observationHash'],
                         other_observation['observationHash'])
        self.assertNotEqual(self.world.digest(), other.digest())

        first = sample_belief(self.world, 'P1', make_config(), seed=9, count=8)
        second = sample_belief(other, 'P1', make_config(), seed=9, count=8)
        self.assertEqual(first.hash(), second.hash())
        self.assertEqual([particle['hiddenZones'] for particle in first.particles],
                         [particle['hiddenZones'] for particle in second.particles])
        self.assertEqual(first.observationHash, self.observation['observationHash'])
        self.assertEqual(len(first.particles), 8)
        self.assertAlmostEqual(sum(particle['weight'] for particle in first.particles), 1.0)
        self.assertAlmostEqual(first.ess, 8.0)
        self.assertTrue(uniformly_weighted(first))

    def test_known_and_hidden_partition_matches_public_counts(self):
        partition = knowledge_partition(self.world, 'P1')
        self.assertEqual(partition['unknownPool'],
                         sorted(set(partition['unknownPool'])))
        hidden_counts = partition['hiddenCounts']
        self.assertEqual(hidden_counts[('HAND', 'P2', None)],
                         len(self.world.zones[('HAND', 'P2', None)]))
        self.assertEqual(hidden_counts[('HAND', 'P3', None)],
                         len(self.world.zones[('HAND', 'P3', None)]))
        self.assertEqual(hidden_counts[('DRAW_PILE', None, None)],
                         len(self.world.zones[('DRAW_PILE', None, None)]))
        self.assertEqual(len(partition['known']) + len(partition['unknownPool']),
                         len(self.world.cards))

    def test_particles_do_not_copy_ground_truth_hands(self):
        belief = sample_belief(self.world, 'P1', make_config(), seed=9, count=8)
        truth_p2 = list(self.world.zones[('HAND', 'P2', None)])
        truth_p3 = list(self.world.zones[('HAND', 'P3', None)])
        matches = sum(1 for particle in belief.particles
                      if particle['hiddenZones'][('HAND', 'P2', None)] == truth_p2
                      and particle['hiddenZones'][('HAND', 'P3', None)] == truth_p3)
        self.assertLess(matches, len(belief.particles))

    def test_materialize_preserves_conservation_and_hand_counts(self):
        belief = sample_belief(self.world, 'P1', make_config(), seed=9, count=4)
        handles = materialize_all(self.adapter, self.world, self.observation, belief)
        self.assertEqual(len(handles), 4)
        for handle in handles:
            validate_conservation(handle)
            for pid in self.world.players:
                self.assertEqual(len(handle.cards_in(pid, '手牌')),
                                 len(self.world.cards_in(pid, '手牌')))
            self.assertEqual(len(handle.zones[('DRAW_PILE', None, None)]),
                             len(self.world.zones[('DRAW_PILE', None, None)]))
            self.assertEqual(self.adapter.observe(handle, 'P1')['observationHash'],
                             self.observation['observationHash'])

    def test_materialize_is_cached_and_rejects_stale_observation(self):
        belief = sample_belief(self.world, 'P1', make_config(), seed=9, count=2)
        particle = belief.particles[0]
        first = materialize(self.adapter, self.world, self.observation, particle)
        second = materialize(self.adapter, self.world, self.observation, particle)
        self.assertIs(first, second)

        stale = copy.deepcopy(self.observation)
        stale['observationHash'] = '0' * 64
        with self.assertRaises(EngineError) as ctx:
            materialize(self.adapter, self.world, stale, particle)
        self.assertEqual(ctx.exception.code, 'INVALID_PARTICLE')

    def test_undersampled_is_reported(self):
        small = sample_belief(self.world, 'P1', make_config(), seed=9, count=2)
        self.assertTrue(small.diagnostics['undersampled'])
        full = sample_belief(self.world, 'P1', make_config(), seed=9, count=8)
        self.assertFalse(full.diagnostics['undersampled'])


class BeliefUpdateTests(unittest.TestCase):
    def setUp(self):
        self.adapter = SimulatorAdapter(rule_version='test-rule-v1')
        self.world = play_position()
        self.belief = sample_belief(self.world, 'P1', make_config(), seed=9, count=8)

    def skewed(self):
        ids = self.belief.ids()
        return {pid: (10.0 if index == 0 else 1.0) for index, pid in enumerate(ids)}

    def test_weight_update_normalizes_and_lowers_ess(self):
        updated = update_belief(self.belief, self.skewed(), make_config())
        self.assertAlmostEqual(sum(particle['weight'] for particle in updated.particles), 1.0)
        self.assertLess(updated.ess, len(updated.particles))
        self.assertIn('lastWeightUpdate', updated.diagnostics)
        self.assertTrue(updated.diagnostics['lastWeightUpdate']['needsResample'])

    def test_weight_update_rejects_bad_likelihoods(self):
        with self.assertRaises(EngineError) as ctx:
            update_belief(self.belief, {'unknown': 1.0})
        self.assertEqual(ctx.exception.code, 'INVALID_PARTICLE')
        bad = {pid: -1.0 for pid in self.belief.ids()}
        with self.assertRaises(EngineError) as ctx:
            update_belief(self.belief, bad)
        self.assertEqual(ctx.exception.code, 'INVALID_PARTICLE')

    def test_resample_is_equal_weighted_and_records_ids(self):
        update_belief(self.belief, self.skewed(), make_config())
        resampled = resample_belief(self.belief, make_config(), seed=3)
        self.assertEqual(resampled.generation, self.belief.generation + 1)
        self.assertEqual(len(resampled.particles), 8)
        self.assertTrue(uniformly_weighted(resampled))
        self.assertAlmostEqual(resampled.ess, 8.0)
        self.assertTrue(all(particle['particleId'].startswith('g1')
                            for particle in resampled.particles))
        record = resampled.diagnostics['lastResample']
        self.assertEqual(len(record['sourceIds']), 8)
        self.assertEqual(record['newIds'], resampled.ids())
        self.assertNotEqual(resampled.ids(), self.belief.ids())

    def test_maybe_resample_only_when_threshold_crossed(self):
        untouched = maybe_resample(self.belief, make_config(), seed=3)
        self.assertIs(untouched, self.belief)
        self.assertIsNone(untouched.diagnostics['lastResample'])

        update_belief(self.belief, self.skewed(), make_config())
        resampled = maybe_resample(self.belief, make_config(), seed=3)
        self.assertIsNot(resampled, self.belief)
        self.assertEqual(resampled.generation, 1)

    def test_resampling_is_deterministic_for_same_seed(self):
        first = sample_belief(self.world, 'P1', make_config(), seed=9, count=8)
        second = sample_belief(self.world, 'P1', make_config(), seed=9, count=8)
        update_belief(first, self.skewed(), make_config())
        update_belief(second, self.skewed(), make_config())
        first_resampled = resample_belief(first, make_config(), seed=3)
        second_resampled = resample_belief(second, make_config(), seed=3)
        self.assertEqual(first_resampled.diagnostics['lastResample']['sourceIds'],
                         second_resampled.diagnostics['lastResample']['sourceIds'])
        self.assertEqual(first_resampled.hash(), second_resampled.hash())


if __name__ == '__main__':
    unittest.main()
