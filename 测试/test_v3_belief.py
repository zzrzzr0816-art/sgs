import copy
import unittest

from 脚本.benchmark_world_models import base, give
from 决策引擎.v3.belief import sample_worlds, _choice_probability


def allocation(world):
    return {key: list(cards) for key, cards in world.zones.items()
            if key[0] in ('DRAW_PILE', 'HAND')}


class PublicBeliefTests(unittest.TestCase):
    def make_world(self):
        world = base()
        give(world, '杀', 'P1')
        give(world, '闪', 'P2')
        give(world, '桃', 'P2')
        give(world, '杀', 'P3')
        return world

    def test_conservation_and_observation_preserved(self):
        world = self.make_world()
        before = world.digest()
        samples, summary = sample_worlds(world, 'P1', 12, seed=19)
        self.assertEqual(world.digest(), before)
        original_obs = world.observe('P1')
        for sample in samples:
            cards = [uid for zone in sample.zones.values() for uid in zone]
            self.assertEqual(len(cards), len(set(cards)))
            self.assertEqual(set(cards), set(world.cards))
            self.assertEqual(sample.observe('P1'), original_obs)
        self.assertEqual(summary['physical_card_ledger']['total'], len(world.cards))
        self.assertNotIn('hand', original_obs['players']['P2'])

    def test_hidden_permutation_does_not_change_sampling(self):
        world = self.make_world()
        variant = copy.deepcopy(world)
        hand = variant.zones[('HAND', 'P2', None)]
        deck = variant.zones[('DRAW_PILE', None, None)]
        hand[0], deck[0] = deck[0], hand[0]
        self.assertNotEqual(world.digest(), variant.digest())
        self.assertEqual(world.observe('P1'), variant.observe('P1'))
        first, first_report = sample_worlds(world, 'P1', 8, seed=4)
        second, second_report = sample_worlds(variant, 'P1', 8, seed=4)
        self.assertEqual(first_report, second_report)
        self.assertEqual([allocation(x) for x in first], [allocation(x) for x in second])

    def test_response_has_separate_possession_and_decision_probabilities(self):
        world = self.make_world()
        _, summary = sample_worlds(world, 'P1', 8)
        p2 = summary['players']['P2']
        has = p2['physical_response_probability']['闪']
        use = p2['use_given_physical_probability']['闪']
        response = p2['response_probability']['闪']
        self.assertGreater(has, 0)
        self.assertLess(has, 1)
        self.assertAlmostEqual(response, has * use, places=4)
        self.assertLess(_choice_probability(0, 4, .5), _choice_probability(0, 0, .5))
        self.assertGreater(_choice_probability(4, 0, .5), _choice_probability(0, 0, .5))

    def test_actual_pass_is_soft_evidence(self):
        world = base()
        attack = give(world, '杀')
        give(world, '闪', 'P2')
        action = next(a for a in world.legal_actions('P1')
                      if a['type'] == 'USE_CARD' and a['parameters'].get('uid') == attack
                      and a['parameters'].get('targets') == ['P2'])
        world.step(action)
        world.step(next(a for a in world.legal_actions('P2') if a['type'] == 'PASS'))
        _, summary = sample_worlds(world, 'P1', 4)
        p2 = summary['players']['P2']
        self.assertEqual(p2['response_evidence']['闪']['passes'], 1)
        self.assertGreater(p2['physical_response_probability']['闪'], 0)
        self.assertLess(p2['use_given_physical_probability']['闪'], .75)

    def test_invalid_card_ledger_is_not_silently_accepted(self):
        world = self.make_world()
        uid = world.zones[('HAND', 'P2', None)][0]
        world.zones[('DRAW_PILE', None, None)].append(uid)
        with self.assertRaisesRegex(ValueError, 'card_conservation'):
            sample_worlds(world, 'P1', 2)


if __name__ == '__main__':
    unittest.main()
