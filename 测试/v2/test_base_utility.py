"""W09 BaseUtility 测试：终局、方向、归一化、对称性和配置权重。"""
import copy
import math
import unittest

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.evaluation.base_utility import (
    BASE_UTILITY_SCALE,
    CARD_ROLE_VALUE,
    DEFAULT_ROLE_VALUE,
    evaluate_features,
    evaluate_world,
)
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


def config():
    return default_config()


def draw_card(world):
    pile = world.zones[('DRAW_PILE', None, None)]
    return pile.pop()


class BaseUtilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = play_position()

    def setUp(self):
        self.world = copy.deepcopy(self.base)

    def value(self, root='A'):
        return evaluate_world(self.world, root, config())

    def test_terminal_values(self):
        self.world.match_state['ended'] = True
        self.world.match_state['winner'] = 0
        self.assertEqual(self.value('A'), 1.0)
        self.assertEqual(self.value('B'), -1.0)
        self.world.match_state['winner'] = 1
        self.assertEqual(self.value('A'), -1.0)
        self.assertEqual(self.value('B'), 1.0)
        self.world.match_state['winner'] = None
        self.assertEqual(self.value('A'), 0.0)

    def test_features_are_normalized_and_bounded(self):
        result = evaluate_features(self.world, 'A', config())
        for key, feature in result['features'].items():
            self.assertGreaterEqual(feature, -1.0, msg=key)
            self.assertLessEqual(feature, 1.0, msg=key)
        expected = sum(result['weights'][weight] * result['features'][key]
                       for weight, key in (
                           ('aliveWeight', 'zA'), ('hpWeight', 'zH'),
                           ('cardWeight', 'zC'), ('equipmentWeight', 'zE'),
                           ('initiativeWeight', 'zI'),
                           ('deathThreatWeight', 'zD'),
                           ('resourceWeight', 'zQ')))
        self.assertAlmostEqual(result['weighted'], expected)
        value = evaluate_world(self.world, 'A', config())
        self.assertAlmostEqual(value, BASE_UTILITY_SCALE * math.tanh(2 * expected))
        self.assertLessEqual(abs(value), BASE_UTILITY_SCALE)

    def test_symmetric_for_opposite_root_teams(self):
        self.assertAlmostEqual(self.value('A'), -self.value('B'), places=12)

    def test_losing_hp_lowers_value(self):
        before = self.value()
        self.world.players['P1'].hp -= 1
        self.assertLess(self.value(), before)
        before = self.value()
        self.world.players['P4'].hp -= 1
        self.assertLess(self.value(), before)

    def test_damaging_enemy_raises_value(self):
        before = self.value()
        self.world.players['P2'].hp -= 1
        self.assertGreater(self.value(), before)
        before = self.value()
        self.world.players['P3'].hp -= 1
        self.assertGreater(self.value(), before)

    def test_killing_enemy_raises_value_and_teammate_death_lowers(self):
        before = self.value()
        self.world.players['P2'].alive = False
        self.assertGreater(self.value(), before)

        self.world = copy.deepcopy(self.base)
        before = self.value()
        self.world.players['P4'].alive = False
        self.assertLess(self.value(), before)

    def test_more_cards_and_equipment_raise_value(self):
        before = self.value()
        self.world.zones[('HAND', 'P1', None)].append(draw_card(self.world))
        self.assertGreater(self.value(), before)

        self.world = copy.deepcopy(self.base)
        before = self.value()
        self.world.zones[('EQUIPMENT', 'P1', None)].append(draw_card(self.world))
        self.assertGreater(self.value(), before)

    def test_initiative_follows_actor_team(self):
        self.world.turn_state['actor'] = 'P1'
        root_actor = self.value()
        self.world.turn_state['actor'] = 'P2'
        enemy_actor = self.value()
        self.assertGreater(root_actor, enemy_actor)
        self.world.turn_state['actor'] = None
        neutral = self.value()
        self.assertGreater(root_actor, neutral)
        self.assertLess(enemy_actor, neutral)

    def test_dying_threat_uses_difference_not_product(self):
        self.world.players['P2'].hp = 1
        result = evaluate_features(self.world, 'A', config())
        self.assertGreater(result['features']['zD'], 0.0)
        before = self.value()
        self.world.players['P1'].hp = 1
        self.assertLess(self.value(), before)
        self.assertAlmostEqual(
            evaluate_features(self.world, 'A', config())['features']['zD'], 0.0)

    def test_hand_quality_separates_same_count_different_cards(self):
        world = copy.deepcopy(self.base)
        hand = world.zones[('HAND', 'P1', None)]
        pile = world.zones[('DRAW_PILE', None, None)]

        def role(uid):
            return CARD_ROLE_VALUE.get(world.cards[uid].printed_name,
                                       DEFAULT_ROLE_VALUE)
        peach = next(uid for uid in pile
                     if world.cards[uid].printed_name == '桃')
        junk = min(hand, key=role)
        if role(junk) >= CARD_ROLE_VALUE['桃']:
            self.skipTest('起始手牌已全部为高价值牌')
        before = evaluate_features(world, 'A', config())['features']['zQ']
        before_value = evaluate_world(world, 'A', config())
        # 张数不变，只把一张低价值牌换成桃。
        hand.remove(junk)
        pile.remove(peach)
        hand.append(peach)
        after = evaluate_features(world, 'A', config())['features']['zQ']
        self.assertGreater(after, before)
        self.assertGreater(evaluate_world(world, 'A', config()), before_value)

    def test_swapping_for_worse_cards_lowers_value(self):
        world = copy.deepcopy(self.base)
        hand = world.zones[('HAND', 'P1', None)]
        pile = world.zones[('DRAW_PILE', None, None)]

        def role(uid):
            return CARD_ROLE_VALUE.get(world.cards[uid].printed_name,
                                       DEFAULT_ROLE_VALUE)
        best = max(hand, key=role)
        worst = min(pile, key=role)
        if role(worst) >= role(best):
            self.skipTest('牌堆中没有更低价值的牌')
        before = evaluate_world(world, 'A', config())
        hand.remove(best)
        pile.remove(worst)
        hand.append(worst)
        self.assertLess(evaluate_world(world, 'A', config()), before)

    def test_config_weights_drive_utility(self):
        world = copy.deepcopy(self.base)
        world.players['P2'].alive = False
        default_value = evaluate_world(world, 'A', config())
        no_alive = apply_overrides(config(), {'evaluation': {'aliveWeight': 0.0}})
        reduced = evaluate_world(world, 'A', no_alive)
        self.assertLess(reduced, default_value)
        result = evaluate_features(world, 'A', no_alive)
        self.assertEqual(result['weights']['aliveWeight'], 0.0)


if __name__ == '__main__':
    unittest.main()
