import unittest
from 脚本.benchmark_world_models import base, clear, give
from 决策引擎.v3.team_rollout import rollout


def p4_to_p1_position():
    w = base()
    w.command('end_phase')
    w.command('end_turn')
    w.command('start_turn', player='P4')
    w.command('start_phase', phase='PLAY')
    clear(w)
    give(w, '杀', 'P4')
    dodge = give(w, '闪', 'P3')
    give(w, '杀', 'P1')
    weapon = give(w, '青龙偃月刀', 'P1')
    w.command('equip', player='P1', uid=weapon)
    return w, dodge


class TeamRolloutTests(unittest.TestCase):
    def test_teammate_consumes_response_before_next_ally_opportunity(self):
        world, dodge = p4_to_p1_position()
        original = world.digest()
        leaf, trace = rollout(world, world.players['P4'].team,
                              stop_actor='P1', focus='P3', max_steps=50)
        self.assertEqual(world.digest(), original)
        self.assertEqual(trace['status'], 'FRIENDLY_PLAY_REACHED')
        self.assertFalse(trace['truncated'])
        self.assertEqual((leaf.turn_state['actor'], leaf.phase_state['phase']), ('P1', 'PLAY'))
        self.assertTrue(any(a['actor'] == 'P4' and a['type'] == 'USE_CARD'
                            and a['parameters'].get('targets') == ['P3'] for a in trace['actions']))
        self.assertTrue(any(a['actor'] == 'P3' and a['type'] == 'RESPOND'
                            and a['parameters'].get('uid') == dodge for a in trace['actions']))
        self.assertEqual(leaf.locate(dodge)[0], 'DISCARD_PILE')
        self.assertTrue(any(a['type'] == 'USE_CARD' and a['parameters'].get('targets') == ['P3']
                            and leaf.cards[a['parameters']['uid']].printed_name in ('杀', '火杀', '雷杀')
                            for a in leaf.legal_actions('P1')
                            if isinstance(a['parameters'].get('uid'), str)))

    def test_step_budget_is_explicit(self):
        world, _ = p4_to_p1_position()
        leaf, trace = rollout(world, world.players['P4'].team,
                              stop_actor='P1', focus='P3', max_steps=1)
        self.assertEqual(trace['status'], 'STEP_LIMIT')
        self.assertTrue(trace['truncated'])
        self.assertEqual(trace['steps'], 1)
        self.assertEqual(leaf.turn_state['actor'], 'P4')


if __name__ == '__main__':
    unittest.main()
