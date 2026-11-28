"""W04 动作语义测试。"""
import copy
import unittest

from 决策引擎.play_policy import choose_action
from 决策引擎.v2.adapter.action_adapter import (
    ResolutionStatus,
    resolve,
    semantic_id,
    to_semantic,
)
from 世界模型 import GameWorld

LINEUP = ['极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉']


def play_position(seed=17):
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
                return world, obs, actions
            world.step(actions[0] if len(actions) == 1 else choose_action(obs, actions)[0])
            break
        else:
            break
    raise AssertionError('未到达 P1 出牌阶段')


class ActionSemanticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world, cls.observation, cls.actions = play_position()

    def _first(self, kind):
        return next(a for a in self.actions if a['type'] == kind)

    def test_use_card(self):
        action = next(a for a in self.actions
                      if a['type'] == 'USE_CARD' and a['parameters']['targets'])
        semantic = to_semantic(action, self.observation)
        self.assertEqual(semantic.kind, 'USE_CARD')
        self.assertEqual(semantic.phaseId, 'PLAY')
        self.assertEqual(semantic.cardIds, (action['parameters']['uid'],))
        self.assertEqual(list(semantic.targetIds), list(action['parameters']['targets']))
        self.assertEqual(len(semantic.declaredCosts), 1)
        cost = semantic.declaredCosts[0]
        self.assertEqual(cost.resourceType, 'CARD')
        self.assertEqual(cost.resourceId, action['parameters']['uid'])
        self.assertTrue(cost.irreversible)

    def test_activate_skill(self):
        action = self._first('ACTIVATE_SKILL')
        semantic = to_semantic(action, self.observation)
        self.assertEqual(semantic.kind, 'ACTIVATE_SKILL')
        self.assertTrue(semantic.skillId.startswith('ji.'))
        self.assertEqual(list(semantic.cardIds), list(action['parameters'].get('cards', [])))
        self.assertEqual(len(semantic.declaredCosts), len(semantic.cardIds))

    def test_end_play_phase_has_no_cost(self):
        semantic = to_semantic(self._first('END_PLAY_PHASE'), self.observation)
        self.assertEqual(semantic.kind, 'END_PLAY_PHASE')
        self.assertEqual(semantic.cardIds, ())
        self.assertEqual(semantic.declaredCosts, ())

    def test_semantic_id_ignores_action_id_and_revision(self):
        action = self._first('USE_CARD')
        first = to_semantic(action, self.observation)
        changed = copy.deepcopy(action)
        changed['action_id'] = 'different-action-id'
        changed['revision'] = changed.get('revision', 0) + 99
        self.assertEqual(to_semantic(changed, self.observation).semanticId, first.semanticId)

    def test_semantic_id_ignores_parameter_key_order(self):
        action = self._first('USE_CARD')
        reordered = {
            'actor': action['actor'],
            'type': action['type'],
            'operation': action.get('operation'),
            'parameters': dict(reversed(list(action['parameters'].items()))),
            'revision': action.get('revision'),
        }
        self.assertEqual(to_semantic(action, self.observation).semanticId,
                         to_semantic(reordered, self.observation).semanticId)

    def test_resolve_across_different_hidden_worlds(self):
        other = copy.deepcopy(self.world)
        hand_p2 = other.zones[('HAND', 'P2', None)]
        hand_p3 = other.zones[('HAND', 'P3', None)]
        hand_p2[0], hand_p3[0] = hand_p3[0], hand_p2[0]
        other_observation = other.observe('P1')
        other_actions = other.legal_actions('P1')
        action = next(a for a in self.actions if a['type'] == 'USE_CARD')
        semantic = to_semantic(action, self.observation)
        result = resolve(semantic, other_actions, other_observation)
        self.assertEqual(result.status, ResolutionStatus.APPLICABLE)
        self.assertEqual(result.action['type'], action['type'])
        self.assertEqual(result.action['parameters']['uid'], action['parameters']['uid'])

    def test_rule_invalid_when_absent(self):
        missing = to_semantic(self._first('END_PLAY_PHASE'), self.observation)
        fake = type(missing)(
            semanticId=semantic_id('USE_CARD', 'PLAY', ['no-such-card'], None, None, ['P9']),
            kind='USE_CARD', cardIds=('no-such-card',), skillId=None, optionId=None,
            targetIds=('P9',), declaredCosts=(), phaseId='PLAY')
        result = resolve(fake, self.actions, self.observation)
        self.assertEqual(result.status, ResolutionStatus.RULE_INVALID)
        self.assertIsNone(result.action)

    def test_model_error_when_action_set_is_malformed(self):
        semantic = to_semantic(self._first('USE_CARD'), self.observation)
        result = resolve(semantic, [{'type': 5}, {'actor': None}], self.observation)
        self.assertEqual(result.status, ResolutionStatus.MODEL_ERROR)

    def test_invalid_action_structure_is_rejected(self):
        with self.assertRaises(Exception) as ctx:
            to_semantic({'type': 'USE_CARD', 'parameters': {}})
        self.assertEqual(getattr(ctx.exception, 'code', None), 'INVALID_ACTION')

    def test_choose_action_uses_answer_as_option(self):
        action = {'actor': 'P1', 'type': 'CHOOSE', 'operation': '_answer_choice',
                  'parameters': {'answer': {'reward': 'draw'}}, 'revision': 3}
        semantic = to_semantic(action, self.observation)
        self.assertEqual(semantic.kind, 'CHOOSE')
        self.assertIn('draw', semantic.optionId)
        self.assertEqual(semantic.declaredCosts, ())

    def test_discard_costs_are_irreversible(self):
        action = {'actor': 'P1', 'type': 'DISCARD', 'operation': 'move_cards',
                  'parameters': {'uids': ['c1', 'c2'], 'zone': 'DISCARD_PILE',
                                 'reason': 'discard', 'actor': 'P1'}, 'revision': 5}
        semantic = to_semantic(action, self.observation)
        self.assertEqual(semantic.cardIds, ('c1', 'c2'))
        self.assertEqual([cost.resourceId for cost in semantic.declaredCosts], ['c1', 'c2'])
        self.assertTrue(all(cost.irreversible for cost in semantic.declaredCosts))

    def test_hidden_hand_reference_becomes_position_token(self):
        action = {'actor': 'P1', 'type': 'SELECT_CARD', 'operation': 'choose_trick_card',
                  'parameters': {'player': 'P1', 'use_id': 'E000060',
                                 'uid': {'hidden_hand': {'owner': 'P2', 'index': 0}}},
                  'revision': 7}
        semantic = to_semantic(action, self.observation)
        self.assertEqual(semantic.cardIds, ('hidden:P2:0',))
        self.assertEqual(semantic.optionId, 'use:E000060')
        other = {'actor': 'P1', 'type': 'SELECT_CARD', 'operation': 'choose_trick_card',
                 'parameters': {'player': 'P1', 'use_id': 'E000060',
                                'uid': {'hidden_hand': {'owner': 'P2', 'index': 1}}},
                 'revision': 7}
        self.assertNotEqual(to_semantic(other, self.observation).semanticId,
                            semantic.semanticId)

    def test_malformed_hidden_hand_reference_is_rejected(self):
        for ref in ({'hidden_hand': {'owner': 'P2', 'index': -1}},
                    {'hidden_hand': {'owner': '', 'index': 0}},
                    {'hidden_hand': {'owner': 'P2'}},
                    {'hidden_hand': {'owner': 'P2', 'index': '0'}}):
            with self.subTest(ref=ref), self.assertRaises(Exception) as ctx:
                to_semantic({'actor': 'P1', 'type': 'SELECT_CARD',
                             'operation': 'choose_trick_card',
                             'parameters': {'uid': ref}, 'revision': 1},
                            self.observation)
            self.assertEqual(getattr(ctx.exception, 'code', None), 'INVALID_ACTION')



if __name__ == '__main__':
    unittest.main()
