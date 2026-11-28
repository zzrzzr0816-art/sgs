"""W06 最小闭环测试。

验收项（与规范 W06 原文一一对应）：
1. 完整执行一段固定对局；
2. 无非法动作；
3. 相同种子可复现；
4. 不泄漏隐藏信息；
5. 决策日志可写出并按现有世界模型回放。
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.belief.particle_materializer import materialize
from 决策引擎.v2.belief.particle_sampler import (
    knowledge_partition,
    sample_belief,
)
from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.runtime.decision_engine import MinimalDecisionEngine
from 决策引擎.v2.runtime.decision_trace import TRACE_SCHEMA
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


def make_config():
    # 固定迭代上限 + 充足预算，保证相同种子下迭代数确定、结果可复现。
    return apply_overrides(default_config(),
                           {'belief': {'particleCount': 2},
                            'runtime': {'normalBudgetMs': 60000,
                                        'complexBudgetMs': 120000},
                            'search': {'iterationLimit': 4}})


def make_engine(seed=7):
    adapter = SimulatorAdapter(rule_version='test-rule-v1')
    engine = MinimalDecisionEngine(adapter, make_config(), seed=seed, particle_count=2)
    return engine, adapter


def position_with_hidden_card_selection():
    """驱动到“从敌方隐藏手牌中选择一张牌”的固定局面。"""
    world = GameWorld(list(LINEUP), seed=SEED)
    world.command('start_match')
    for _ in range(2000):
        for pid in list(world.players):
            actions = world.legal_actions(pid)
            if not actions:
                continue
            if any(action['type'] == 'SELECT_CARD'
                   and isinstance(action['parameters'].get('uid'), dict)
                   for action in actions):
                return world, pid
            obs = world.observe(pid)
            world.step(actions[0] if len(actions) == 1 else choose_action(obs, actions)[0])
            break
        else:
            break
    raise AssertionError('未到达隐藏手牌选择局面')


class MinimalLoopTests(unittest.TestCase):
    def test_fixed_segment_has_no_illegal_actions(self):
        engine, adapter = make_engine()
        world = play_position()
        result = engine.run_segment(world, max_decisions=20)
        self.assertGreater(result['steps'], 0)
        self.assertEqual(result['illegalActions'], 0)
        self.assertEqual(result['steps'], len(result['records']))
        self.assertEqual(result['revision'], result['replayRevision'])
        self.assertTrue(result['replayEqual'])
        for record in result['records']:
            self.assertIn(record['source'],
                          {'FORCED', 'SEARCH', 'TACTICAL', 'HTN', 'FALLBACK',
                           'DRAFT_SCORE', 'NO_ACTION', 'V2_BASE_UTILITY',
                           'V2_RULE_INVALID', 'PLAY_POLICY', 'SAFE_FIRST_LEGAL',
                           'NONE'})

    def test_same_seed_is_reproducible(self):
        first_engine, _ = make_engine(seed=11)
        first = first_engine.run_segment(play_position(), max_decisions=12)

        second_engine, _ = make_engine(seed=11)
        second = second_engine.run_segment(play_position(), max_decisions=12)

        self.assertEqual(first['steps'], second['steps'])
        self.assertEqual(first['finalDigest'], second['finalDigest'])
        self.assertEqual(first_engine.trace.summary()['selectedActionIds'],
                         second_engine.trace.summary()['selectedActionIds'])
        self.assertEqual([record['selectedSemanticId'] for record in first['records']],
                         [record['selectedSemanticId'] for record in second['records']])

    def test_same_observation_across_hidden_hand_orders_selects_same_semantic(self):
        first_world = play_position()
        second_world = copy.deepcopy(first_world)
        p2 = second_world.zones[('HAND', 'P2', None)]
        p3 = second_world.zones[('HAND', 'P3', None)]
        p2[0], p3[0] = p3[0], p2[0]
        self.assertNotEqual(first_world.digest(), second_world.digest())

        first_engine, first_adapter = make_engine(seed=5)
        second_engine, second_adapter = make_engine(seed=5)
        first_obs = first_adapter.observe(first_world, 'P1')
        second_obs = second_adapter.observe(second_world, 'P1')
        self.assertEqual(first_obs['observationHash'], second_obs['observationHash'])

        _, first_record = first_engine.decide(first_world, 'P1')
        _, second_record = second_engine.decide(second_world, 'P1')
        self.assertEqual(first_record['informationSetHash'],
                         second_record['informationSetHash'])
        self.assertEqual(first_record['legalSemanticIds'], second_record['legalSemanticIds'])
        self.assertEqual(first_record['qValues'], second_record['qValues'])
        self.assertEqual(first_record['selectedSemanticId'],
                         second_record['selectedSemanticId'])
        self.assertEqual(first_record['selectedActionId'], second_record['selectedActionId'])

    def test_trace_contains_no_hidden_enemy_cards(self):
        engine, adapter = make_engine()
        world = play_position()
        # 规范 16：逐条按该条决策行动方的信息集校验“禁止记录不可见的真实暗牌”。
        for _ in range(6):
            if adapter.is_terminal(world):
                break
            acted = False
            for pid in list(world.players):
                if not adapter.raw_actions(world, pid):
                    continue
                hidden = set(knowledge_partition(world, pid)['unknownPool'])
                action, record = engine.decide(world, pid)
                payload = json.dumps(record, ensure_ascii=False)
                for uid in hidden:
                    self.assertNotIn(uid, payload, msg=f'{pid} 的日志包含隐藏牌')
                world.step(action)
                acted = True
                break
            if not acted:
                break
        for record in engine.trace.records:
            self.assertNotIn('hand', record)
            self.assertEqual(len(record['observationHash']), 64)
            self.assertEqual(len(record['informationSetHash']), 64)

    def test_trace_writes_json_and_matches_world_replay(self):
        engine, _ = make_engine()
        world = play_position()
        result = engine.run_segment(world, max_decisions=8)
        with tempfile.TemporaryDirectory() as directory:
            path = engine.trace.write_json(Path(directory) / 'w06_trace.json')
            self.assertTrue(path.exists())
            data = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(data['schemaVersion'], TRACE_SCHEMA)
        self.assertEqual(data['perspective'], 'POLICY_INPUT')
        self.assertEqual(len(data['records']), result['steps'])
        self.assertEqual(data['version']['engineVersion'], 'v2.0')
        self.assertEqual(data['records'][0]['index'], 0)
        replay = world.replay()
        self.assertEqual(replay.digest(), result['replayDigest'])
        self.assertEqual(len(replay.commands), result['revision'])

    def test_hidden_hand_card_reference_stays_semantic_across_particles(self):
        world, actor = position_with_hidden_card_selection()
        engine, adapter = make_engine(seed=5)
        semantics = adapter.legal_actions(world, actor)
        hidden = [item for item in semantics
                  if item.kind == 'SELECT_CARD'
                  and any(card_id.startswith('hidden:') for card_id in item.cardIds)]
        self.assertTrue(hidden)
        self.assertRegex(hidden[0].cardIds[0], r'^hidden:P\d+:\d+$')
        self.assertIsNotNone(adapter.resolve_action(world, actor, hidden[0]))

        belief = sample_belief(world, actor, make_config(), seed=5, count=3)
        self.assertEqual(len(belief.particles), 3)
        observation = adapter.observe(world, actor)
        for particle in belief.particles:
            handle = materialize(adapter, world, observation, particle)
            self.assertIsNotNone(adapter.resolve_action(handle, actor, hidden[0]))

        chosen, record = engine.decide(world, actor)
        self.assertIsNotNone(chosen)
        self.assertGreaterEqual(chosen.get('revision', 0), 0)
        self.assertTrue(any(_action_matches(chosen, action)
                            for action in adapter.raw_actions(world, actor)))


def _action_matches(left, right):
    if left.get('action_id') and right.get('action_id'):
        return left['action_id'] == right['action_id'] and left['type'] == right['type']
    return left == right


if __name__ == '__main__':
    unittest.main()
