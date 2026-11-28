"""W08 隐藏信息污点测试。

同一 Observation 下，把敌方真实暗牌与摸牌堆内容换成任意其他合法排列，
根决策必须完全一致；同时确认任何隐藏牌 ID 都不会进入策略输入或决策日志。
"""
import copy
import json
import random
import unittest

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.belief.particle_sampler import (
    apply_hidden_zones,
    knowledge_partition,
    validate_conservation,
)
from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.core.hash import information_set_hash
from 决策引擎.v2.core.rng import zone_sort_key
from 决策引擎.v2.runtime.decision_engine import MinimalDecisionEngine
from 世界模型 import GameWorld

LINEUP = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']
SEED = 17


def make_config(particles=4):
    # 固定迭代上限 + 充足预算：迭代次数只由种子与局面决定，
    # 避免墙钟 deadline 在不同变体间截断出不同的迭代数（规范 16 可复现性）。
    return apply_overrides(default_config(), {
        'belief': {'particleCount': particles},
        'runtime': {'normalBudgetMs': 60000, 'complexBudgetMs': 120000},
        'search': {'iterationLimit': 4},
    })


def hidden_variant(world, actor, variant_seed):
    """保持公开信息不变，重排全部未知牌（敌方手牌 / 摸牌堆 / 其他隐藏区）。"""
    partition = knowledge_partition(world, actor)
    pool = list(partition['unknownPool'])
    random.Random(variant_seed).shuffle(pool)
    hidden = {}
    offset = 0
    for key in sorted(partition['hiddenCounts'], key=zone_sort_key):
        size = partition['hiddenCounts'][key]
        hidden[key] = pool[offset:offset + size]
        offset += size
    variant = copy.deepcopy(world)
    apply_hidden_zones(variant, hidden)
    validate_conservation(variant)
    return variant


def drive(world, predicate, limit=600):
    for _ in range(limit):
        for pid in list(world.players):
            actions = world.legal_actions(pid)
            if not actions:
                continue
            if predicate(world, pid, actions):
                return world, pid
            obs = world.observe(pid)
            world.step(actions[0] if len(actions) == 1 else choose_action(obs, actions)[0])
            break
        else:
            return None, None
    return None, None


def play_position(seed=SEED):
    world = GameWorld(list(LINEUP), seed=seed)
    world.command('start_match')
    world, _ = drive(world, lambda w, pid, acts: (
        pid == 'P1' and w.observe(pid)['phase']['phase'] == 'PLAY'
        and any(a['type'] == 'END_PLAY_PHASE' for a in acts)))
    if world is None:
        raise AssertionError('未到达 P1 出牌阶段')
    return world, 'P1'


def response_position(seed=SEED):
    world = GameWorld(list(LINEUP), seed=seed)
    world.command('start_match')
    world, pid = drive(world, lambda w, pid, acts: pid != w.turn_state.get('actor'))
    if world is None:
        raise AssertionError('未找到响应或技能选择局面')
    return world, pid


class HiddenInformationTaintTests(unittest.TestCase):
    def setUp(self):
        self.adapter = SimulatorAdapter(rule_version='test-rule-v1')

    def _decide(self, world, actor, seed):
        engine = MinimalDecisionEngine(self.adapter, make_config(),
                                       seed=seed, particle_count=3)
        _, record = engine.decide(world, actor)
        return {key: record[key] for key in
                ('legalSemanticIds', 'selectedSemanticId', 'qValues')}

    def _assert_decision_invariant(self, world, actor, variants, seeds=(1, 2)):
        base_observation = self.adapter.observe(world, actor)
        base_raw = self.adapter.raw_observation(world, actor)
        base_semantics = self.adapter.root_semantic_ids(world, actor)
        base_records = {seed: self._decide(world, actor, seed) for seed in seeds}
        for variant in variants:
            observation = self.adapter.observe(variant, actor)
            self.assertEqual(observation['observationHash'],
                             base_observation['observationHash'])
            self.assertEqual(information_set_hash(self.adapter.raw_observation(variant, actor)),
                             information_set_hash(base_raw))
            self.assertEqual(self.adapter.root_semantic_ids(variant, actor), base_semantics)
            for seed in seeds:
                self.assertEqual(self._decide(variant, actor, seed), base_records[seed])

    def test_play_position_is_invariant_under_hidden_reassignment(self):
        world, actor = play_position()
        variants = [hidden_variant(world, actor, 100 + index) for index in range(4)]
        for variant, seed in zip(variants, range(100, 104)):
            self.assertNotEqual(world.digest(), variant.digest(), msg=f'variant {seed}')
        self._assert_decision_invariant(world, actor, variants)

    def test_response_position_is_invariant_under_hidden_reassignment(self):
        world, actor = response_position()
        variants = [hidden_variant(world, actor, 200 + index) for index in range(3)]
        self._assert_decision_invariant(world, actor, variants)

    def test_draw_pile_order_does_not_change_observation(self):
        world, actor = play_position()
        variant = copy.deepcopy(world)
        pile = list(variant.zones[('DRAW_PILE', None, None)])
        variant.zones[('DRAW_PILE', None, None)] = list(reversed(pile))
        self.assertNotEqual(world.digest(), variant.digest())
        base = self.adapter.observe(world, actor)
        changed = self.adapter.observe(variant, actor)
        self.assertEqual(base['observationHash'], changed['observationHash'])
        self.assertEqual(base['deckConstraints']['drawPileCount'],
                         changed['deckConstraints']['drawPileCount'])

    def test_observation_never_contains_hidden_card_ids(self):
        for world, actor in (play_position(), response_position()):
            partition = knowledge_partition(world, actor)
            hidden_ids = set(partition['unknownPool'])
            self.assertTrue(hidden_ids)
            payload = json.dumps(self.adapter.observe(world, actor), ensure_ascii=False)
            leaked = sorted(uid for uid in hidden_ids if uid in payload)
            self.assertEqual(leaked, [], msg='隐藏牌进入 Observation')

    def test_trace_never_contains_hidden_card_ids(self):
        world, actor = play_position()
        engine = MinimalDecisionEngine(self.adapter, make_config(), seed=4, particle_count=4)
        # 规范 16：禁止记录“当前玩家”不可见的真实暗牌。
        # 日志是逐条决策记录的，因此逐条按该条行动方的信息集校验，
        # 而不是拿整局结束后的隐藏区去比对历史记录。
        for _ in range(6):
            if self.adapter.is_terminal(world):
                break
            acted = False
            for pid in list(world.players):
                if not self.adapter.raw_actions(world, pid):
                    continue
                hidden = set(knowledge_partition(world, pid)['unknownPool'])
                action, record = engine.decide(world, pid)
                payload = json.dumps(record, ensure_ascii=False)
                leaked = sorted(uid for uid in hidden if uid in payload)
                self.assertEqual(leaked, [], msg=f'{pid} 的决策日志包含隐藏牌')
                world.step(action)
                acted = True
                break
            if not acted:
                break

    def test_visible_change_does_change_observation(self):
        world, actor = play_position()
        variant = copy.deepcopy(world)
        own_hand = variant.zones[('HAND', actor, None)]
        pile = variant.zones[('DRAW_PILE', None, None)]
        if not own_hand or not pile:
            self.skipTest('固定局面没有可交换的手牌')
        own_hand[0], pile[0] = pile[0], own_hand[0]
        validate_conservation(variant)
        self.assertNotEqual(self.adapter.observe(world, actor)['observationHash'],
                            self.adapter.observe(variant, actor)['observationHash'])


if __name__ == '__main__':
    unittest.main()
