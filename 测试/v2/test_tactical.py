"""W13 精确战术求解器测试。

验收项（对应规范 W13）：

1. 终局检测：能证明“现在就赢”的路线，返回精确终局值、完整路线与证据；
2. 响应链：每个合法响应的期望价值可复现，结果确定；
3. 拼点：每张提交牌有独立价值，胜负平按粒子汇总；
4. 技能分支：局部价值 + 不可逆代价；
5. 救援：救人/不救的精确价值差；
6. 预算截断：返回 `INCOMPLETE`，但根动作仍完整可执行；
7. 信息边界：非根行动者的暗牌不出现在路线中；
8. 只读：求解不改变真实世界（digest 与命令数不变）。
"""
import math
import unittest

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.htn import TaskContext
from 决策引擎.v2.skills import load_skill_catalog
from 决策引擎.v2.tactical import (
    SolveStatus,
    TacticalSolver,
    analyze_pindian,
    analyze_rescue,
    analyze_skill_branches,
    kill_candidates,
    kill_lines,
    pindian_outcome,
    response_chain,
    team_index,
    team_ref,
)
from 决策引擎.v2.tactical.queries import DAMAGE_OPS
from 世界模型 import GameWorld
from 世界模型.simulation_copy import simulation_world

MODEL_ROOT = '武将建模'
LINEUP = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']
LINEUP_DONG_ZHUO = ['极/权/极董卓', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']
AOE_CARDS = {'南蛮入侵', '万箭齐发'}

_CATALOG = None
_POSITIONS: dict = {}


def catalog():
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = load_skill_catalog(MODEL_ROOT)
    return _CATALOG


def make_config(**sections):
    tactical = {'maxStates': 4096, 'maxMs': 5000}
    tactical.update(sections.get('tactical') or {})
    return apply_overrides(default_config(), {
        'belief': {'particleCount': 2},
        'htn': {'maxCandidates': 8, 'simulationMaxSteps': 60},
        'tactical': tactical,
    })


def adapter():
    return SimulatorAdapter(rule_version='test-rule-v1')


def context(world, actor, config):
    sim = adapter()
    return TaskContext(sim, world, actor, sim.observe(world, actor), config,
                       catalog(), seed=7, particle_count=2)


def card_name(card):
    effective = card.get('effective') or {}
    return effective.get('name') or card.get('name') or ''


def own_hand(obs, pid):
    return obs['players'][pid].get('hand') or []


def drive(seed, predicate, lineup=LINEUP, limit=400):
    """用现有 play policy 推进到谓词命中的局面，返回 (world, actor)。"""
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
                return world, pid
            world.step(actions[0] if len(actions) == 1 else choose_action(obs, actions)[0])
            break
        else:
            break
    raise AssertionError(f'未找到目标局面 seed={seed}')


def position(key, factory):
    """返回目标局面的独立副本，避免测试之间的状态污染。"""
    if key not in _POSITIONS:
        _POSITIONS[key] = factory()
    world, actor = _POSITIONS[key]
    return simulation_world(world), actor


def _has_card(actions, hand, names):
    for action in actions:
        parameters = action['parameters'] or {}
        uid = parameters.get('uid')
        if action['type'] != 'USE_CARD' or not uid:
            continue
        card = next((item for item in hand if item['uid'] == uid), None)
        if card is not None and card_name(card) in names:
            return True
    return False


def aoe_world():
    """AOE 斩杀局面：P1 出群体伤害牌，P3 已阵亡、P2 只剩 1 点体力且无手牌。"""
    world, _pid = drive(2, lambda w, pid, obs, actions: (
        pid == 'P1' and obs['phase']['phase'] == 'PLAY'
        and _has_card(actions, own_hand(obs, pid), AOE_CARDS)))
    world.players['P3'].alive = False
    world.players['P2'].hp = 1
    discard = world.zones[('DISCARD_PILE', None, None)]
    for key in list(world.zones):
        if key[1] in ('P2', 'P3'):
            discard.extend(world.zones[key])
            world.zones[key] = []
    return world, 'P1'


def attack_world():
    """普通出牌局面：P1 回合且有群体伤害牌，但对手满血（不会终局）。"""
    world, _pid = drive(2, lambda w, pid, obs, actions: (
        pid == 'P1' and obs['phase']['phase'] == 'PLAY'
        and _has_card(actions, own_hand(obs, pid), AOE_CARDS)))
    return world, 'P1'


def respond_world():
    """响应窗口局面：某玩家同时拥有 RESPOND 与 PASS。"""
    return drive(1, lambda w, pid, obs, actions: (
        {item['type'] for item in actions} >= {'RESPOND', 'PASS'}))


def dongzhuo_world():
    """拼点局面：P1（极董卓）可发动拼点技能、尚未提交牌。"""
    return drive(17, lambda w, pid, obs, actions: (
        pid == 'P1' and obs['phase']['phase'] == 'PLAY'
        and any(item['type'] == 'ACTIVATE_SKILL'
                and (item['parameters'] or {}).get('skill') == 'ji.董卓.skill_1'
                for item in actions)), lineup=LINEUP_DONG_ZHUO)


def rescue_world():
    """救援局面：某人濒死、其他玩家可用桃救援。"""
    return drive(3, lambda w, pid, obs, actions: (
        'RESCUE' in {item['type'] for item in actions}))


def snapshot(world):
    return world.digest(), len(world.commands)


class PindianOutcomeTest(unittest.TestCase):
    def test_two_player_result_relative_to_source(self):
        payload = {'source': 'P1', 'target': 'P2', 'result': 'WIN'}
        self.assertEqual(pindian_outcome(payload, 'P1'), 'WIN')
        self.assertEqual(pindian_outcome(payload, 'P2'), 'LOSE')

    def test_tie_is_symmetric(self):
        payload = {'source': 'P1', 'result': 'TIE'}
        self.assertEqual(pindian_outcome(payload, 'P1'), 'TIE')
        self.assertEqual(pindian_outcome(payload, 'P2'), 'TIE')

    def test_contest_payload_uses_winner(self):
        self.assertEqual(pindian_outcome({'winner': 'P3'}, 'P3'), 'WIN')
        self.assertEqual(pindian_outcome({'winner': 'P3'}, 'P1'), 'LOSE')
        self.assertEqual(pindian_outcome({'result': 'TIED_MAX_NO_WINNER'}, 'P1'), 'TIE')
        self.assertIsNone(pindian_outcome({'result': 'UNIQUE_MAX'}, 'P1'))
        self.assertIsNone(pindian_outcome(None, 'P1'))
        self.assertIsNone(pindian_outcome({'result': 'WHATEVER'}, 'P1'))

    def test_team_helpers(self):
        self.assertEqual(team_index('A'), 0)
        self.assertEqual(team_index(1), 1)
        self.assertEqual(team_ref(0), 'A')
        with self.assertRaises(Exception):
            team_index('Z')


class KillLineTest(unittest.TestCase):
    def test_forced_win_is_proved_and_terminal(self):
        world, actor = position('aoe', aoe_world)
        before = snapshot(world)
        config = make_config()
        result = kill_lines(TacticalSolver(adapter(), config),
                            context(world, actor, config))
        self.assertEqual(result.status, SolveStatus.COMPLETE)
        self.assertTrue(result.terminal)
        self.assertTrue(result.diagnostics['lethal'])
        self.assertEqual(result.proof, 'FORCED_WIN')
        self.assertAlmostEqual(result.value, 1.0)
        self.assertGreater(result.nodes, 0)
        self.assertIn(result.rootAction['semanticId'],
                      result.diagnostics['forcedWins'])
        self.assertEqual(result.line[0]['semanticId'], result.rootAction['semanticId'])
        self.assertEqual(snapshot(world), before)

    def test_play_phase_prefers_forced_win_over_search(self):
        from 决策引擎.v2.runtime.phases import PhasePipeline

        world, actor = position('aoe', aoe_world)
        config = make_config()
        ctx = context(world, actor, config)
        pipeline = PhasePipeline(adapter(), config, seed=7, particle_count=2,
                                 skill_catalog=catalog())
        decision = pipeline.decide(ctx)
        self.assertEqual(decision.method, 'TACTICAL')
        self.assertEqual(decision.diagnostics.get('reason'), 'FORCED_WIN')
        self.assertIsNotNone(decision.action)

    def test_candidates_only_contain_real_damage_sources(self):
        world, actor = position('aoe', aoe_world)
        config = make_config()
        ctx = context(world, actor, config)
        candidates = kill_candidates(ctx)
        self.assertTrue(candidates)
        hand = {card['uid']: card for card in ctx.own_hand()}
        records = {item.get('skillId'): item for item in ctx.skills_of(ctx.actor)}
        for semantic in candidates:
            if semantic.kind in ('USE_CARD', 'FOLLOWUP_SLASH'):
                names = {card_name(hand[uid]) for uid in semantic.cardIds if uid in hand}
                self.assertTrue(names & AOE_CARDS or semantic.targetIds)
                continue
            self.assertEqual(semantic.kind, 'ACTIVATE_SKILL')
            record = records.get(semantic.skillId)
            if record is None:
                continue
            self.assertTrue(any(effect.get('op') in DAMAGE_OPS
                                for effect in record.get('irreversibleEffects') or []))

    def test_non_lethal_attack_is_not_marked(self):
        world, actor = position('attack', attack_world)
        before = snapshot(world)
        config = make_config(tactical={'maxStates': 256, 'maxMs': 400})
        result = kill_lines(TacticalSolver(adapter(), config),
                            context(world, actor, config))
        self.assertFalse(result.diagnostics['lethal'])
        self.assertFalse(result.terminal)
        self.assertLess(result.value, 1.0)
        self.assertIsNotNone(result.rootAction)
        self.assertEqual(snapshot(world), before)


class ResponseChainTest(unittest.TestCase):
    def test_values_are_deterministic_and_complete(self):
        world, actor = position('respond', respond_world)
        before = snapshot(world)
        config = make_config()
        first = response_chain(TacticalSolver(adapter(), config),
                               context(world, actor, config))
        self.assertEqual(first.status, SolveStatus.COMPLETE)
        self.assertTrue(first.perAction)
        kinds = {entry['kind'] for entry in first.perAction}
        self.assertIn('PASS', kinds)
        self.assertIn('RESPOND', kinds)
        self.assertIsNotNone(first.diagnostics['passValue'])
        self.assertEqual(len(first.diagnostics['optionValues']), len(first.perAction))
        for entry in first.perAction:
            self.assertTrue(math.isfinite(entry['value']))
            self.assertFalse(entry['terminal'])
        second = response_chain(TacticalSolver(adapter(), config),
                                context(world, actor, config))
        self.assertEqual([entry['value'] for entry in first.perAction],
                         [entry['value'] for entry in second.perAction])
        self.assertEqual(snapshot(world), before)

    def test_not_current_decider_is_blocked(self):
        world, actor = position('aoe', aoe_world)
        config = make_config()
        other = next(pid for pid in world.seat_order if pid != actor)
        ctx = context(world, other, config)
        root_semantic = context(world, actor, config).legal_semantics()[0]
        result = TacticalSolver(adapter(), config).solve(ctx, [root_semantic], depth=4)
        self.assertEqual(result.status, SolveStatus.BLOCKED)
        self.assertEqual(result.proof, 'NOT_CURRENT_DECIDER')


class PindianTest(unittest.TestCase):
    def _pindian_world(self):
        world, actor = position('dongzhuo', dongzhuo_world)
        skill = next(item for item in world.legal_actions(actor)
                     if item['type'] == 'ACTIVATE_SKILL'
                     and (item['parameters'] or {}).get('skill') == 'ji.董卓.skill_1')
        world.step(skill)
        return world, actor

    def test_each_committed_card_gets_value_and_outcome(self):
        world, actor = self._pindian_world()
        config = make_config()
        result = analyze_pindian(TacticalSolver(adapter(), config),
                                 context(world, actor, config))
        self.assertEqual(result.status, SolveStatus.COMPLETE)
        self.assertTrue(result.diagnostics['candidates'])
        self.assertTrue(result.rootAction['optionId'].startswith('answer:'))
        for entry in result.diagnostics['candidates']:
            self.assertTrue(math.isfinite(entry['value']))
            self.assertIsInstance(entry['pindian'], dict)
            self.assertIn(entry['pindian']['result'], ('WIN', 'LOSE', 'TIE', None))
        outcomes = result.diagnostics['outcomes']
        self.assertEqual(set(outcomes), {'WIN', 'LOSE', 'TIE', 'UNKNOWN'})
        self.assertEqual(sum(outcomes.values()), 2)

    def test_line_does_not_leak_enemy_cards(self):
        world, actor = self._pindian_world()
        config = make_config()
        result = analyze_pindian(TacticalSolver(adapter(), config),
                                 context(world, actor, config))
        enemy_uids = set(world.zones[('HAND', 'P2', None)]) | \
            set(world.zones[('HAND', 'P3', None)])
        for step in result.line:
            if step['hidden']:
                self.assertEqual(step['cardIds'], [])
                self.assertNotIn('optionId', step)
            else:
                self.assertEqual(step['actor'], actor)
            for uid in step['cardIds']:
                self.assertNotIn(uid, enemy_uids)

    def test_skill_branches_report_irreversible_cost(self):
        world, actor = position('dongzhuo', dongzhuo_world)
        before = snapshot(world)
        config = make_config()
        result = analyze_skill_branches(TacticalSolver(adapter(), config),
                                        context(world, actor, config))
        self.assertTrue(result['branches'])
        best = max(result['branches'], key=lambda entry: entry['net'])
        self.assertEqual(result['best']['net'], best['net'])
        for branch in result['branches']:
            self.assertEqual(branch['delta'], branch['value'] - result['baseline'])
            self.assertAlmostEqual(
                branch['cost'],
                branch['irreversible'] * config['tactical']['irreversibleCost'])
        self.assertEqual(snapshot(world), before)


class RescueTest(unittest.TestCase):
    def test_rescue_reports_exact_marginal(self):
        world, actor = position('rescue', rescue_world)
        before = snapshot(world)
        config = make_config()
        result = analyze_rescue(TacticalSolver(adapter(), config),
                                context(world, actor, config))
        diagnostics = result.diagnostics
        self.assertIn('canSave', diagnostics)
        self.assertAlmostEqual(diagnostics['improvement'],
                               diagnostics['saveValue'] - diagnostics['passValue'])
        self.assertEqual(diagnostics['canSave'],
                         diagnostics['improvement'] > config['tactical']['tieEpsilon'])
        self.assertGreaterEqual(diagnostics['opportunity'], 0.0)
        self.assertIsNotNone(diagnostics['target'])
        self.assertEqual(snapshot(world), before)

    def test_no_rescue_option_is_reported(self):
        world, actor = position('attack', attack_world)
        config = make_config()
        result = analyze_rescue(TacticalSolver(adapter(), config),
                                context(world, actor, config))
        self.assertEqual(result.status, SolveStatus.NO_LINE)
        self.assertEqual(result.proof, 'NO_RESCUE_OPTION')


class BudgetAndBoundaryTest(unittest.TestCase):
    def test_tiny_budget_returns_incomplete_with_complete_root_action(self):
        world, actor = position('attack', attack_world)
        config = make_config(tactical={'maxStates': 1, 'maxMs': 2000})
        result = kill_lines(TacticalSolver(adapter(), config),
                            context(world, actor, config))
        self.assertEqual(result.status, SolveStatus.INCOMPLETE)
        self.assertTrue(result.diagnostics['cutoff'])
        root = result.rootAction
        for key in ('semanticId', 'kind', 'skillId', 'targetIds', 'optionId', 'cardIds'):
            self.assertIn(key, root)
        self.assertTrue(root['semanticId'])
        self.assertEqual(result.line[0]['semanticId'], root['semanticId'])
        self.assertEqual(result.line[0]['optionId'], root['optionId'])

    def test_hidden_steps_never_expose_cards(self):
        world, actor = position('aoe', aoe_world)
        config = make_config()
        result = kill_lines(TacticalSolver(adapter(), config),
                            context(world, actor, config))
        for step in result.line:
            if step['hidden']:
                self.assertEqual(step['cardIds'], [])
                self.assertNotIn('optionId', step)
                self.assertGreaterEqual(step['cardCount'], 0)

    def test_world_is_read_only_across_queries(self):
        world, actor = position('aoe', aoe_world)
        before = snapshot(world)
        config = make_config()
        solver = TacticalSolver(adapter(), config)
        ctx = context(world, actor, config)
        kill_lines(solver, ctx)
        response_chain(solver, ctx)
        analyze_skill_branches(solver, ctx)
        self.assertEqual(snapshot(world), before)


if __name__ == '__main__':
    unittest.main()
