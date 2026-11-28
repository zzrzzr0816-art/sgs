from dataclasses import replace
from threading import Event, Thread
import unittest

from decision_engine.deadline import WindowDeadline, DeadlineExpired
from decision_engine.precompute_scheduler import (
    PlanningContext, PrecomputeScheduler, WorkCancelled, action_id, conditions_hold)
from screen_bridge.pipeline_contracts import ObservedState, to_dict


class FakeClock:
    now = 100

    def __call__(self):
        return self.now


def context(**changes):
    state = ObservedState(session_id='s', revision=1, frame_id='f',
        players={f'P{i}': {'hp': {'status': 'CONFIRMED', 'value': 3}, 'hand': []}
                 for i in range(1, 5)}, ruleset_version='r', turn={}, phase={}, window={'id': 'w'})
    args = dict(state=state, actor='P1', window_id='w', planner_version='p',
        legal_actions=({'action_id': 'A0', 'actor': 'P1', 'type': 'PASS'},
                       {'action_id': 'A1', 'actor': 'P1', 'type': 'USE', 'materials': ['c1']}),
        conditions={}, invalidation_keys=('players', 'window'))
    args.update(changes)
    return PlanningContext(**args)


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.scheduler = PrecomputeScheduler(self.clock)
        self.context = context()
        self.deadline = WindowDeadline(first_seen_ns=100, deadline_ns=1100, execution_reserve_ns=200)

    def evaluate(self, scorer=lambda a, t: int(a['type'] == 'USE')):
        token = self.scheduler.begin(self.context, self.deadline)
        return token, self.scheduler.evaluate(token, scorer)

    def test_all_roots_scored_without_claiming_tree_completion(self):
        seen = []
        def score(a, token):
            seen.append(a)
            return int(a['type'] == 'USE')
        token, d = self.evaluate(score)
        self.assertEqual(len(seen), 2)
        self.assertTrue(d.root_complete)
        self.assertEqual(d.selected_action_id, action_id(seen[1]))
        self.assertFalse(d.coverage['strict_search_complete'])
        self.assertFalse(d.coverage['global_optimum_proven'])
        self.assertEqual(d.coverage['unevaluated_ids'], ())
        self.assertTrue(self.scheduler.commit(token, d, self.context))
        self.assertIs(self.scheduler.current_decision(self.context), d)

    def test_partial_roots_and_late_score_are_never_selected(self):
        def score(a, token):
            if a['type'] == 'USE':
                self.clock.now = 900
            return 999
        token, d = self.evaluate(score)
        self.assertEqual(d.evaluated_count, 1)
        self.assertEqual(d.coverage['unevaluated_ids'], (self.context.legal_action_ids[1],))
        self.assertEqual(d.coverage['stop_reason'], 'PLANNING_DEADLINE')
        self.assertIsNone(d.selected_action_id)
        self.assertFalse(d.root_complete)
        self.assertFalse(self.scheduler.commit(token, d, self.context))

    def test_cancel_inside_noncooperative_scorer_discards_its_result(self):
        def score(a, token):
            self.scheduler.cancel('CANCELLED_BY_TEST')
            return 9
        token, d = self.evaluate(score)
        self.assertEqual(d.evaluated_count, 0)
        self.assertEqual(d.coverage['stop_reason'], 'CANCELLED_BY_TEST')
        self.assertFalse(self.scheduler.commit(token, d, self.context))

    def test_old_worker_cannot_override_newer_commit(self):
        newer = []
        def old_score(a, token):
            new_token = self.scheduler.begin(self.context, self.deadline)
            result = self.scheduler.evaluate(new_token, lambda a, t: 1)
            self.assertTrue(self.scheduler.commit(new_token, result, self.context))
            newer.append(result)
            return 100
        old, d = self.evaluate(old_score)
        self.assertFalse(self.scheduler.commit(old, d, self.context))
        self.assertIs(self.scheduler.current_decision(self.context), newer[0])

    def test_real_worker_late_return_cannot_replace_current_commit(self):
        entered, release = Event(), Event()
        old = self.scheduler.begin(self.context, self.deadline)
        results, errors = [], []
        def score(a, token):
            entered.set()
            if not release.wait(2):
                raise RuntimeError('test release timeout')
            return 999
        def work():
            try:
                results.append(self.scheduler.evaluate(old, score))
            except Exception as exc:
                errors.append(exc)
        thread = Thread(target=work)
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            fresh = self.scheduler.begin(self.context, self.deadline)
            d = self.scheduler.evaluate(fresh, lambda a, t: 0)
            self.assertTrue(self.scheduler.commit(fresh, d, self.context))
        finally:
            release.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results[0].evaluated_count, 0)
        self.assertFalse(self.scheduler.commit(old, results[0], self.context))
        self.assertIs(self.scheduler.current_decision(self.context), d)

    def test_every_binding_change_invalidates(self):
        changed_players = to_dict(self.context.state.players)
        changed_players['P1']['hand'] = [{'track_id': 'new'}]
        variants = [
            replace(self.context, state=replace(self.context.state, session_id='other')),
            replace(self.context, state=replace(self.context.state, revision=2)),
            replace(self.context, state=replace(self.context.state, ruleset_version='r2')),
            replace(self.context, state=replace(self.context.state, players=changed_players)),
            replace(self.context, state=replace(self.context.state, window={'id': 'other'})),
            replace(self.context, planner_version='p2'),
            replace(self.context, actor='P2', legal_actions=({'actor': 'P2', 'type': 'PASS'},)),
            replace(self.context, window_id='new'),
            replace(self.context, conditions={'all': [{'op': 'EQ', 'path': ['revision'], 'value': 1}]}),
            replace(self.context, invalidation_keys=('phase',)),
        ]
        for current in variants:
            with self.subTest(binding=current.fingerprint):
                scheduler = PrecomputeScheduler(self.clock)
                token = scheduler.begin(self.context, self.deadline)
                d = scheduler.evaluate(token, lambda a, t: 1)
                self.assertFalse(scheduler.commit(token, d, current))
                self.assertIsNone(scheduler.current_decision(current))

    def test_same_old_id_with_changed_contents_is_different_action(self):
        actions = to_dict(self.context.legal_actions)
        actions[1]['materials'] = ['c2']
        current = replace(self.context, legal_actions=actions)
        token, d = self.evaluate()
        self.assertNotEqual(current.legal_action_ids[1], d.legal_action_ids[1])
        self.assertFalse(self.scheduler.commit(token, d, current))

    def test_action_order_change_does_not_invalidate_but_removal_does(self):
        token, d = self.evaluate()
        reordered = replace(self.context, legal_actions=tuple(reversed(self.context.legal_actions)))
        self.assertTrue(self.scheduler.commit(token, d, reordered))
        self.assertTrue(self.scheduler.invalidate(replace(self.context, legal_actions=self.context.legal_actions[:1])))
        with self.assertRaises(WorkCancelled):
            token.check()

    def test_cached_decision_expired_before_input_reserve_is_not_exposed(self):
        token, d = self.evaluate()
        self.assertTrue(self.scheduler.commit(token, d, self.context))
        self.clock.now = 900
        self.assertIsNone(self.scheduler.current_decision(self.context))

    def test_window_deadline_cannot_reset_on_replan(self):
        self.evaluate()
        for d in (WindowDeadline(first_seen_ns=101, deadline_ns=1101, execution_reserve_ns=200),
                  WindowDeadline(first_seen_ns=100, deadline_ns=1100, execution_reserve_ns=100)):
            with self.subTest(d=d), self.assertRaisesRegex(ValueError, 'reset'):
                self.scheduler.begin(self.context, d)

    def test_no_scorer_error_and_invalid_score_are_explicit(self):
        for scorer, reason in ((None, 'SCORER_REQUIRED'),
                               (lambda a, t: float('nan'), 'SCORER_ERROR:ValueError'),
                               (lambda a, t: 'high', 'SCORER_ERROR:ValueError')):
            with self.subTest(reason=reason):
                token, d = self.evaluate(scorer)
                self.assertEqual(d.coverage['stop_reason'], reason)
                self.assertEqual(d.evaluated_count, 0)
                self.assertIsNone(d.selected_action_id)
                self.assertFalse(self.scheduler.commit(token, d, self.context))

    def test_actual_structured_preconditions_fail_closed(self):
        good = {'all': [{'op': 'EQ', 'path': ['players', 'P1', 'hp', 'status'], 'value': 'CONFIRMED'},
                        {'op': 'IN', 'path': ['players', 'P1', 'hp', 'value'], 'value': [2, 3]}]}
        self.assertTrue(conditions_hold(self.context.state, good))
        bad = {'all': [{'op': 'EQ', 'path': ['players', 'P1', 'missing'], 'value': None}]}
        self.context = replace(self.context, conditions=bad)
        token, d = self.evaluate()
        self.assertEqual(d.coverage['stop_reason'], 'PRECONDITION_FAILED')
        self.assertFalse(self.scheduler.commit(token, d, self.context))

    def test_unknown_stale_and_candidate_values_cannot_satisfy_factual_prerequisite(self):
        predicate = {'all': [{'op': 'EQ', 'path': ['players', 'P1', 'hp', 'value'], 'value': 3}]}
        for status in ('UNKNOWN', 'CANDIDATE', 'STALE', 'PREDICTED'):
            players = to_dict(self.context.state.players)
            players['P1']['hp']['status'] = status
            state = replace(self.context.state, players=players)
            with self.subTest(status=status):
                self.assertFalse(conditions_hold(state, predicate))
        with self.assertRaises(ValueError):
            replace(self.context, conditions={'all': [{'op': 'CUSTOM_RULE', 'path': ['revision'], 'value': 1}]})

    def test_expired_start_and_empty_root_inventory(self):
        self.clock.now = 900
        with self.assertRaises(DeadlineExpired):
            self.scheduler.begin(self.context, self.deadline)
        self.clock.now = 100
        self.context = replace(self.context, legal_actions=())
        token, d = self.evaluate()
        self.assertEqual(d.legal_action_ids, ())
        self.assertIsNone(d.selected_action_id)
        self.assertEqual(d.coverage['stop_reason'], 'NO_LEGAL_ACTIONS')
        self.assertFalse(self.scheduler.commit(token, d, self.context))

    def test_snapshot_and_scorer_mutation_cannot_modify_bindings(self):
        raw = to_dict(self.context.legal_actions)
        ctx = replace(self.context, legal_actions=raw)
        before = ctx.fingerprint
        raw[0]['type'] = 'changed'
        self.assertEqual(ctx.fingerprint, before)
        self.context = ctx
        def score(a, t):
            a.clear()
            return 1
        _, d = self.evaluate(score)
        self.assertEqual(ctx.fingerprint, before)
        self.assertTrue(d.root_complete)

    def test_duplicate_actions_and_second_evaluation_rejected(self):
        with self.assertRaises(ValueError):
            replace(self.context, legal_actions=(self.context.legal_actions[0],) * 2)
        token, _ = self.evaluate()
        with self.assertRaises(ValueError):
            self.scheduler.evaluate(token, lambda a, t: 1)

    def test_real_gameworld_candidates_local_example_and_replay(self):
        from copy import deepcopy
        from decision_engine.offline_play_cases import base, give
        w = base(); give(w, '杀')
        before = w.digest()
        actions = w.legal_actions('P1')
        self.context = replace(self.context, legal_actions=actions)
        token, d = self.evaluate(lambda a, t: int(a['type'] == 'END_PLAY_PHASE'))
        self.assertEqual(d.evaluated_count, len(actions))
        self.assertTrue(self.scheduler.commit(token, d, self.context))
        chosen = next(a for a in actions if action_id(a) == d.selected_action_id)
        trial = deepcopy(w)
        trial.step(chosen)
        self.assertEqual(trial.digest(), trial.replay().digest())
        self.assertEqual(w.digest(), before)
