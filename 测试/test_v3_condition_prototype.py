import unittest
from 脚本.benchmark_world_models import base, give
from 决策引擎.v3.planner import V3Policy, sample_worlds


class V3PrototypeTests(unittest.TestCase):
    def test_particles_conserve_cards_and_do_not_mutate_world(self):
        world = base()
        give(world, '杀')
        give(world, '闪', 'P2')
        give(world, '桃', 'P2')
        before = world.digest()
        samples, report = sample_worlds(world, 'P1', 8)
        for sample in samples:
            all_cards = [uid for cards in sample.zones.values() for uid in cards]
            self.assertEqual(len(all_cards), len(set(all_cards)))
            self.assertEqual(set(all_cards), set(world.cards))
            self.assertEqual(len(sample.cards_in('P2', '手牌')), 2)
        self.assertEqual(world.digest(), before)
        self.assertEqual(report['evidence'], 'PUBLIC_INFORMATION_ONLY')

    def test_search_returns_legal_action_and_real_routes(self):
        world = base()
        give(world, '杀')
        give(world, '酒')
        before = world.digest()
        actions = world.legal_actions('P1')
        selected, report = V3Policy(samples=2, depth=2).choose(world, 'P1', actions)
        self.assertIn(selected, actions)
        self.assertEqual(world.digest(), before)
        self.assertTrue(report['rankings'])
        self.assertTrue(all(len(row['sample_routes']) == 2 for row in report['rankings']))
        self.assertTrue(any(len(route) > 1 for row in report['rankings'] for route in row['sample_routes']))


    def test_report_does_not_expose_hidden_entity_ids(self):
        import json
        world = base()
        give(world, '无中生有')
        give(world, '杀')
        give(world, '闪', 'P2')
        observation = world.observe('P1')
        visible = {c['uid'] for p in observation['players'].values()
                   for area in ('hand', 'equipment', 'judge') for c in p.get(area, [])}
        visible.update(c['uid'] for c in observation['discard_pile'])
        _, report = V3Policy(samples=2, depth=2, beam=4).choose(world, 'P1', world.legal_actions('P1'))
        text = json.dumps(report, ensure_ascii=False)
        for uid in set(world.cards) - visible:
            self.assertNotIn(uid, text)


    def test_does_not_cancel_own_draw_trick(self):
        world = base()
        trick = give(world, '无中生有')
        give(world, '无懈可击')
        action = next(a for a in world.legal_actions('P1')
                      if a['parameters'].get('uid') == trick)
        world.step(action)
        choices = world.legal_actions('P1')
        selected, _ = V3Policy().choose(world, 'P1', choices)
        self.assertEqual(selected['type'], 'PASS')

    def test_root_decision_does_not_depend_on_actual_hidden_allocation(self):
        from copy import deepcopy
        world = base()
        give(world, '杀')
        give(world, '闪', 'P2')
        give(world, '桃', 'P3')
        other = deepcopy(world)
        a = other.zones[('HAND', 'P2', None)]
        b = other.zones[('HAND', 'P3', None)]
        a[0], b[0] = b[0], a[0]
        first, _ = V3Policy(samples=2, depth=2).choose(world, 'P1', world.legal_actions('P1'))
        second, _ = V3Policy(samples=2, depth=2).choose(other, 'P1', other.legal_actions('P1'))
        self.assertEqual(first, second)

    def test_rescue_teammate_but_not_enemy(self):
        for target, expected in [('P2', 'PASS'), ('P4', 'RESCUE')]:
            world = base()
            give(world, '桃', 'P1')
            world.command('lose_hp', target=target, amount=4)
            action, _ = V3Policy().choose(world, 'P1', world.legal_actions('P1'))
            self.assertEqual(action['type'], expected)

    def test_structured_goal_changes_search_candidates(self):
        from unittest.mock import patch
        from 决策引擎.v3.conditions import Goal
        from 决策引擎.v3.planner import shortlist
        world = base()
        draw = give(world, '无中生有')
        attack = give(world, '杀')
        actions = world.legal_actions('P1')
        with patch('决策引擎.v3.planner.strategic_goals',
                   return_value=[(Goal('HP', 'P2', 'LE', 3), 30)]):
            damage_candidates = shortlist(world, 'P1', actions, 2)
        with patch('决策引擎.v3.planner.strategic_goals',
                   return_value=[(Goal('HAND_COUNT', 'P1', 'GE', 3), 30)]):
            draw_candidates = shortlist(world, 'P1', actions, 2)
        self.assertEqual(damage_candidates[0]['parameters'].get('uid'), attack)
        self.assertEqual(draw_candidates[0]['parameters'].get('uid'), draw)


if __name__ == '__main__':
    unittest.main()
