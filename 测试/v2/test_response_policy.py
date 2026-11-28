"""响应窗口的行为回归：闪要能挡住杀，桃不能空放。

评价权重曾让“手牌”比“1 点体力”更值钱，导致引擎面对杀一律 PASS。这里用
最小局面锁定修正后的行为，避免权重或评价特征回退时再次出现“从不闪避”。
"""
import unittest

from 世界模型 import GameWorld

from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.core.config import default_config
from 决策引擎.v2.runtime.decision_engine import MinimalDecisionEngine


def _card(world, name, player='P1'):
    uid = next(uid for uid, card in world.cards.items()
               if card.printed_name == name and world.locate(uid)[0] == 'DRAW_PILE')
    world.command('move_cards', uids=[uid], zone='HAND', owner=player)
    return uid


def _attack_state(hand):
    world = GameWorld(['标/虎/张飞', '标/主/孙权', '标/虎/赵云', '标/主/曹操'],
                      strict=False)
    world.command('start_match')
    world.command('start_turn', player='P1')
    world.command('start_phase', phase='PLAY')
    for player in world.players:
        world.command('move_cards', uids=list(world.cards_in(player, '手牌')),
                      zone='DRAW_PILE')
    slash = _card(world, '杀')
    for name in hand:
        _card(world, name, 'P2')
    world.command('use_card', player='P1', uid=slash, targets=['P2'])
    return world


class ResponsePolicyTest(unittest.TestCase):
    def setUp(self):
        self.adapter = SimulatorAdapter()
        self.engine = MinimalDecisionEngine(self.adapter, default_config(), seed=1)

    def test_dodge_is_played_when_available(self):
        for hand in (['闪'], ['闪', '杀'], ['闪', '杀', '桃']):
            world = _attack_state(hand)
            action, record = self.engine.decide(world, 'P2')
            self.assertEqual(action['type'], 'RESPOND',
                             msg=f'{hand} -> {action["type"]}')
            self.assertEqual(record['selectedAction']['kind'], 'RESPOND')
            self.assertTrue(record['candidateActions'])

    def test_pass_when_no_dodge(self):
        world = _attack_state(['杀'])
        action, record = self.engine.decide(world, 'P2')
        self.assertEqual(action['type'], 'PASS',
                         msg=str(record['actionValues']))

    def test_own_turn_does_not_waste_peach_when_healthy(self):
        """体力 3/4 与满体力时都不该花掉桃：此时桃作为救援牌的价值更高。"""
        for hp in (4, 3):
            world = GameWorld(['标/主/孙权', '标/虎/张飞', '标/虎/赵云', '标/主/曹操'],
                              strict=False)
            world.command('start_match')
            world.command('start_turn', player='P1')
            world.command('start_phase', phase='PLAY')
            for player in world.players:
                world.command('move_cards', uids=list(world.cards_in(player, '手牌')),
                              zone='DRAW_PILE')
            _card(world, '桃')
            world.players['P1'].hp = hp
            action, _ = self.engine.decide(world, 'P1')
            used = action.get('parameters', {}).get('uid')
            if isinstance(used, str) and used in world.cards:
                self.assertNotEqual(world.cards[used].printed_name, '桃',
                                    msg=f'hp={hp}')

    def test_wounded_actor_heals_with_peach(self):
        """回合内只剩 1 点体力且手里有桃时，必须主动回复，不能长期把桃压在手里。"""
        world = GameWorld(['标/主/孙权', '标/虎/张飞', '标/虎/赵云', '标/主/曹操'],
                          strict=False)
        world.command('start_match')
        world.command('start_turn', player='P1')
        world.command('start_phase', phase='PLAY')
        for player in world.players:
            world.command('move_cards', uids=list(world.cards_in(player, '手牌')),
                          zone='DRAW_PILE')
        _card(world, '桃')
        world.players['P1'].hp = 1
        action, record = self.engine.decide(world, 'P1')
        used = (action.get('parameters') or {}).get('uid')
        self.assertIsInstance(used, str, msg=str(record.get('actionValues')))
        self.assertEqual(world.cards[used].printed_name, '桃')

    def test_dying_teammate_is_rescued(self):
        """P2/P3 同队：P3 被打到 0 血时必须用桃救，不能因为目标已是 0 血而弃救。"""
        world = GameWorld(['标/虎/张飞', '标/主/孙权', '标/虎/赵云', '标/主/曹操'],
                          strict=False)
        world.command('start_match')
        world.command('start_turn', player='P4')
        world.command('start_phase', phase='PLAY')
        for player in world.players:
            world.command('move_cards', uids=list(world.cards_in(player, '手牌')),
                          zone='DRAW_PILE')
        slash = _card(world, '杀', 'P4')
        _card(world, '桃', 'P2')
        world.players['P3'].hp = 1
        world.command('use_card', player='P4', uid=slash, targets=['P3'])
        for _ in range(3):
            actions = self.adapter.raw_actions(world, 'P3')
            if actions and any(item['type'] == 'PASS' for item in actions):
                world.step(next(item for item in actions if item['type'] == 'PASS'))
            if self.adapter.raw_actions(world, 'P2'):
                break
        self.assertEqual(world.players['P3'].hp, 0)
        action, record = self.engine.decide(world, 'P2')
        self.assertEqual(action['type'], 'RESCUE', msg=str(record.get('actionValues')))
        self.assertGreater(record['decisionValue'], 0.0)


if __name__ == '__main__':
    unittest.main()
