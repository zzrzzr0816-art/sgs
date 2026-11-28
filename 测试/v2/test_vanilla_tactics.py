"""素将战术基础设施：C1 / C5 接口测试（固定局面）。"""
from __future__ import annotations

import unittest

from 决策引擎.v2.vanilla_test.tactics import c1_response, c5_aoe
from 决策引擎.v2.vanilla_test.tactics.belief import BeliefState
from 决策引擎.v2.vanilla_test.tactics.branches import (
    AlwaysTakeDamage, Branch, ResponsePolicy, lethal_route_exists)


def _belief(particles: list[dict]) -> BeliefState:
    return BeliefState.from_spec(particles, {'P2': 3, 'P3': 2, 'P4': 1})


def _split_belief(holders: int, total: int = 4, seat: str = 'P2',
                  card: str = '闪', hand: int = 1) -> BeliefState:
    particles = []
    for index in range(total):
        hands = {seat: {card: hand} if index < holders else {}}
        particles.append({'id': f'p{index}', 'weight': 1 / total,
                          'hands': hands})
    return _belief(particles)


class BranchDataTests(unittest.TestCase):
    def test_json_round_trip_keeps_particles(self):
        belief = _split_belief(2)
        branch = c1_response.branches(
            'P1', 'P2', '闪', 1, 4, 1, 'enemy', belief)[0]
        restored = Branch.from_dict(branch.to_dict())
        self.assertEqual(restored.branch_id, branch.branch_id)
        self.assertEqual(restored.particles, branch.particles)
        self.assertEqual(restored.options, branch.options)
        self.assertEqual(restored.weight, branch.weight)

    def test_particles_preserved_after_merge(self):
        belief = _split_belief(2)
        branch = next(item for item in c1_response.branches(
            'P1', 'P2', '闪', 1, 4, 1, 'enemy', belief)
            if item.branch_id.endswith('respond'))
        self.assertEqual(len(branch.particles), 2)
        self.assertAlmostEqual(sum(weight for _, weight in branch.particles),
                               0.5)


class C1Tests(unittest.TestCase):
    def test_no_response_card_single_branch(self):
        belief = _split_belief(0)
        result = c1_response.branches('P1', 'P2', '闪', 1, 4, 0, 'enemy',
                                      belief)
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0].options[0].available)
        self.assertAlmostEqual(result[0].weight, 1.0)
        self.assertEqual(result[0].options[0].damage, 1)
        self.assertEqual(result[0].enemy_damage, 1)

    def test_half_particles_split_two_branches(self):
        belief = _split_belief(2)
        result = c1_response.branches('P1', 'P2', '闪', 1, 4, 2, 'enemy',
                                      belief)
        self.assertEqual(len(result), 2)
        weights = sorted(item.weight for item in result)
        self.assertAlmostEqual(weights[0], 0.5)
        self.assertAlmostEqual(weights[1], 0.5)
        self.assertAlmostEqual(sum(item.weight for item in result), 1.0)
        consumed = sum(item.enemy_resources_consumed.get('闪', 0)
                       for item in result)
        self.assertEqual(consumed, 1)

    def test_consumption_updates_belief_for_next_attack(self):
        belief = _split_belief(2)
        result = c1_response.branches('P1', 'P2', '闪', 1, 4, 2, 'enemy',
                                      belief)
        respond = next(item for item in result
                       if item.branch_id.endswith('respond'))
        updated = c1_response.apply_branch(belief, respond)
        self.assertAlmostEqual(updated.availability('P2', '闪'), 0.0)
        second = c1_response.branches('P1', 'P2', '闪', 1, 4, 1, 'enemy',
                                      updated)
        self.assertEqual(len(second), 1)
        self.assertFalse(second[0].options[0].available)

    def test_killable_requires_legal_lethal_action(self):
        self.assertFalse(lethal_route_exists(1, []))
        self.assertFalse(lethal_route_exists(2, [1]))
        self.assertTrue(lethal_route_exists(1, [1]))
        belief = _split_belief(0, hand=0)
        branch = c1_response.branches(
            'P1', 'P2', '闪', 1, 1, 0, 'enemy', belief,
            remaining_damage_options=[])[0]
        self.assertFalse(branch.next_context['killable'])
        self.assertTrue(branch.next_context['dead'])
        branch = c1_response.branches(
            'P1', 'P2', '闪', 1, 2, 0, 'enemy', belief,
            remaining_damage_options=[1])[0]
        self.assertTrue(branch.next_context['killable'])
        self.assertFalse(branch.next_context['dead'])
        branch = c1_response.branches(
            'P1', 'P2', '闪', 1, 2, 0, 'enemy', belief,
            remaining_damage_options=[])[0]
        self.assertFalse(branch.next_context['killable'])

    def test_policy_can_be_replaced(self):
        belief = _split_belief(4)
        result = c1_response.branches('P1', 'P2', '闪', 1, 4, 1, 'enemy',
                                      belief, policy=AlwaysTakeDamage())
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0].options[0].will_respond)
        self.assertEqual(result[0].enemy_damage, 1)

    def test_friendly_target_damage_counted_separately(self):
        belief = _split_belief(0)
        branch = c1_response.branches('P1', 'P3', '闪', 1, 4, 0, 'ally',
                                      belief)[0]
        self.assertEqual(branch.ally_damage, 1)
        self.assertEqual(branch.enemy_damage, 0)


class C5Tests(unittest.TestCase):
    def _targets(self):
        return ['P2', 'P3', 'P4'], {'P1': 0, 'P2': 4, 'P3': 4, 'P4': 4}, {
            'P2': 1, 'P3': 0, 'P4': 1}, {'P2': 'enemy', 'P3': 'ally',
                                         'P4': 'enemy'}

    def test_both_enemies_dodge(self):
        belief = _belief([{'id': 'p0', 'weight': 1, 'hands': {
            'P2': {'闪': 1}, 'P4': {'闪': 1}}}])
        targets, hp, hand, side = self._targets()
        result = c5_aoe.branches('P1', '万箭齐发', targets, 1, hp, hand, side,
                                 belief)
        self.assertEqual(len(result), 1)
        branch = result[0]
        self.assertEqual(branch.enemy_damage, 0)
        self.assertEqual(branch.ally_damage, 1)
        self.assertEqual(branch.enemy_resources_consumed.get('闪'), 2)

    def test_ally_only_dodges(self):
        belief = _belief([{'id': 'p0', 'weight': 1, 'hands': {
            'P3': {'闪': 1}}}])
        targets, hp, hand, side = self._targets()
        result = c5_aoe.branches('P1', '万箭齐发', targets, 1, hp, hand, side,
                                 belief)
        branch = result[0]
        self.assertEqual(branch.enemy_damage, 2)
        self.assertEqual(branch.ally_damage, 0)
        self.assertEqual(branch.ally_resources_consumed.get('闪'), 1)

    def test_joint_branches_not_independent_products(self):
        belief = _belief([
            {'id': 'p0', 'weight': 0.5, 'hands': {'P2': {'闪': 1}}},
            {'id': 'p1', 'weight': 0.5, 'hands': {}}])
        targets, hp, hand, side = self._targets()
        result = c5_aoe.branches('P1', '万箭齐发', targets, 1, hp, hand, side,
                                 belief)
        self.assertEqual(len(result), 2)
        damages = sorted(item.enemy_damage for item in result)
        self.assertEqual(damages, [1, 2])
        self.assertAlmostEqual(sum(item.weight for item in result), 1.0)

    def test_ally_damage_never_folded_into_enemy_damage(self):
        belief = _belief([{'id': 'p0', 'weight': 1, 'hands': {}}])
        targets, hp, hand, side = self._targets()
        branch = c5_aoe.branches('P1', '南蛮入侵', targets, 1, hp, hand, side,
                                 belief)[0]
        self.assertEqual(branch.enemy_damage, 2)
        self.assertEqual(branch.ally_damage, 1)

    def test_card_conservation_after_consumption(self):
        belief = _belief([
            {'id': 'p0', 'weight': 0.5,
             'hands': {'P2': {'闪': 1}, 'P4': {'杀': 1}}},
            {'id': 'p1', 'weight': 0.5, 'hands': {'P3': {'闪': 1}}}])
        before = belief.total_cards()
        targets, hp, hand, side = self._targets()
        branches = c5_aoe.branches('P1', '万箭齐发', targets, 1, hp, hand,
                                   side, belief)
        consumed = sum(
            item.weight * (sum(item.enemy_resources_consumed.values())
                           + sum(item.ally_resources_consumed.values()))
            for item in branches)
        after = sum(c1_response.apply_branch(belief, item).total_cards()
                    for item in branches)
        self.assertAlmostEqual(before - after, consumed)


if __name__ == '__main__':
    unittest.main()
