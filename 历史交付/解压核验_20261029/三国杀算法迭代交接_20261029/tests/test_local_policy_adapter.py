from copy import deepcopy
import unittest
from unittest.mock import patch

from decision_engine.deadline import WindowDeadline, DeadlineExpired
from decision_engine.local_policy_adapter import LocalPolicyAdapter
from decision_engine.offline_play_cases import base, give, select
from decision_engine.play_policy import evaluate_play
from decision_engine.precompute_scheduler import action_id
from screen_bridge.pipeline_contracts import to_dict
from world_model.rule_capabilities import RuleCapabilities


class Clock:
    now = 100
    def __call__(self):
        return self.now


class LocalPolicyAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.caps = RuleCapabilities()

    def setUp(self):
        self.clock = Clock()
        self.adapter = LocalPolicyAdapter(self.caps, clock=self.clock)
        self.deadline = WindowDeadline(first_seen_ns=100, deadline_ns=1100, execution_reserve_ns=200)

    def args(self, w, actor='P1'):
        return dict(session_id='fixture-session', actor=actor, window_id='play-instance-1',
                    expected_templates={p: x.character.template_id for p, x in w.players.items()})

    def begin(self, w, actor='P1'):
        return self.adapter.begin(w, **self.args(w, actor), deadline=self.deadline)

    def test_two_real_world_positions_full_root_scoring_execution_and_replay(self):
        for case in ('draw_and_slash', 'recover_and_slash'):
            with self.subTest(case=case):
                w = base(); give(w, '杀')
                if case == 'draw_and_slash':
                    preferred = give(w, '无中生有')
                else:
                    w.command('lose_hp', target='P1', amount=1); preferred = give(w, '桃')
                before = w.digest()
                task = self.begin(w)
                result = self.adapter.evaluate(task)
                d = result.decision
                self.assertTrue(d.root_complete, to_dict(result.audit))
                self.assertEqual(d.evaluated_count, len(w.legal_actions('P1')))
                self.assertEqual(len(result.audit['root_rows']), d.evaluated_count)
                chosen = self.adapter.selected_action(task, result, w, **self.args(w))
                self.assertIsNotNone(chosen)
                self.assertEqual(chosen['parameters']['uid'], preferred)
                self.assertEqual(action_id(chosen), d.selected_action_id)
                self.assertIn(chosen, w.legal_actions('P1'))
                trial = deepcopy(w); trial.step(chosen)
                self.assertEqual(trial.digest(), trial.replay().digest())
                self.assertEqual(w.digest(), before)
                for row in result.audit['root_rows']:
                    self.assertIn('terms', row['assessment'])
                    self.assertIn('unknowns', row['assessment'])
                self.assertFalse(result.audit['guaranteed_profit'])
                self.assertFalse(d.coverage['global_optimum_proven'])

    def test_one_unassessed_root_rejects_every_partial_winner(self):
        w = base(); give(w, '杀')
        def unsupported(obs, actions):
            packet = evaluate_play(obs, actions)
            packet['candidates'][-1].update(status='UNASSESSED', score=None)
            packet['candidates'][-1]['unknowns'].append('UNSUPPORTED_FIXTURE')
            packet['complete_comparison'] = False
            return packet
        task = self.begin(w)
        with patch('decision_engine.local_policy_adapter.evaluate_play', side_effect=unsupported):
            result = self.adapter.evaluate(task)
        self.assertFalse(result.decision.root_complete)
        self.assertEqual(result.decision.evaluated_count, 0)
        self.assertIsNone(result.decision.selected_action_id)
        self.assertEqual(result.audit['failure_reason'], 'UNASSESSED_OR_UNPROJECTED_ROOTS')
        self.assertTrue(any(r['assessment']['status'] == 'UNASSESSED' for r in result.audit['root_rows']))
        self.assertFalse(self.adapter.commit(task, result, w, **self.args(w)))

    def test_missing_and_duplicate_evaluation_roots_rejected(self):
        w = base(); give(w, '杀')
        for mode in ('missing', 'duplicate'):
            def broken(obs, actions):
                packet = evaluate_play(obs, actions)
                if mode == 'missing': packet['candidates'].pop()
                else: packet['candidates'].append(deepcopy(packet['candidates'][0]))
                return packet
            with self.subTest(mode=mode):
                task = self.begin(w)
                with patch('decision_engine.local_policy_adapter.evaluate_play', side_effect=broken):
                    result = self.adapter.evaluate(task)
                self.assertIsNone(result.decision.selected_action_id)
                self.assertEqual(len(result.audit['root_rows']), len(w.legal_actions('P1')))
                self.assertFalse(self.adapter.commit(task, result, w, **self.args(w)))

    def test_unprojected_skill_node_is_not_complete_comparison(self):
        w = base(); give(w, '杀')
        def unprojected(obs, actions):
            packet = evaluate_play(obs, actions)
            packet['candidates'][-1]['unprojected_skill_nodes'] = ['SKILL_EFFECT:UNSUPPORTED_FIXTURE']
            packet['complete_skill_chain_projection'] = False
            return packet
        task = self.begin(w)
        with patch('decision_engine.local_policy_adapter.evaluate_play', side_effect=unprojected):
            result = self.adapter.evaluate(task)
        self.assertIsNone(result.decision.selected_action_id)
        self.assertFalse(self.adapter.commit(task, result, w, **self.args(w)))

    def test_late_evaluation_preparation_is_audit_only(self):
        w = base(); give(w, '杀')
        def late(obs, actions):
            packet = evaluate_play(obs, actions)
            self.clock.now = 900
            return packet
        task = self.begin(w)
        with patch('decision_engine.local_policy_adapter.evaluate_play', side_effect=late):
            result = self.adapter.evaluate(task)
        self.assertIsNotNone(result.audit['evaluation'])
        self.assertEqual(result.decision.evaluated_count, 0)
        self.assertEqual(result.audit['scheduler_stop_reason'], 'PLANNING_DEADLINE')
        self.assertIsNone(self.adapter.selected_action(task, result, w, **self.args(w)))

    def test_snapshot_preparation_also_uses_first_window_deadline(self):
        w = base(); observe = w.observe
        def slow(actor):
            result = observe(actor)
            self.clock.now = 900
            return result
        with patch.object(w, 'observe', side_effect=slow), self.assertRaises(DeadlineExpired):
            self.begin(w)

    def test_state_mutation_and_window_actor_session_change_reject(self):
        for change in ('world', 'actor', 'window', 'session', 'ruleset'):
            w = base(); give(w, '杀')
            task = self.begin(w); result = self.adapter.evaluate(task)
            kwargs = self.args(w)
            prior = self.caps.ruleset_version
            try:
                if change == 'world': give(w, '闪')
                elif change == 'actor': kwargs['actor'] = 'P2'
                elif change == 'window': kwargs['window_id'] = 'next-window'
                elif change == 'session': kwargs['session_id'] = 'different-session'
                else: self.caps.ruleset_version = 'changed-test-version'
                with self.subTest(change=change):
                    self.assertFalse(self.adapter.commit(task, result, w, **kwargs))
            finally:
                self.caps.ruleset_version = prior

    def test_same_canonical_id_but_different_full_action_content_rejects(self):
        w = base(); give(w, '杀')
        task = self.begin(w); result = self.adapter.evaluate(task)
        actions = w.legal_actions('P1')
        changed = deepcopy(actions)
        changed[0]['parameters']['test_content_change'] = True
        self.assertEqual(changed[0]['action_id'], actions[0]['action_id'])
        with patch.object(w, 'legal_actions', return_value=changed):
            self.assertFalse(self.adapter.commit(task, result, w, **self.args(w)))

    def test_inconsistent_observation_during_preparation_is_rejected(self):
        w = base(); observe = w.observe
        calls = []
        def unstable(actor):
            result = observe(actor)
            calls.append(True)
            if len(calls) > 1:
                result['players']['P1']['hp'] -= 1
            return result
        with patch.object(w, 'observe', side_effect=unstable), self.assertRaisesRegex(ValueError, 'snapshot'):
            self.begin(w)

    def test_each_evaluation_row_read_is_deadline_checked(self):
        w = base(); give(w, '杀')
        clock = self.clock
        class SlowRows(list):
            def __iter__(self):
                for index, row in enumerate(super().__iter__()):
                    if index == 1: clock.now = 900
                    yield row
        def slow_rows(obs, actions):
            packet = evaluate_play(obs, actions)
            packet['candidates'] = SlowRows(packet['candidates'])
            return packet
        task = self.begin(w)
        with patch('decision_engine.local_policy_adapter.evaluate_play', side_effect=slow_rows):
            result = self.adapter.evaluate(task)
        self.assertEqual(result.decision.evaluated_count, 0)
        self.assertEqual(result.audit['scheduler_stop_reason'], 'PLANNING_DEADLINE')
        self.assertFalse(self.adapter.commit(task, result, w, **self.args(w)))

    def test_no_ordinary_zhouyu_substitution_or_unknown_visual_world(self):
        w = base(); args = self.args(w)
        args['expected_templates']['P1'] = '谋/周瑜'
        with self.assertRaisesRegex(ValueError, 'template identity mismatch'):
            self.adapter.begin(w, **args, deadline=self.deadline)
        with self.assertRaisesRegex(ValueError, 'GameWorld'):
            self.adapter.begin({'players': {'status': 'UNKNOWN'}}, **args, deadline=self.deadline)

    def test_pending_response_is_explicitly_unsupported(self):
        w = base(); give(w, '杀'); give(w, '闪', 'P2')
        w.step(select(w, kind='USE_CARD', targets=['P2']))
        task = self.begin(w, 'P2')
        result = self.adapter.evaluate(task)
        self.assertEqual(result.audit['failure_reason'], 'UNSUPPORTED_WINDOW')
        self.assertIsNone(result.decision.selected_action_id)

    def test_old_rejected_commit_cannot_cancel_new_task(self):
        w = base(); give(w, '杀')
        old = self.begin(w); old_result = self.adapter.evaluate(old)
        fresh = self.begin(w); result = self.adapter.evaluate(fresh)
        self.clock.now = 900
        self.assertFalse(self.adapter.commit(old, old_result, w, **self.args(w)))
        self.clock.now = 100  # Fake clock rollback only to inspect cancellation isolation.
        self.assertTrue(self.adapter.commit(fresh, result, w, **self.args(w)))
