import unittest
from 脚本.v3_match_benchmark import A, B, tasks, summarize, play_game
from 决策引擎.v2.vanilla_test.vanilla_roster import build_model_root


class BenchmarkTests(unittest.TestCase):
    def test_mirrored_seeds_and_opponents(self):
        rows = tasks(2, 40)
        self.assertEqual(len(rows), 8)
        for opponent in ('OLD', 'V2'):
            for seed in (40, 41):
                pair = [r for r in rows if r['opponent'] == opponent and r['seed'] == seed]
                self.assertEqual({tuple(r['v3_seats']) for r in pair}, {A, B})

    def test_unfinished_not_counted_as_draw_or_win(self):
        summary = summarize([
            {'opponent': 'OLD', 'terminal': False, 'v3_win': None, 'end_reason': 'ERROR', 'seed': 1, 'v3_seats': list(A)},
            {'opponent': 'OLD', 'terminal': True, 'v3_win': None, 'end_reason': 'TERMINAL_DRAW', 'seed': 1, 'v3_seats': list(B)},
            {'opponent': 'OLD', 'terminal': True, 'v3_win': True, 'end_reason': 'WIN', 'seed': 2, 'v3_seats': list(A)},
        ])['OLD']
        self.assertEqual((summary['wins'], summary['losses'], summary['terminal_draws'], summary['unfinished']), (1, 0, 1, 1))
        self.assertEqual(summary['win_rate_decisive_only'], 1)
        self.assertEqual(summary['terminal_score_draw_half'], 0.75)
        self.assertEqual(len(summary['mirrored_pairs']), 1)
        self.assertFalse(summary['mirrored_pairs'][0]['both_terminal'])

    def test_game_cap_reports_unfinished_and_no_skills(self):
        task = {'seed': 20261200, 'opponent': 'OLD', 'v3_seats': list(A)}
        game = play_game(task, build_model_root(), max_steps=12, v3_samples=1, v3_depth=1)
        self.assertEqual(game['end_reason'], 'STEP_LIMIT')
        self.assertFalse(game['terminal'])
        self.assertIsNone(game['v3_win'])
        self.assertEqual(game['isolation_problems'], [])
        self.assertEqual(game['errors'], [])


if __name__ == '__main__':
    unittest.main()
from types import SimpleNamespace
from 世界模型.core import Event
from 脚本.v3_match_benchmark import event_metrics


def event(eid, kind, source=None, target=None, parent=None, payload=None, card=None, skill=None):
    return Event(eid, kind, source, target, parent, '', payload or {}, {},
                 status='RESOLVED', card=card, skill=skill)


def test_event_metrics_separates_actual_outcomes_and_hp_loss():
    players = {'P1': SimpleNamespace(team=0), 'P2': SimpleNamespace(team=1),
               'P4': SimpleNamespace(team=0)}
    world = SimpleNamespace(players=players, events=[
        event('t', 'TURN_START', 'P1'),
        event('u', 'CARD_USE', 'P1', payload={'name': '杀', 'subcards': ['x']}),
        event('r', 'CARD_RESPONSE', 'P2', parent='u', payload={'name': '闪', 'subcards': ['y']}),
        event('d', 'DAMAGE', 'P1', 'P2', 'u', {'amount': 2, 'final_amount': 0, 'nature': 'NORMAL'}),
        event('h', 'HP_CHANGE', 'P2', 'P1', 'd', {'reason': 'lose_hp', 'actual_delta': -2}),
        event('heal', 'RECOVER', 'P1', 'P4', 'u', {'amount': 2, 'actual_amount': 1}),
        event('draw', 'DRAW', target='P1', parent='u', payload={'count': 2, 'drawn': ['z']}),
        event('move', 'CARD_MOVE', target='P1', payload={'to': ('HAND', 'P1', None), 'reason': 'gain', 'cards': ['q', 'p']}),
        event('skill', 'SKILL_ACTIVATE', 'P1', skill='test.skill'),
    ])
    rows = event_metrics(world)['seats']
    assert rows['P1']['card_use_own_turn'] == 1
    assert rows['P2']['response'] == 1
    assert rows['P1']['damage_enemy'] == 0
    assert rows['P1']['hp_loss_received'] == 2
    assert rows['P1']['heal_ally'] == 1
    assert rows['P1']['cards_drawn'] == 1
    assert rows['P1']['cards_gained_other'] == 2
    assert rows['P1']['skill_activations'] == 1
    assert rows['P1']['uses_with_observed_causal_outcome'] == 1
    assert rows['P2']['uses_without_observed_causal_outcome'] == 1
