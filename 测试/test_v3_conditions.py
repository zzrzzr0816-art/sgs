import unittest
from 脚本.benchmark_world_models import base, give
from 世界模型 import GameWorld
from 世界模型.simulation_copy import simulation_world, branch
from 决策引擎.v3.conditions import capture, observe_transition, actions_for_goal, Goal


class ConditionGraphTests(unittest.TestCase):
    def test_public_state_hides_enemy_hand_and_reads_legal_actions(self):
        w = base()
        give(w, '杀')
        hidden = give(w, '闪', 'P2')
        digest = w.digest()
        state = capture(w, 'P1')
        self.assertEqual(state.get('HAND_COUNT', 'P2'), 1)
        self.assertIsNone(state.get('HAND_CARD', 'P2', hidden))
        self.assertEqual(state.get('RELATION', 'P2'), 'ENEMY')
        self.assertTrue(any(f.key.kind == 'LEGAL_ACTION' for f in state.facts.values()))
        self.assertEqual(w.digest(), digest)

    def test_observed_wine_transition_produces_condition_goal(self):
        w = base()
        uid = give(w, '酒')
        action = next(a for a in w.legal_actions('P1') if a['parameters'].get('uid') == uid)
        before = capture(w, 'P1')
        trial = branch(simulation_world(w), action)
        after = capture(trial, 'P1')
        edge = observe_transition(before, after, action)
        self.assertEqual(actions_for_goal([edge], Goal('WINE_BONUS', 'P1', 'GE', 1)), [edge])
        self.assertEqual(actions_for_goal([edge], Goal('WINE_BONUS', 'P1', 'GE', 2)), [])
        self.assertTrue(any(f.key.kind == 'HAND_CARD' and f.key.qualifier == uid for f in edge.prerequisites))
        self.assertEqual(w.players['P1'].wine_bonus, 0)

    def test_declared_absence_is_not_a_skipped_phase(self):
        w = GameWorld(['标/主/曹操', '万象/巽/庞德公', '标/主/曹操', '标/主/曹操'], seed=5, strict=True, card_rules=True)
        w.command('start_match')
        w.command('start_turn', player='P1')
        w.skip_phase('P1', 'JUDGE', skill='test.skill')
        w.command('start_phase', phase='PREPARE')
        w.command('end_phase')
        w.command('start_phase', phase='JUDGE')
        state = capture(w, 'P1', [])
        self.assertTrue(state.get('PHASE_DECLARED', 'P1', 'JUDGE'))
        self.assertEqual(state.get('PHASE_STATUS', 'P1', 'JUDGE'), 'SKIPPED')
        self.assertFalse(state.get('PHASE_DECLARED', 'P2', 'JUDGE'))
        self.assertIsNone(state.get('PHASE_STATUS', 'P2', 'JUDGE'))

    def test_not_observed_action_rejected(self):
        w = base()
        uid = give(w, '酒')
        action = next(a for a in w.legal_actions('P1') if a['parameters'].get('uid') == uid)
        state = capture(w, 'P1', [])
        with self.assertRaisesRegex(ValueError, 'action_not_in_captured'):
            observe_transition(state, state, action)


if __name__ == '__main__':
    unittest.main()


def test_backward_chains_require_world_revalidation():
    from 决策引擎.v3.conditions import backward_routes, action_key, ConditionKey
    w = base()
    slash = give(w, '杀')
    weapon = give(w, '青龙偃月刀')
    before = capture(w, 'P1')
    equip = next(a for a in w.legal_actions('P1') if a['parameters'].get('uid') == weapon)
    trial = branch(simulation_world(w), equip)
    after = capture(trial, 'P1')
    attack = next(a for a in trial.legal_actions('P1') if a['parameters'].get('uid') == slash and a['parameters'].get('targets') == ['P3'])
    key = ConditionKey('LEGAL_ACTION', 'P1', action_key(attack))
    assert key not in before.facts
    edge = observe_transition(before, after, equip)
    routes = backward_routes([edge], Goal('LEGAL_ACTION', 'P1', 'EQ', True, key.qualifier), before)
    assert routes and routes[0][0].action == equip


def test_loss_of_hp_is_not_damage_event():
    w = base()
    w.command('lose_hp', target='P2', amount=1)
    state = capture(w, 'P1', [])
    events = [f.value['event_type'] for f in state.facts.values() if f.key.kind == 'EVENT_OCCURRED']
    assert 'LOSE_HP' in events
    assert 'DAMAGE' not in events
