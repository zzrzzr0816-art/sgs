import copy
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from decision_engine.maximum_gain_search import MaximumGainSearch, SearchIncomplete
from decision_engine.offline_play_cases import base, give, hp, select, cases
from decision_engine.offline_play_oracle import SettlementOracle


class MaximumGainTests(unittest.TestCase):
    def fixture_search(self, **kwargs):
        return MaximumGainSearch(information_mode='FIXTURE_COMPLETE_STATE', max_nodes=10000, **kwargs)

    def test_full_candidates_have_independent_exact_oracle_values(self):
        w = base(); hp(w, 'P2', 2); give(w, '杀'); give(w, '酒')
        search = self.fixture_search(extra_actions=1, finish_discard=False)
        action, report = search.choose(w, 'P1')
        expected = SettlementOracle().evaluate(w, 'P1', extra_actions=1)
        values = {r['action']['action_id']: r['value'] for r in expected}
        self.assertEqual(len(values), report['evaluated_candidates'])
        for row in report['rankings']:
            self.assertEqual(row['value'], values[row['action']['action_id']])
        self.assertEqual(report['selected_value'], max(values.values()))
        self.assertEqual(action, report['selected_action'])

    def test_no_family_pruning_or_heuristic_scorer_is_called(self):
        w = base('孙权'); give(w, '杀'); give(w, '闪'); give(w, '桃')
        with patch('decision_engine.aggressive_resource_search.AggressiveResourceSearch.hint', side_effect=AssertionError('heuristic_called')):
            action, report = self.fixture_search(extra_actions=0).choose(w, 'P1')
        self.assertEqual(report['evaluated_candidates'], len(w.legal_actions('P1')))
        self.assertFalse(report['heuristic_fallback'])
        self.assertIn(action, w.legal_actions('P1'))

    def test_tiny_budget_returns_no_action_instead_of_partial_winner(self):
        w = base(); give(w, '杀'); before = w.digest()
        search = MaximumGainSearch(information_mode='FIXTURE_COMPLETE_STATE', max_nodes=1, extra_actions=1)
        with self.assertRaises(SearchIncomplete) as caught:
            search.choose(w, 'P1')
        report = caught.exception.report
        self.assertIsNone(report['selected_action'])
        self.assertFalse(report['search_complete'])
        self.assertEqual(report['cutoff_reason'], 'NODE_LIMIT')
        self.assertEqual(w.digest(), before)

    def test_terminal_always_precedes_card_or_hp_gain(self):
        w = base(); hp(w, 'P3', 0); hp(w, 'P2', 1); slash = give(w, '杀'); give(w, '无中生有')
        action, report = self.fixture_search(extra_actions=0).choose(w, 'P1')
        self.assertEqual(action['parameters']['uid'], slash)
        self.assertEqual(report['selected_value'][0], 1)

    def test_discard_is_resolved_at_end_of_play(self):
        w = base(); hp(w, 'P1', 1)
        give(w, '闪'); give(w, '闪'); give(w, '无懈可击')
        _, report = self.fixture_search(extra_actions=0).choose(w, 'P1')
        end = next(r for r in report['rankings'] if r['action']['type'] == 'END_PLAY_PHASE')
        raw = self.fixture_search(extra_actions=0).objective(w, 0)
        self.assertEqual(end['value'][2], raw[2] - 2)

    def test_principal_variation_executes_and_replays_without_mutation(self):
        case = next(c for c in cases() if c['case_id'] == 'counter_damage_self_rescue_saves_card')
        w = case['world']; before = w.digest()
        action, report = self.fixture_search(extra_actions=0).choose(w, case['actor'])
        self.assertEqual(action['parameters']['answer'], 'damage')
        trial = copy.deepcopy(w)
        for item in report['selected_plans'][0]['sequence']:
            trial.step(item)
        self.assertEqual(trial.digest(), trial.replay().digest())
        self.assertEqual(w.digest(), before)

    def test_public_sampling_choice_invariant_under_hidden_assignment(self):
        w = base(); give(w, '杀'); give(w, '闪', 'P2'); give(w, '桃', 'P3')
        other = copy.deepcopy(w)
        a, b = ('HAND', 'P2', None), ('HAND', 'P3', None)
        other.zones[a], other.zones[b] = other.zones[b], other.zones[a]
        other.zones[('DRAW_PILE', None, None)].reverse()
        search = MaximumGainSearch(samples=2, extra_actions=0, max_nodes=10000)
        choice, report = search.choose(w, 'P1')
        second, again = search.choose(other, 'P1')
        self.assertEqual(choice, second)
        self.assertEqual(report['selected_value'], again['selected_value'])
        self.assertEqual([r['scenario_values'] for r in report['rankings']], [r['scenario_values'] for r in again['rankings']])
        self.assertEqual(report['candidate_count'], report['evaluated_candidates'])

    def test_pending_opaque_card_mapping_uses_sample_not_real_uid(self):
        from world_model.agent_api import encoded
        w = base('司马懿'); give(w, '桃', 'P2'); give(w, '闪', 'P2')
        # A mapping can exist in a suspended optional selection. Bind it using
        # canonical opaque coordinates independently of the actual hidden UID.
        ref = {'hidden_hand': {'owner': 'P2', 'index': 0}}
        fake = {'options': [{'mapping': {encoded(ref): w.cards_in('P2', '手牌')[0]}}]}
        sampled = copy.deepcopy(w); sampled._agent_pending = fake
        sampled.zones[('HAND', 'P2', None)].reverse()
        with patch('decision_engine.aggressive_resource_search.AggressiveResourceSearch.sample_worlds', return_value=([sampled], {})):
            worlds, _ = MaximumGainSearch().scenarios(w, 'P1')
        self.assertEqual(worlds[0]._agent_pending['options'][0]['mapping'][encoded(ref)], worlds[0].cards_in('P2', '手牌')[0])
        self.assertNotEqual(worlds[0]._agent_pending['options'][0]['mapping'][encoded(ref)], w.cards_in('P2', '手牌')[0])

    def test_algorithm_cli_defaults_to_public_and_does_not_load_provider(self):
        from decision_engine.algorithm import main
        result = io.StringIO()
        with redirect_stdout(result):
            status = main(['--case', 'finish_before_drawing', '--extra-actions', '0', '--samples', '1'])
        report = json.loads(result.getvalue())
        self.assertEqual(status, 0)
        self.assertEqual(report['search']['information_mode'], 'PUBLIC_SAMPLES')
        self.assertEqual(report['search']['model_api_calls'], 0)
        self.assertEqual(report['network']['successful_network_connections'], 0)

    def test_default_search_finishes_play_window_instead_of_one_step_hint(self):
        w = base(); hp(w, 'P3', 0); hp(w, 'P2', 2)
        wine = give(w, '酒'); give(w, '杀')
        action, report = self.fixture_search().choose(w, 'P1')
        self.assertEqual(action['parameters']['uid'], wine)
        self.assertIsNone(report['extra_actions'])
        self.assertEqual(report['planning_scope'], 'CURRENT_PLAY_WINDOW_THROUGH_DISCARD')
        self.assertEqual(report['selected_value'][0], 1)
        self.assertTrue(report['search_complete'])

    def test_legacy_cli_no_longer_starts_a_model_by_default(self):
        from decision_engine.__main__ import main
        from decision_engine.model_policy import AIConfig
        with patch.object(AIConfig, 'from_env', side_effect=AssertionError('model_config_loaded')):
            with patch('sys.argv', ['sgs-advisor']), patch('sys.stdin', io.StringIO('{}')), redirect_stdout(io.StringIO()):
                main()

    def test_public_pending_played_response_is_preserved_for_axe_transaction(self):
        case = next(c for c in cases() if c['case_id'] == 'axe_pays_materials_for_finish')
        world = case['world']
        actor = case['actor']
        search = MaximumGainSearch(extra_actions=0, samples=3)
        scenarios, belief = search.scenarios(world, actor)
        declared = belief['transaction_constraints']['declared_hand_materials']['P2']
        self.assertTrue(declared)
        self.assertTrue(all(set(declared) <= set(s.cards_in('P2', '手牌')) for s in scenarios))
        action, report = search.choose(world, actor)
        self.assertEqual(action['type'], 'CHOOSE')
        self.assertTrue(report['search_complete'])

    def test_public_revealed_judgment_is_not_resampled_as_a_different_card(self):
        case = next(c for c in cases() if c['case_id'] == 'revealed_judgment_guidao_counterkill')
        world, actor = case['world'], case['actor']
        revealed = world.observe(actor)['current_event']['data']['revealed_card']['uid']
        search = MaximumGainSearch(extra_actions=0, samples=3)
        scenarios, belief = search.scenarios(world, actor)
        self.assertTrue(all(s.zones[('DRAW_PILE', None, None)][0] == revealed for s in scenarios))
        self.assertIn({'index': 0, 'uid': revealed}, belief['transaction_constraints']['revealed_draw_positions'])
        action, report = search.choose(world, actor)
        self.assertEqual(action['type'], 'CHOOSE')
        self.assertTrue(report['search_complete'])

    def test_replay_request_restores_the_same_rule_state(self):
        from decision_engine.algorithm import replay_request
        case = next(c for c in cases() if c['case_id'] == 'wine_then_slash_finish')
        world = case['world']
        restored, actor = replay_request({'schema_version': 'world-search-request/1.0',
                                         'templates': world.initial_templates, 'seed': 17,
                                         'commands': world.commands, 'actor': case['actor']})
        self.assertEqual(restored.digest(), world.digest())
        self.assertEqual(restored.observe(actor), world.observe(actor))


if __name__ == '__main__':
    unittest.main()
