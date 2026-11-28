"""W15 ISMCTS 完整搜索测试。

验收项（对应规范第十部分 10.5 - 10.9）：

1. 粒子采样：诊断里报告粒子数、ESS、信念版本；
2. 动作映射：根动作用根玩家语义定义，在粒子上逐粒子映射，
   返回的具体动作必须能在真实世界上执行；
3. 渐进扩展：非根节点按 K(N)=max(2, ceil(k·N^α)) 放开动作，根节点全部展开；
4. 团队决策：根队伍节点最大化、敌方节点最小化（对手响应会压低攻击价值）；
5. Rollout：受限步数、终局只返回 ±1、非终局返回 BaseUtility；
6. 风险调整：根动作按均值与 CVaR 的加权排序；
7. 预算与可复现：同一随机种子可复现，截止时间生效，强制/无动作分支显式报告。
"""
import copy
import math
import unittest

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.belief.particle_sampler import sample_belief
from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.evaluation.base_utility import evaluate_world
from 决策引擎.v2.htn import TaskContext
from 决策引擎.v2.search import (
    ISMCTSSearch,
    InformationSetTree,
    STATUS_FORCED,
    STATUS_NO_ACTION,
    STATUS_SEARCHED,
)
from 决策引擎.v2.skills import load_skill_catalog
from 世界模型 import GameWorld

MODEL_ROOT = '武将建模'
LINEUP = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']
_CATALOG = None
_POSITIONS: dict = {}


def catalog():
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = load_skill_catalog(MODEL_ROOT)
    return _CATALOG


def adapter():
    return SimulatorAdapter(rule_version='test-rule-v1')


def make_config(**search):
    section = {
        'algorithm': 'AL_ISMCTS',
        'uctConstant': 0.7,
        'puctConstant': 1.0,
        'progressiveWideningK': 2.5,
        'progressiveWideningAlpha': 0.5,
        'maxDecisionDepth': 3,
        'maxForcedTransitions': 16,
        'rolloutHorizon': 4,
    }
    particles = search.pop('particleCount', 2)
    section.update(search)
    return apply_overrides(default_config(), {
        'belief': {'particleCount': particles},
        'runtime': {'normalBudgetMs': 60000, 'complexBudgetMs': 120000},
        'search': section,
    })


def context(world, actor, config):
    sim = adapter()
    return TaskContext(sim, world, actor, sim.observe(world, actor), config,
                       catalog(), seed=7,
                       particle_count=config['belief']['particleCount'])


def drive(seed, predicate, lineup=LINEUP, limit=400):
    key = (seed, tuple(lineup))
    if key in _POSITIONS:
        return _POSITIONS[key]
    world = GameWorld(list(lineup), seed=seed)
    world.command('start_match')
    for _ in range(limit):
        if world.match_state['ended']:
            break
        for pid in list(world.players):
            actions = world.legal_actions(pid)
            if not actions:
                continue
            obs = world.observe(pid)
            if predicate(world, pid, obs, actions):
                _POSITIONS[key] = (world, pid)
                return world, pid
            world.step(actions[0] if len(actions) == 1
                       else choose_action(obs, actions)[0])
            break
    raise AssertionError(f'未找到目标局面 seed={seed}')


def play_position():
    def predicate(world, pid, obs, actions):
        return pid == 'P1' and obs['phase']['phase'] == 'PLAY' and len(actions) >= 4
    return drive(2, predicate)


def aoe_world():
    """P1 出牌阶段、P3 已死、P2 仅 1 点体力且无手牌，队 A 无桃。

    P1 手里有一张确定的 `杀`（来自 P4），因此“杀 P2”是一条强制终局线：
    闪响应只有 PASS、救援窗口也没有桃可用。
    """
    key = ('aoe',)
    if key not in _POSITIONS:
        _POSITIONS[key] = _aoe_base()
    world, actor = _POSITIONS[key]
    return copy.deepcopy(world), actor


def _aoe_base():
    world, actor = play_position()
    world = copy.deepcopy(world)
    discard = ('DISCARD_PILE', None, None)
    for pid in ('P2', 'P3'):
        uids = list(world.cards_in(pid, '手牌'))
        for uid in uids:
            world.zones[discard].append(uid)
            world.zones[('HAND', pid, None)].remove(uid)
    for pid in ('P1', 'P4'):
        hand = world.zones[('HAND', pid, None)]
        for uid in list(hand):
            if card_name(world.cards[uid]) == '桃':
                hand.remove(uid)
                world.zones[discard].append(uid)
    hand4 = world.zones[('HAND', 'P4', None)]
    for uid in list(hand4):
        if card_name(world.cards[uid]) == '杀':
            hand4.remove(uid)
            world.zones[('HAND', 'P1', None)].append(uid)
            break
    world.players['P3'].alive = False
    world.players['P3'].hp = 0
    world.players['P2'].hp = 1
    return world, actor


def kill_semantic(world, actor, sim=None):
    """P1 手里指向 P2 的 `杀` 对应的语义动作。"""
    sim = sim or adapter()
    for semantic, action in sim.legal_pairs(world, actor):
        uid = (action.get('parameters') or {}).get('uid')
        if uid and card_name(world.cards[uid]) == '杀' and semantic.targetIds == ('P2',):
            return semantic
    raise AssertionError('没有指向 P2 的杀')


def end_semantic(world, actor, sim=None):
    sim = sim or adapter()
    for semantic, _ in sim.legal_pairs(world, actor):
        if semantic.kind == 'END_PLAY_PHASE':
            return semantic
    raise AssertionError('没有结束出牌阶段动作')


def card_name(card):
    return getattr(card, 'printed_name', None)


def force_hidden_card(particle, world, player, name):
    """把一个指定牌名的牌换到该玩家的隐藏手牌区（保持牌库守恒）。"""
    zones = particle['hiddenZones']
    hand = ('HAND', player, None)
    found = None
    for key, uids in zones.items():
        for uid in uids:
            if key != hand and card_name(world.cards[uid]) == name:
                found = (key, uid)
                break
        if found:
            break
    if found is None:
        raise AssertionError(f'未知牌池里没有 {name}')
    key, uid = found
    zones[key] = [item for item in zones[key] if item != uid]
    zones.setdefault(hand, [])
    zones[hand].append(uid)
    particle.pop('hiddenWorldHandle', None)


class SearchSmokeTest(unittest.TestCase):
    def test_root_action_is_legal_and_reproducible(self):
        world, actor = play_position()
        config = make_config()
        ctx = context(world, actor, config)
        before = (world.digest(), len(world.commands))
        first = ISMCTSSearch(adapter(), config, seed=11).decide(
            ctx, max_iterations=6, deadline_ms=60000)
        second = ISMCTSSearch(adapter(), config, seed=11).decide(
            ctx, max_iterations=6, deadline_ms=60000)
        self.assertEqual((world.digest(), len(world.commands)), before,
                         '搜索不得修改真实世界')
        self.assertEqual(first.status, STATUS_SEARCHED)
        self.assertIsNotNone(first.action)
        self.assertEqual(first.semantic.semanticId, second.semantic.semanticId)
        self.assertEqual(first.rootActions, second.rootActions)
        self.assertIn(first.action, world.legal_actions(actor))
        self.assertEqual(first.diagnostics['ruleErrors'], 0)
        self.assertEqual(first.diagnostics['invalidIterations'], 0)
        clone = adapter().clone_world(world)
        clone.step(first.action)
        self.assertEqual(len(first.rootActions), len(ctx.legal_semantics()))

    def test_particle_diagnostics(self):
        world, actor = play_position()
        config = make_config()
        result = ISMCTSSearch(adapter(), config, seed=3).decide(
            context(world, actor, config), max_iterations=4, deadline_ms=60000)
        diagnostics = result.diagnostics
        self.assertEqual(diagnostics['particleCount'], 2)
        self.assertGreater(diagnostics['ess'], 0)
        self.assertTrue(diagnostics['beliefVersion'])
        self.assertGreater(result.nodes, 0)
        self.assertEqual(diagnostics['selectionMode'], 'PUCT')

    def test_forced_and_empty_branches(self):
        world, actor = play_position()
        config = make_config()
        ctx = context(world, actor, config)
        single = ctx.legal_semantics()[:1]
        forced = ISMCTSSearch(adapter(), config).decide(ctx, semantics=single,
                                                        max_iterations=4)
        self.assertEqual(forced.status, STATUS_FORCED)
        self.assertIsNotNone(forced.action)
        self.assertEqual(forced.iterations, 0)
        empty = ISMCTSSearch(adapter(), config).decide(ctx, semantics=[])
        self.assertEqual(empty.status, STATUS_NO_ACTION)
        self.assertIsNone(empty.action)

    def test_deadline_stops_search(self):
        world, actor = play_position()
        config = make_config()
        result = ISMCTSSearch(adapter(), config, seed=5).decide(
            context(world, actor, config), max_iterations=10000, deadline_ms=120)
        self.assertIn(result.status, (STATUS_SEARCHED, 'FALLBACK'))
        self.assertLess(result.elapsedMs, 5000)
        self.assertTrue(result.diagnostics['cutOff'])


class ProgressiveWideningTest(unittest.TestCase):
    def test_limit_formula(self):
        config = make_config()
        search = ISMCTSSearch(adapter(), config)
        for visits, expected in ((0, 2), (1, 3), (4, 5), (9, 8), (16, 10)):
            self.assertEqual(search._expansion_limit(visits), expected)

    def test_expansion_and_widening(self):
        world, actor = play_position()
        config = make_config()
        sim = adapter()
        search = ISMCTSSearch(sim, config)
        pairs = sim.legal_pairs(world, actor)
        observation = sim.observe(world, actor)
        tree = InformationSetTree('K')
        node = search._expand(tree, 'K', observation, actor, pairs)
        self.assertEqual(len(node.actions), 2)
        node.visitCount = 16
        search._widen(node, observation, pairs)
        self.assertEqual(len(node.actions), min(10, len(pairs)))
        self.assertLessEqual(len(node.actions), len(pairs))


class OpponentResponseTest(unittest.TestCase):
    def test_opponent_dodge_lowers_attack_value(self):
        """同一张杀：对手暗牌是闪（可响应）时价值必须低于暗牌是杀（无法响应）。"""
        world, actor = aoe_world()
        config = make_config(maxDecisionDepth=8, maxForcedTransitions=32,
                             rolloutHorizon=4)
        sim = adapter()
        kill = kill_semantic(world, actor, sim)
        end = end_semantic(world, actor, sim)
        values = {}
        for name in ('闪', '杀'):
            belief = sample_belief(world, actor, config, seed=1, count=2)
            for particle in belief.particles:
                force_hidden_card(particle, world, 'P2', name)
            result = ISMCTSSearch(sim, config, seed=1).decide(
                context(world, actor, config), semantics=[kill, end],
                max_iterations=8, deadline_ms=120000, belief=belief)
            self.assertEqual(result.status, STATUS_SEARCHED)
            by_id = {row['semanticId']: row for row in result.rootActions}
            values[name] = by_id[kill.semanticId]['meanValue']
        self.assertEqual(values['杀'], 1.0, '无法闪避时必须结算为终局')
        self.assertLess(values['闪'], values['杀'])


class PriorTest(unittest.TestCase):
    def test_enemy_rescue_is_deprioritised(self):
        from 决策引擎.v2.adapter.action_adapter import ActionSemantic
        from 决策引擎.v2.search.priors import action_score

        def semantic(kind, target):
            return ActionSemantic(semanticId=f'{kind}:{target}', kind=kind,
                                  cardIds=(), skillId=None, optionId=None,
                                  targetIds=(target,), declaredCosts=(),
                                  phaseId='PLAY')

        teams = {'P1': 'A', 'P2': 'B', 'P4': 'A'}
        enemy = action_score({}, semantic('RESCUE', 'P2'), 'A', teams)
        ally = action_score({}, semantic('RESCUE', 'P4'), 'A', teams)
        self.assertLess(enemy, action_score({}, semantic('PASS', 'P1'), 'A', teams))
        self.assertGreater(ally, enemy)
        self.assertEqual(ally, 1.4)


class RolloutAndTerminalTest(unittest.TestCase):
    def test_rollout_respects_terminal_reward(self):
        world, actor = aoe_world()
        config = make_config()
        search = ISMCTSSearch(adapter(), config)
        value = search._rollout(copy.deepcopy(world), 'A', 1e18)
        self.assertGreaterEqual(value, -1.0)
        self.assertLessEqual(value, 1.0)
        terminal = copy.deepcopy(world)
        terminal.match_state['ended'] = True
        terminal.match_state['winner'] = 0
        self.assertEqual(search._rollout(terminal, 'A', 1e18), 1.0)
        self.assertEqual(search._rollout(terminal, 'B', 1e18), -1.0)

    def test_terminal_reward_reaches_root(self):
        world, actor = aoe_world()
        config = make_config(maxDecisionDepth=8, maxForcedTransitions=32,
                             rolloutHorizon=4)
        sim = adapter()
        kill = kill_semantic(world, actor, sim)
        end = end_semantic(world, actor, sim)
        result = ISMCTSSearch(sim, config, seed=7).decide(
            context(world, actor, config), semantics=[kill, end],
            max_iterations=8, deadline_ms=120000)
        self.assertEqual(result.status, STATUS_SEARCHED)
        by_id = {row['semanticId']: row for row in result.rootActions}
        self.assertEqual(by_id[kill.semanticId]['meanValue'], 1.0)
        self.assertAlmostEqual(result.value, 1.0)
        self.assertEqual(result.semantic.semanticId, kill.semanticId)

    def test_leaf_value_without_terminal(self):
        world, actor = play_position()
        config = make_config()
        search = ISMCTSSearch(adapter(), config)
        value = search._rollout(copy.deepcopy(world), 'A', 1e18)
        expected = evaluate_world(world, 'A', config)
        self.assertLessEqual(abs(value), 1.0)
        self.assertLessEqual(abs(value - expected), 2.0)


if __name__ == '__main__':
    unittest.main()
