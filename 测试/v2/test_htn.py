"""W12 HTN 十一个任务测试。

验收项（对应规范 W12）：

1. 十一个任务各有唯一 ID、前置条件、分解规则、终止条件与失败条件；
2. 每个任务在真实局面上产出的计划必须由当前合法动作构成，且决策只读世界；
3. 预算耗尽、技能 IR 缺失、候选缺失等失败/阻塞分支必须显式报告；
4. 注册表按优先级选择任务，重复 ID 与未知任务必须报错；
5. 用注册表连续驱动一段对局时不得产生失败任务或非法动作，且世界可回放。
"""
import json
import unittest
from unittest import mock

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.action_adapter import to_semantic
from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.core.config import apply_overrides, default_config
from 决策引擎.v2.htn import (
    TaskContext,
    TaskRegistry,
    TaskStatus,
    default_registry,
)
from 决策引擎.v2.htn import scoring
from 决策引擎.v2.htn.core import HTNTask, TaskResult
from 决策引擎.v2.htn.tasks import (
    FocusAttackTask,
    OpeningMulliganTask,
    SelectTeamTask,
)
from 决策引擎.v2.skills import load_skill_catalog
from 世界模型 import GameWorld

MODEL_ROOT = '武将建模'
LINEUP = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']
LINEUP_DONG_ZHUO = ['极/权/极董卓', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']

TASK_ORDER = ['T01', 'T02', 'T09', 'T10', 'T03', 'T04', 'T07', 'T06', 'T08',
              'T05', 'T11']
EQUIPMENT_CATEGORIES = ('武器', '防具', '坐骑', '宝物', '装备牌')

_CATALOG = None
_REGISTRY = None
_POSITIONS: dict = {}


def unexecutable_character():
    """取一个当前没有可执行运行模型的武将，用于验收“不可执行”分支。"""
    index = json.load(open('武将建模/角色索引.json', encoding='utf8'))
    for row in index['characters']:
        if row.get('execution_status') != 'EXECUTABLE':
            return row['template_id']
    raise AssertionError('every character is executable')


def catalog():
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = load_skill_catalog(MODEL_ROOT)
    return _CATALOG


def registry():
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = default_registry()
    return _REGISTRY


def make_config(**sections):
    htn_section = {'maxCandidates': 8, 'simulationMaxSteps': 60}
    htn_section.update(sections.get('htn') or {})
    overrides = {
        'belief': {'particleCount': 2},
        'runtime': {'normalBudgetMs': 5000, 'complexBudgetMs': 10000},
        'htn': htn_section,
    }
    if sections.get('draft'):
        overrides['draft'] = sections['draft']
    return apply_overrides(default_config(), overrides)


def adapter():
    return SimulatorAdapter(rule_version='test-rule-v1')


def card_name(card):
    effective = card.get('effective') or {}
    return effective.get('name') or card.get('name') or ''


def card_category(card):
    effective = card.get('effective') or {}
    return effective.get('category') or card.get('category') or ''


def is_current_actor(obs, pid):
    return (obs.get('turn') or {}).get('actor') == pid


def own_hand(obs, pid):
    return obs['players'][pid].get('hand') or []


def drive(seed, predicate, lineup=LINEUP, limit=320):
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
    if key not in _POSITIONS:
        _POSITIONS[key] = factory()
    return _POSITIONS[key]


def use_card_named(actions, hand, names):
    for action in actions:
        parameters = action['parameters'] or {}
        uid = parameters.get('uid')
        if action['type'] != 'USE_CARD' or not uid:
            continue
        card = next((item for item in hand if item['uid'] == uid), None)
        if card is not None and card_name(card) in names:
            return True
    return False


class _EmptyAdapter:
    """无任何合法动作的最小适配器。"""

    def raw_actions(self, world, actor):
        return []

    def legal_actions(self, world, actor):
        return []

    def current_phase(self, world):
        return 'NONE'


class _StubAdapter:
    """用固定语义动作驱动任务的适配器（只用于窗口类测试）。"""

    def __init__(self, semantics, phase='PLAY'):
        self.semantics = list(semantics)
        self.phase = phase

    def raw_actions(self, world, actor):
        return [semantic.to_dict() for semantic in self.semantics]

    def legal_actions(self, world, actor):
        return list(self.semantics)

    def current_phase(self, world):
        return self.phase

    def resolve_action(self, world, actor, semantic, actions=None):
        return {'actor': actor, 'type': semantic.kind, 'parameters': {}}


def opening_semantics(count):
    return [to_semantic({'actor': 'P1', 'type': 'CHOOSE',
                         'operation': 'choose_opening',
                         'parameters': {'answer': index}, 'revision': 0},
                        {'phase': 'PLAY'}) for index in range(count)]


def opening_observation(groups):
    observation = {
        'observerId': 'P1',
        'teamId': 'A',
        'phase': 'PLAY',
        'publicState': {'identity': {},
                        'players': {'P1': {'team': 0, 'hand_count': 0}}},
        'ownPrivateState': {'hand': [], 'teammateHands': {}},
        'deckConstraints': {'discardPile': []},
        'knownCards': [],
    }
    if groups is not None:
        observation['ownPrivateState']['openingChoices'] = groups
    return observation


def make_context(world, actor, config=None, particle_count=2):
    config = config or make_config()
    return TaskContext(adapter(), world, actor, adapter().observe(world, actor),
                      config, catalog(), seed=7, particle_count=particle_count)


def run_task(world, actor, task_id, config=None):
    ctx = make_context(world, actor, config)
    before = (world.digest(), len(world.commands))
    result = registry().run(task_id, ctx)
    assert (world.digest(), len(world.commands)) == before, '决策不得修改真实世界'
    return ctx, result


class RegistryTests(unittest.TestCase):
    def test_eleven_unique_tasks_ordered_by_priority(self):
        ids = registry().task_ids()
        self.assertEqual(ids, TASK_ORDER)
        self.assertEqual(len(set(ids)), 11)
        priorities = [registry().get(task_id).priority for task_id in ids]
        self.assertEqual(priorities, sorted(priorities, reverse=True))

    def test_duplicate_task_id_is_rejected(self):
        tasks = TaskRegistry([SelectTeamTask()])
        with self.assertRaises(ValueError):
            tasks.register(SelectTeamTask())

    def test_unknown_task_lookup_and_run(self):
        self.assertIsNone(registry().get('T99'))
        config = make_config()
        ctx = TaskContext(_EmptyAdapter(), None, 'P1',
                          {'observerId': 'P1', 'phase': 'NONE',
                           'publicState': {'identity': {}, 'players': {}},
                           'ownPrivateState': {'hand': []},
                           'deckConstraints': {}},
                          config, catalog())
        with self.assertRaises(KeyError):
            registry().run('T99', ctx)

    def test_no_applicable_task_is_reported(self):
        config = make_config()
        ctx = TaskContext(_EmptyAdapter(), None, 'P1',
                          {'observerId': 'P1', 'phase': 'NONE',
                           'publicState': {'identity': {}, 'players': {}},
                           'ownPrivateState': {'hand': []},
                           'deckConstraints': {}},
                          config, catalog())
        result = registry().plan(ctx)
        self.assertEqual(result.status, TaskStatus.FAILURE)
        self.assertEqual(result.failureReason, 'NO_APPLICABLE_TASK')

    def test_precondition_false_reports_precondition(self):
        config = make_config()
        ctx = TaskContext(_EmptyAdapter(), None, 'P1',
                          {'observerId': 'P1', 'phase': 'NONE',
                           'publicState': {'identity': {}, 'players': {}},
                           'ownPrivateState': {'hand': []},
                           'deckConstraints': {}},
                          config, catalog())
        result = registry().get('T04').execute(ctx)
        self.assertEqual(result.status, TaskStatus.FAILURE)
        self.assertEqual(result.failureReason, 'PRECONDITION_FALSE')

    def test_task_contract_exposes_budgets_and_name(self):
        for task in registry().tasks():
            payload = task.to_dict()
            self.assertTrue(payload['taskName'])
            self.assertGreater(payload['budgetNodes'], 0)
            self.assertGreater(payload['budgetMs'], 0)


class SelectTeamTests(unittest.TestCase):
    ROSTER = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬']
    DRAFT = {'seat': 'P1', 'teammatePick': '极/才/极蔡文姬',
             'enemyPool': ['极/智/极郭嘉', '极/武/极孙尚香']}

    def _config(self, **draft):
        # 解析评分阶段不启用预算截断；模拟步数限制让“未分出胜负”的推演
        # 快速返回，测试不依赖真实对局时长。
        section = {'kStrength': 1, 'budgetMs': 600000}
        section.update(draft)
        return make_config(draft=section, htn={'simulationMaxSteps': 40})

    def _run(self, config, roster=None, draft=None):
        ctx = TaskContext(None, None, None, None, config, catalog(), seed=3,
                          roster=roster or self.ROSTER, draft=draft or self.DRAFT)
        return registry().run('T01', ctx)

    def test_analytic_ranking_is_deterministic_and_executable(self):
        config = self._config()
        first = self._run(config)
        second = self._run(config)
        self.assertEqual(first.status, TaskStatus.SUCCESS)
        self.assertEqual(first.diagnostics['simulations'], 0)
        self.assertEqual(first.diagnostics['winRate'], 0.5)
        self.assertEqual(first.diagnostics['ranking'], second.diagnostics['ranking'])
        self.assertEqual(first.diagnostics['lineup'], second.diagnostics['lineup'])
        for entry in first.diagnostics['ranking']:
            self.assertIsNotNone(catalog().for_character(entry['templateId']))
        self.assertIn(first.diagnostics['lineup'], self.ROSTER)

    def test_unexecutable_roster_fails_with_reason(self):
        result = self._run(self._config(), roster=[unexecutable_character()],
                           draft={'seat': 'P1'})
        self.assertEqual(result.status, TaskStatus.FAILURE)
        self.assertEqual(result.failureReason, 'NO_EXECUTABLE_CANDIDATE')

    def test_unexecutable_teammate_fails_with_reason(self):
        draft = dict(self.DRAFT, teammatePick=unexecutable_character())
        result = self._run(self._config(), draft=draft)
        self.assertEqual(result.status, TaskStatus.FAILURE)
        self.assertEqual(result.failureReason, 'TEAMMATE_NOT_EXECUTABLE')

    def test_simulation_loop_counts_wins_for_top_candidates(self):
        config = self._config(budgetMs=600000)
        with mock.patch.object(SelectTeamTask, '_simulate', return_value=1.0) as simulate:
            result = self._run(config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(simulate.call_count, 3)
        self.assertEqual(result.diagnostics['simulations'], 3)
        self.assertEqual(result.diagnostics['winRate'], 1.0)
        analytic_best = max(result.diagnostics['analytic'].values())
        self.assertGreater(result.estimatedValue, analytic_best)


class OpeningMulliganTests(unittest.TestCase):
    GROUPS = [
        [{'uid': 'c1', 'name': '杀'}, {'uid': 'c2', 'name': '闪'},
         {'uid': 'c3', 'name': '桃'}],
        [{'uid': 'c4', 'name': '无中生有'}, {'uid': 'c5', 'name': '五谷丰登'},
         {'uid': 'c6', 'name': '杀'}],
        [{'uid': 'c7', 'name': '桃'}, {'uid': 'c8', 'name': '闪'},
         {'uid': 'c9', 'name': '闪'}],
    ]

    def _ctx(self, groups, semantics=None):
        stub = _StubAdapter(semantics if semantics is not None else opening_semantics(3))
        return TaskContext(stub, object(), 'P1',
                           opening_observation(groups), make_config(), None)

    def test_selects_highest_opening_score(self):
        ctx = self._ctx(self.GROUPS)
        result = registry().get('T02').execute(ctx)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        expected = [scoring.opening_score(group, None, ctx.config)['score']
                    for group in self.GROUPS]
        best = max(range(len(expected)), key=lambda index: (expected[index], -index))
        self.assertEqual(best, 1)
        self.assertEqual(result.plan[0].optionId, f'answer:{best}')
        self.assertAlmostEqual(result.estimatedValue, expected[best], places=6)
        self.assertEqual(result.diagnostics['scores'][0]['index'], best)
        for entry in result.diagnostics['scores']:
            self.assertAlmostEqual(entry['score'], expected[entry['index']], places=6)

    def test_missing_candidates_is_blocked(self):
        ctx = self._ctx(None)
        result = registry().get('T02').execute(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.blockedReason, 'OPENING_CANDIDATES_MISSING')

    def test_real_play_position_has_no_opening_window(self):
        world, actor = position('play_skill', lambda: drive(
            1, lambda w, p, o, a: is_current_actor(o, p)
            and any(x['type'] == 'ACTIVATE_SKILL' for x in a)))
        ctx = make_context(world, actor)
        self.assertFalse(OpeningMulliganTask().precondition(ctx))


class RealPositionTaskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = catalog()
        cls.config = make_config()

    def test_t03_prepare_advances_phase(self):
        world, actor = position('prepare', lambda: drive(
            1, lambda w, p, o, a: o['phase']['phase'] == 'PREPARE'))
        ctx, result = run_task(world, actor, 'T03', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'ADVANCE_PHASE')
        self.assertIn('forced_action', result.steps)
        self.assertEqual(result.diagnostics['phase'], 'PREPARE')

    def test_t04_draw_keeps_hand_accounting(self):
        world, actor = position('draw', lambda: drive(
            1, lambda w, p, o, a: o['phase']['phase'] == 'DRAW'))
        ctx, result = run_task(world, actor, 'T04', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'ADVANCE_PHASE')
        self.assertGreaterEqual(result.diagnostics['handAfter'],
                                result.diagnostics['handBefore'])
        self.assertIn('verify_hand_accounting', result.steps)

    def test_t05_equips_equipment_with_positive_net(self):
        def finder():
            def predicate(world, pid, obs, actions):
                return (obs['phase']['phase'] == 'PLAY' and is_current_actor(obs, pid)
                        and any(x['type'] == 'USE_CARD'
                                and (x['parameters'] or {}).get('uid')
                                and any(card['uid'] == x['parameters']['uid']
                                        and card_category(card) in EQUIPMENT_CATEGORIES
                                        for card in own_hand(obs, pid))
                                for x in actions))
            return drive(1, predicate)
        world, actor = position('equip', finder)
        ctx, result = run_task(world, actor, 'T05', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'USE_CARD')
        equipment = {card['uid']: card for card in ctx.own_hand()
                     if card_category(card) in EQUIPMENT_CATEGORIES}
        self.assertIn(result.plan[0].cardIds[0], equipment)
        self.assertTrue(result.diagnostics['candidates'])
        self.assertGreater(result.estimatedValue, 0.0)

    def test_t06_draw_engine_uses_key_hit_probability(self):
        def finder():
            def predicate(world, pid, obs, actions):
                return (obs['phase']['phase'] == 'PLAY' and is_current_actor(obs, pid)
                        and use_card_named(actions, own_hand(obs, pid),
                                           {'无中生有', '五谷丰登'}))
            return drive(2, predicate)
        world, actor = position('draw_engine', finder)
        ctx, result = run_task(world, actor, 'T06', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'USE_CARD')
        self.assertIn(card_name(next(card for card in ctx.own_hand()
                                     if card['uid'] == result.plan[0].cardIds[0])),
                      {'无中生有', '五谷丰登'})
        candidate = result.diagnostics['candidates'][0]
        self.assertGreater(candidate['pHit'], 0.0)
        self.assertLessEqual(candidate['pHit'], 1.0)
        self.assertGreater(result.estimatedValue, 0.0)

    def test_t07_attacks_enemy_with_response_probability(self):
        def finder():
            def predicate(world, pid, obs, actions):
                return (obs['phase']['phase'] == 'PLAY' and is_current_actor(obs, pid)
                        and use_card_named(actions, own_hand(obs, pid),
                                           {'杀', '火杀', '雷杀'}))
            return drive(1, predicate)
        world, actor = position('attack', finder)
        ctx, result = run_task(world, actor, 'T07', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'USE_CARD')
        self.assertTrue(set(result.plan[0].targetIds) & set(ctx.enemies()))
        per_target = result.diagnostics['candidates'][0]['perTarget']
        self.assertTrue(per_target)
        for entry in per_target:
            self.assertGreater(entry['damageValue'], 0.0)
            self.assertLessEqual(entry['pHit'], 1.0)

    def test_t07_aoe_has_no_explicit_targets_but_hits_all_enemies(self):
        def finder():
            def predicate(world, pid, obs, actions):
                return (obs['phase']['phase'] == 'PLAY' and is_current_actor(obs, pid)
                        and use_card_named(actions, own_hand(obs, pid),
                                           {'南蛮入侵', '万箭齐发'}))
            return drive(2, predicate)
        world, actor = position('aoe', finder)
        ctx, result = run_task(world, actor, 'T07', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'USE_CARD')
        self.assertEqual(result.plan[0].targetIds, ())
        per_target = result.diagnostics['candidates'][0]['perTarget']
        self.assertEqual({entry['target'] for entry in per_target},
                         set(ctx.enemies()))

    def test_t08_control_rejects_ally_targets(self):
        def finder():
            def predicate(world, pid, obs, actions):
                return (obs['phase']['phase'] == 'PLAY' and is_current_actor(obs, pid)
                        and use_card_named(actions, own_hand(obs, pid),
                                           {'过河拆桥', '顺手牵羊'}))
            return drive(2, predicate)
        world, actor = position('control', finder)
        ctx, result = run_task(world, actor, 'T08', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'USE_CARD')
        self.assertTrue(set(result.plan[0].targetIds) & set(ctx.enemies()))
        self.assertFalse(set(result.plan[0].targetIds) & set(ctx.allies()))
        self.assertGreaterEqual(result.diagnostics['friendlyFireRejected'], 1)

    def test_t09_responds_in_window(self):
        def finder():
            def predicate(world, pid, obs, actions):
                kinds = {action['type'] for action in actions}
                return 'RESPOND' in kinds and 'PASS' in kinds
            return drive(1, predicate)
        world, actor = position('response', finder)
        ctx, result = run_task(world, actor, 'T09', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'RESPOND')
        own = {card['uid'] for card in ctx.own_hand()}
        self.assertTrue(set(result.plan[0].cardIds) <= own)
        self.assertIn('estimate_damage_and_death', result.steps)
        self.assertIn('compare_rescue_cost', result.steps)

    def test_t10_activates_skill_from_catalog(self):
        world, actor = position('play_skill', lambda: drive(
            1, lambda w, p, o, a: is_current_actor(o, p)
            and any(x['type'] == 'ACTIVATE_SKILL' for x in a)))
        ctx, result = run_task(world, actor, 'T10', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'ACTIVATE_SKILL')
        skill_ids = {skill['skillId'] for skill in ctx.skills_of(actor)}
        self.assertIn(result.plan[0].skillId, skill_ids)
        self.assertTrue(result.diagnostics['candidates'])
        self.assertEqual(result.diagnostics['blockedSkills'], [])

    def test_t10_pindian_window_selects_legal_answer(self):
        world, actor = position('pindian', _pindian_position)
        actions = world.legal_actions(actor)
        self.assertTrue(actions)
        self.assertTrue(all(action['type'] == 'CHOOSE' for action in actions))
        ctx, result = run_task(world, actor, 'T10', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'CHOOSE')
        self.assertTrue(result.plan[0].optionId.startswith('answer:'))
        self.assertIn('detect_resolution_window', result.steps)

    def test_t10_hidden_hand_choice_is_handled(self):
        world, actor = position('hidden_choice', _hidden_choice_position)
        ctx, result = run_task(world, actor, 'T10', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'CHOOSE')
        self.assertTrue(result.plan[0].optionId.startswith('answer:'))
        self.assertIn('"hidden_hand"', result.plan[0].optionId)

    def test_t10_unknown_skill_ir_is_blocked(self):
        raw = {'actor': 'P1', 'type': 'ACTIVATE_SKILL',
               'parameters': {'skill': 'unknown.skill'}, 'revision': 0}
        stub = _StubAdapter([to_semantic(raw, {'phase': 'PLAY'})])
        ctx = TaskContext(stub, object(), 'P1',
                          {'observerId': 'P1', 'phase': 'PLAY',
                           'publicState': {'identity': {},
                                           'players': {'P1': {'team': 0,
                                                              'template_id': 'x'}}},
                           'ownPrivateState': {'hand': []},
                           'deckConstraints': {}},
                          make_config(), catalog())
        result = registry().get('T10').execute(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.blockedReason, 'BLOCKED_SKILL_IR')
        self.assertEqual(result.diagnostics['blockedSkills'][0]['reason'],
                         'SKILL_NOT_IN_CATALOG')

    def test_t11_ends_play_phase(self):
        world, actor = position('play_skill', lambda: drive(
            1, lambda w, p, o, a: is_current_actor(o, p)
            and any(x['type'] == 'ACTIVATE_SKILL' for x in a)))
        ctx, result = run_task(world, actor, 'T11', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertEqual(result.plan[0].kind, 'END_PLAY_PHASE')

    def test_t11_discards_minimum_keep_value(self):
        def finder():
            def predicate(world, pid, obs, actions):
                player = obs['players'][pid]
                limit = (player.get('rules') or {}).get('hand_limit')
                if limit is None:
                    limit = player.get('hp') or 0
                return (obs['phase']['phase'] == 'DISCARD'
                        and (player.get('hand_count') or 0) > limit)
            return drive(1, predicate)
        world, actor = position('discard_excess', finder)
        ctx, result = run_task(world, actor, 'T11', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        intent = result.plan[0]
        self.assertEqual(intent.kind, 'DISCARD')
        excess = result.diagnostics['excess']
        self.assertGreater(excess, 0)
        self.assertEqual(len(intent.cardIds), excess)
        own = {card['uid'] for card in ctx.own_hand()}
        self.assertTrue(set(intent.cardIds) <= own)
        scores = scoring.keep_scores(ctx)
        legal_subsets = [set(semantic.cardIds)
                         for semantic in ctx.semantics_by_kind('DISCARD')
                         if len(semantic.cardIds) == excess]
        best = min(sum(scores[uid] for uid in subset) for subset in legal_subsets)
        self.assertAlmostEqual(result.diagnostics['discardScore'], best, places=6)
        self.assertEqual(result.diagnostics['keyCardConflicts'], [])

    def test_t11_finish_ends_turn(self):
        world, actor = position('finish', lambda: drive(
            1, lambda w, p, o, a: o['phase']['phase'] == 'FINISH'))
        ctx, result = run_task(world, actor, 'T11', self.config)
        self.assertEqual(result.status, TaskStatus.SUCCESS)
        self.assertIn(result.plan[0].kind, ('END_TURN', 'ADVANCE_PHASE'))
        self.assertEqual(result.diagnostics['phase'], 'FINISH')

    def test_preconditions_reject_wrong_phase(self):
        prepare, prepare_actor = position('prepare', lambda: drive(
            1, lambda w, p, o, a: o['phase']['phase'] == 'PREPARE'))
        prepare_ctx = make_context(prepare, prepare_actor)
        self.assertFalse(registry().get('T05').precondition(prepare_ctx))
        self.assertFalse(registry().get('T06').precondition(prepare_ctx))
        self.assertFalse(registry().get('T07').precondition(prepare_ctx))
        self.assertFalse(registry().get('T11').precondition(prepare_ctx))

        response, response_actor = position('response', lambda: drive(
            1, lambda w, p, o, a: 'RESPOND' in {x['type'] for x in a}
            and 'PASS' in {x['type'] for x in a}))
        response_ctx = make_context(response, response_actor)
        self.assertTrue(response_ctx.semantics_by_kind('RESPOND', 'PASS'))
        play_ctx = make_context(*position('play_skill', lambda: drive(
            1, lambda w, p, o, a: is_current_actor(o, p)
            and any(x['type'] == 'ACTIVATE_SKILL' for x in a))))
        self.assertFalse(registry().get('T09').precondition(play_ctx))
        self.assertFalse(registry().get('T02').precondition(play_ctx))


def _pindian_position():
    world, actor = drive(
        17, lambda w, p, o, a: p == 'P1' and o['phase']['phase'] == 'PLAY'
        and any(x['type'] == 'ACTIVATE_SKILL'
                and x['parameters'].get('skill') == 'ji.董卓.skill_1' for x in a),
        lineup=LINEUP_DONG_ZHUO)
    skill = next(action for action in world.legal_actions(actor)
                 if action['type'] == 'ACTIVATE_SKILL'
                 and action['parameters'].get('skill') == 'ji.董卓.skill_1')
    world.step(skill)
    return world, actor


def _hidden_choice_position():
    """火攻命中后从敌方隐藏手牌中选择一张牌的局面。"""
    world, actor = position('attack', lambda: drive(
        1, lambda w, p, o, a: o['phase']['phase'] == 'PLAY' and is_current_actor(o, p)
        and use_card_named(a, own_hand(o, p), {'火攻'})))
    fire = next(action for action in world.legal_actions(actor)
                if action['type'] == 'USE_CARD'
                and (action['parameters'] or {}).get('targets') == ['P2'])
    world.step(fire)
    for _ in range(20):
        actions = world.legal_actions(actor)
        if actions and all(action['type'] == 'CHOOSE' for action in actions):
            return world, actor
        for pid in list(world.players):
            extra = world.legal_actions(pid)
            if not extra:
                continue
            obs = world.observe(pid)
            world.step(extra[0] if len(extra) == 1 else choose_action(obs, extra)[0])
            break
        else:
            break
    raise AssertionError('未到达隐藏手牌选择窗口')


class RegistryIntegrationTests(unittest.TestCase):
    def test_registry_drives_segment_without_failures(self):
        world = GameWorld(list(LINEUP), seed=1)
        world.command('start_match')
        config = make_config()
        sim = adapter()
        statuses = {}
        tasks_hit = set()
        steps = 0
        while not world.match_state['ended'] and steps < 60:
            acted = False
            for pid in list(world.players):
                actions = world.legal_actions(pid)
                if not actions:
                    continue
                obs = world.observe(pid)
                ctx = TaskContext(sim, world, pid, sim.observe(world, pid), config,
                                  catalog(), seed=100 + steps, particle_count=2)
                result = registry().plan(ctx)
                statuses[result.status.value] = statuses.get(result.status.value, 0) + 1
                if result.status is TaskStatus.FAILURE:
                    self.fail(f'任务失败 step={steps} actor={pid} '
                              f'reason={result.failureReason} task={result.taskId}')
                if result.status is TaskStatus.BLOCKED:
                    self.fail(f'任务阻塞 step={steps} actor={pid} '
                              f'reason={result.blockedReason} task={result.taskId}')
                if result.taskId:
                    tasks_hit.add(result.taskId)
                concrete = None
                if result.status is TaskStatus.SUCCESS and result.plan:
                    semantic = ctx.semantic(result.plan[0].semanticId)
                    if semantic is not None:
                        concrete = sim.resolve_action(world, pid, semantic)
                if concrete is None:
                    concrete = actions[0] if len(actions) == 1 \
                        else choose_action(obs, actions)[0]
                world.step(concrete)
                acted = True
                break
            if not acted:
                break
            steps += 1
        self.assertGreaterEqual(steps, 40)
        self.assertEqual(set(statuses), {'SUCCESS'})
        self.assertGreaterEqual(len(tasks_hit), 6)
        replay = world.replay()
        self.assertEqual(replay.digest(), world.digest())
        self.assertEqual(len(replay.commands), len(world.commands))


class _ArmorContext:
    """只提供公开装备与牌堆花色比例的估值上下文。"""

    def __init__(self, armor=(), weapon=(), red=0.5, hands=None, actor='P1'):
        self.actor = actor
        self._armor = list(armor)
        self._weapon = list(weapon)
        self._red = red
        self._hands = dict(hands or {})

    def public_player(self, player_id):
        names = self._weapon if player_id == self.actor else self._armor
        return {'equipment': [{'name': name} for name in names]}

    def red_card_probability(self):
        return self._red

    def hand_count(self, player_id):
        return self._hands.get(player_id, 2)


class _Semantic:
    def __init__(self, card_ids):
        self.cardIds = tuple(card_ids)


class CombatArmorTests(unittest.TestCase):
    """公开攻防规则：命中率与伤害必须扣除防具，且武器可以突破。"""

    @staticmethod
    def _attributes(names, color='red', weapons=()):
        deck = {f'c{index}': {'name': name, 'effective': {'name': name,
                                                          'color': color}}
                for index, name in enumerate(names)}
        ctx = _ArmorContext(weapon=weapons)
        return scoring.attack_attributes(ctx, _Semantic(deck), deck)

    def test_tengjia_blocks_normal_slash_but_not_fire(self):
        attributes = self._attributes(['杀'], color='black')
        ctx = _ArmorContext(armor=['藤甲'])
        self.assertEqual(scoring.armor_mitigation(ctx, 'P2', attributes), 0.0)
        fire = self._attributes(['火杀'], color='red')
        self.assertEqual(scoring.armor_mitigation(ctx, 'P2', fire), 1.0)
        self.assertEqual(scoring.attack_damage(ctx, 'P2', fire), 2)

    def test_renwang_blocks_black_slash_only(self):
        ctx = _ArmorContext(armor=['仁王盾'])
        black = self._attributes(['杀'], color='black')
        red = self._attributes(['杀'], color='red')
        self.assertEqual(scoring.armor_mitigation(ctx, 'P2', black), 0.0)
        self.assertEqual(scoring.armor_mitigation(ctx, 'P2', red), 1.0)

    def test_bagua_adds_judge_dodge_probability(self):
        ctx = _ArmorContext(armor=['八卦阵'], red=0.6)
        attributes = self._attributes(['杀'], color='red')
        self.assertAlmostEqual(scoring.armor_mitigation(ctx, 'P2', attributes),
                               0.4)

    def test_qinggang_ignores_armor(self):
        ctx = _ArmorContext(armor=['藤甲'], weapon=['青釭剑'])
        attributes = self._attributes(['杀'], color='red', weapons=['青釭剑'])
        self.assertEqual(scoring.armor_mitigation(ctx, 'P2', attributes), 1.0)

    def test_guding_bonus_and_silver_lion_cap(self):
        ctx = _ArmorContext(weapon=['古锭刀'], hands={'P2': 0})
        self.assertEqual(scoring.attack_damage(ctx, 'P2', {'weapons': {'古锭刀'}}), 2)
        armor = _ArmorContext(armor=['白银狮子'], hands={'P2': 0})
        self.assertEqual(scoring.attack_damage(armor, 'P2', {'weapons': set()}), 1)
        self.assertEqual(
            scoring.attack_damage(armor, 'P2', {'weapons': {'古锭刀'}}), 1)


if __name__ == '__main__':
    unittest.main()
