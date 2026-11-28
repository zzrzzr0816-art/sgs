"""W14 ISMCTS 节点系统测试。

验收项（对应规范第十部分）：

1. 信息集键包含规定的全部字段，且不包含敌方手牌、牌堆顺序；
2. 节点/动作边字段与规范一致，统计量可累加；
3. UCT 公式正确，我方取最大、敌方取最小，探索项方向随阵营翻转；
4. PUCT 公式正确，先验只影响顺序、不删除低先验动作；
5. 反向传播只更新路径上的节点与边，非法路径必须报错；
6. 随机种子可复现：同种子同迭代同序列，不同迭代互相独立；
7. 树按信息集键共享节点，连接关系可导航，统计快照不泄露牌 ID。
"""
import copy
import json
import math
import unittest

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.action_adapter import to_semantic
from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.core.errors import EngineError
from 决策引擎.v2.search import (
    InformationSetTree,
    backup,
    frontier,
    information_set_key,
    iteration_rng,
    legal_signature,
    maximizes,
    particle_order,
    puct_score,
    ranked_edges,
    select_edge,
    shuffled,
    team_name,
    uct_score,
)
from 决策引擎.v2.search.nodes import ISMCTSActionEdge, ISMCTSNode
from 世界模型 import GameWorld

LINEUP = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']
_POSITION = None


def adapter():
    return SimulatorAdapter(rule_version='test-rule-v1')


def make_config(**search):
    section = {'uctConstant': 0.7, 'puctConstant': 1.0}
    section.update(search)
    return apply_overrides(default_config(), {'search': section})


def play_position():
    """推进到 P1 的出牌阶段，返回真实局面。"""
    global _POSITION
    if _POSITION is None:
        world = GameWorld(list(LINEUP), seed=2)
        world.command('start_match')
        for _ in range(400):
            if world.match_state['ended']:
                break
            for pid in list(world.players):
                actions = world.legal_actions(pid)
                if not actions:
                    continue
                obs = world.observe(pid)
                if pid == 'P1' and obs['phase']['phase'] == 'PLAY':
                    _POSITION = world
                    return world
                world.step(actions[0] if len(actions) == 1
                           else choose_action(obs, actions)[0])
                break
        raise AssertionError('未找到 P1 出牌阶段局面')
    return _POSITION


def semantics(count, actor='P1'):
    return [to_semantic({'actor': actor, 'type': 'CHOOSE',
                         'operation': 'choose_option',
                         'parameters': {'answer': index}, 'revision': 0},
                        {'phase': 'PLAY'}) for index in range(count)]


def node_with(edges_visits, team='A', actor='P1', root_team='A'):
    """构造带指定统计量的节点：[('A', visits, total, prior), ...]。"""
    node = ISMCTSNode(informationSetKey='K', actorId=actor, teamId=team,
                      observationHash='h')
    for semantic, visits, total, prior in edges_visits:
        edge = node.add_action(semantic, prior)
        edge.visits = visits
        edge.totalValue = total
    return node


class InformationSetKeyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world = play_position()
        cls.sim = adapter()
        cls.obs = cls.sim.observe(cls.world, 'P1')
        cls.semantics = cls.sim.legal_actions(cls.world, 'P1')
        cls.key = information_set_key(cls.obs, 'P1', cls.semantics)

    def test_key_is_stable(self):
        again = information_set_key(copy.deepcopy(self.obs), 'P1', self.semantics)
        self.assertEqual(self.key, again)
        self.assertEqual(len(self.key), 64)

    def test_enemy_private_cards_do_not_change_key(self):
        tampered = copy.deepcopy(self.obs)
        enemy = next(pid for pid, player in tampered['publicState']['players'].items()
                     if player.get('team') != 0)
        tampered['publicState']['players'][enemy]['hand'] = [{'uid': 'leak', 'name': '杀'}]
        tampered['publicState']['players'][enemy]['private_view'] = ['leak']
        tampered['deckConstraints']['drawPile'] = ['leak']
        self.assertEqual(information_set_key(tampered, 'P1', self.semantics), self.key)

    def test_own_private_state_changes_key(self):
        changed = copy.deepcopy(self.obs)
        changed['ownPrivateState']['hand'] = []
        self.assertNotEqual(information_set_key(changed, 'P1', self.semantics), self.key)

    def test_legal_actions_change_key(self):
        if len(self.semantics) < 2:
            self.skipTest('该局面合法动作不足以裁剪')
        reduced = self.semantics[:-1]
        self.assertNotEqual(information_set_key(self.obs, 'P1', reduced), self.key)

    def test_phase_and_public_history_change_key(self):
        changed_phase = copy.deepcopy(self.obs)
        changed_phase['phase'] = 'DISCARD'
        self.assertNotEqual(information_set_key(changed_phase, 'P1', self.semantics),
                            self.key)
        changed_history = copy.deepcopy(self.obs)
        changed_history['observableHistory'].append({'event_id': 'X', 'source': 'P2'})
        self.assertNotEqual(information_set_key(changed_history, 'P1', self.semantics),
                            self.key)
        own_history = copy.deepcopy(self.obs)
        own_history['observableHistory'].append({'event_id': 'Y', 'source': 'P1'})
        self.assertNotEqual(information_set_key(own_history, 'P1', self.semantics),
                            self.key)

    def test_versions_change_key(self):
        self.assertNotEqual(
            information_set_key(self.obs, 'P1', self.semantics,
                                rule_version='other-rule'), self.key)
        self.assertNotEqual(
            information_set_key(self.obs, 'P1', self.semantics,
                                policy_version='other-policy'), self.key)

    def test_actor_mismatch_is_rejected(self):
        with self.assertRaises(EngineError):
            information_set_key(self.obs, 'P2', self.semantics)

    def test_other_players_key_differs(self):
        other = next(pid for pid in self.world.players if pid != 'P1')
        obs = self.sim.observe(self.world, other)
        key = information_set_key(obs, other, self.sim.legal_actions(self.world, other))
        self.assertNotEqual(key, self.key)

    def test_team_name_normalization(self):
        self.assertEqual(team_name('A'), 'A')
        self.assertEqual(team_name(0), 'A')
        self.assertEqual(team_name(1), 'B')
        with self.assertRaises(EngineError):
            team_name('C')

    def test_legal_signature_is_sorted_and_unique(self):
        rows = semantics(3)
        signature = legal_signature([rows[2], rows[0], rows[1], rows[0]])
        self.assertEqual(signature, sorted({row.semanticId for row in rows}))


class NodeEdgeTest(unittest.TestCase):
    def test_edge_statistics(self):
        edge = ISMCTSActionEdge(action=semantics(1)[0])
        self.assertEqual(edge.meanValue, 0.0)
        edge.observe(0.5)
        edge.observe(0.1)
        self.assertEqual(edge.visits, 2)
        self.assertAlmostEqual(edge.totalValue, 0.6)
        self.assertAlmostEqual(edge.meanValue, 0.3)

    def test_node_deduplicates_actions(self):
        rows = semantics(3)
        node = ISMCTSNode(informationSetKey='K', actorId='P1', teamId='A',
                          observationHash='h')
        node.ensure_actions(rows + rows)
        self.assertEqual(len(node.actions), 3)
        node.ensure_actions(rows)
        self.assertEqual(len(node.actions), 3)
        self.assertIs(node.edge(rows[0].semanticId), node.actions[0])

    def test_node_mean_is_weighted_by_visits(self):
        rows = semantics(2)
        node = node_with([(rows[0], 3, 1.5, 0.0), (rows[1], 1, 0.5, 0.0)])
        self.assertAlmostEqual(node.meanValue, 2.0 / 4)
        payload = node.to_dict()
        self.assertEqual(payload['visitCount'], 0)
        self.assertEqual(payload['teamId'], 'A')
        self.assertEqual(len(payload['actions']), 2)


class TreeTest(unittest.TestCase):
    def test_nodes_are_shared_by_information_set_key(self):
        tree = InformationSetTree('root')
        first = tree.create_root('P1', 'A', 'h1')
        second = tree.create_root('P1', 'A', 'h1')
        self.assertIs(first, second)
        self.assertEqual(tree.size(), 1)

    def test_links_require_membership_and_existing_child(self):
        tree = InformationSetTree('root')
        root = tree.create_root('P1', 'A', 'h1')
        edge = root.add_action(semantics(1)[0])
        with self.assertRaises(EngineError):
            tree.link(root, edge, 'missing')
        child = tree.create('child', 'P2', 'B', 'h2')
        self.assertIs(tree.link(root, edge, 'child'), child)
        self.assertIs(tree.child(edge), child)
        self.assertEqual(tree.children(root), [child])
        other = ISMCTSNode(informationSetKey='x', actorId='P1', teamId='A',
                           observationHash='h')
        with self.assertRaises(EngineError):
            tree.link(root, other.add_action(semantics(1)[0]), 'child')

    def test_root_must_exist(self):
        tree = InformationSetTree('root')
        with self.assertRaises(EngineError):
            tree.root()

    def test_snapshot_hides_card_ids(self):
        tree = InformationSetTree('root')
        root = tree.create_root('P1', 'A', 'h1')
        root.ensure_actions(semantics(2))
        payload = tree.to_dict()
        rendered = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn('cardIds', rendered)
        self.assertEqual(payload['rootKey'], 'root')


class SelectionTest(unittest.TestCase):
    def test_unvisited_edges_are_prioritized_by_prior(self):
        rows = semantics(2)
        node = node_with([(rows[0], 0, 0.0, 0.1), (rows[1], 0, 0.0, 0.9)])
        config = make_config()
        self.assertEqual(select_edge(node, 'A', config).semanticId,
                         rows[1].semanticId)
        frontier_rows = frontier(node, 'A', config)
        self.assertEqual([edge.semanticId for edge in frontier_rows],
                         [rows[1].semanticId, rows[0].semanticId])

    def test_uct_formula_and_sign(self):
        rows = semantics(1)
        edge = ISMCTSActionEdge(action=rows[0], visits=4, totalValue=2.0)
        expected = 0.5 + 0.7 * math.sqrt(math.log(16) / 4)
        self.assertAlmostEqual(uct_score(edge, 16, 0.7, True), expected)
        self.assertAlmostEqual(uct_score(edge, 16, 0.7, False), 0.5 - 0.7 * math.sqrt(
            math.log(16) / 4))

    def test_opponent_node_minimizes(self):
        rows = semantics(2)
        node = node_with([(rows[0], 4, 2.0, 0.0), (rows[1], 4, 0.4, 0.0)],
                         team='B', actor='P2')
        config = make_config()
        self.assertFalse(maximizes(node.teamId, 'A'))
        chosen = select_edge(node, 'A', config)
        self.assertEqual(chosen.semanticId, rows[1].semanticId)

    def test_puct_formula(self):
        rows = semantics(1)
        edge = ISMCTSActionEdge(action=rows[0], visits=3, totalValue=1.5, prior=0.25)
        expected = 0.5 + 1.0 * 0.25 * math.sqrt(20) / 4
        self.assertAlmostEqual(puct_score(edge, 20, 1.0, True), expected)
        self.assertAlmostEqual(puct_score(edge, 20, 1.0, False),
                               0.5 - 1.0 * 0.25 * math.sqrt(20) / 4)

    def test_puct_keeps_zero_prior_actions(self):
        rows = semantics(2)
        node = node_with([(rows[0], 5, 4.0, 0.0), (rows[1], 5, 1.0, 1.0)])
        config = make_config()
        ranked = ranked_edges(node, 'A', config, mode='PUCT')
        self.assertEqual(len(ranked), 2)
        self.assertEqual(ranked[0][0].semanticId, rows[0].semanticId)

    def test_ties_are_broken_deterministically(self):
        rows = semantics(2)
        node = node_with([(rows[0], 2, 1.0, 0.5), (rows[1], 2, 1.0, 0.5)])
        config = make_config()
        first = select_edge(node, 'A', config)
        second = select_edge(node, 'A', config)
        self.assertIs(first, second)
        expected = min(rows[0].semanticId, rows[1].semanticId)
        self.assertEqual(first.semanticId, expected)

    def test_unknown_mode_is_rejected(self):
        node = node_with([(semantics(1)[0], 1, 0.0, 0.0)])
        with self.assertRaises(EngineError):
            select_edge(node, 'A', make_config(), mode='MINIMAX')


class BackupTest(unittest.TestCase):
    def test_backup_updates_every_node_and_edge_once(self):
        rows = semantics(2)
        root = ISMCTSNode(informationSetKey='r', actorId='P1', teamId='A',
                          observationHash='h1')
        root_edge = root.add_action(rows[0])
        child = ISMCTSNode(informationSetKey='c', actorId='P2', teamId='B',
                           observationHash='h2')
        child_edge = child.add_action(rows[1])
        backup([(root, root_edge), (child, child_edge)], 0.8)
        self.assertEqual(root.visitCount, 1)
        self.assertEqual(child.visitCount, 1)
        self.assertEqual(root_edge.visits, 1)
        self.assertAlmostEqual(child_edge.meanValue, 0.8)

    def test_backup_averages_values(self):
        rows = semantics(1)
        node = ISMCTSNode(informationSetKey='r', actorId='P1', teamId='A',
                          observationHash='h')
        edge = node.add_action(rows[0])
        backup([(node, edge)], 1.0)
        backup([(node, edge)], -1.0)
        self.assertEqual(node.visitCount, 2)
        self.assertAlmostEqual(edge.meanValue, 0.0)

    def test_backup_rejects_foreign_edge(self):
        root = ISMCTSNode(informationSetKey='r', actorId='P1', teamId='A',
                          observationHash='h')
        other = ISMCTSNode(informationSetKey='o', actorId='P2', teamId='B',
                           observationHash='h')
        with self.assertRaises(EngineError):
            backup([(root, other.add_action(semantics(1)[0]))], 0.0)

    def test_backup_rejects_non_finite(self):
        node = ISMCTSNode(informationSetKey='r', actorId='P1', teamId='A',
                          observationHash='h')
        edge = node.add_action(semantics(1)[0])
        with self.assertRaises(EngineError):
            backup([(node, edge)], float('nan'))


class SeedingTest(unittest.TestCase):
    def test_same_seed_reproduces_sequence(self):
        first = [iteration_rng(11, 3).random() for _ in range(3)]
        second = [iteration_rng(11, 3).random() for _ in range(3)]
        self.assertEqual(first, second)
        self.assertNotEqual(first, [iteration_rng(11, 4).random() for _ in range(3)])
        self.assertNotEqual(first, [iteration_rng(12, 3).random() for _ in range(3)])

    def test_shuffled_is_deterministic_permutation(self):
        values = ['a', 'b', 'c', 'd', 'e']
        first = shuffled(5, 1, values)
        self.assertEqual(first, shuffled(5, 1, values))
        self.assertEqual(sorted(first), sorted(values))
        self.assertEqual(values, ['a', 'b', 'c', 'd', 'e'])

    def test_particle_order_covers_each_once(self):
        ids = ['p0', 'p1', 'p2', 'p3']
        order = particle_order(9, 2, ids)
        self.assertEqual(sorted(order), sorted(ids))
        self.assertEqual(order, particle_order(9, 2, ids))
        self.assertNotEqual(order, ids)


if __name__ == '__main__':
    unittest.main()
