"""Full-root local PLAY heuristic adapter for an existing trusted GameWorld.

No visual-to-world construction, template aliasing, provider or UI operations.
Unknown opponent responses remain uncertainty; unsupported evaluation blocks
the whole choice. Preparing the snapshot and score packet consumes the same
first-evidence deadline as candidate reads and submission.
"""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping
import time

from world_model import GameWorld
from screen_bridge.pipeline_contracts import Decision, ObservedState, freeze, to_dict
from .deadline import DeadlineExpired
from .play_policy import evaluate_play
from .precompute_scheduler import (PlanningContext, PrecomputeScheduler,
                                   WorkCancelled, action_id, content_digest)


class UnsupportedEvaluation(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PolicyTask:
    token: object
    observation: Mapping
    expected_templates: Mapping


@dataclass(frozen=True, slots=True)
class PolicyResult:
    decision: Decision
    audit: Mapping


class LocalPolicyAdapter:
    def __init__(self, capabilities, *, clock=time.monotonic_ns,
                 planner_version='local-play-adapter/1.0'):
        self.capabilities = capabilities
        self.clock = clock
        self.planner_version = planner_version
        self.scheduler = PrecomputeScheduler(clock)

    def _capture(self, world, *, session_id, actor, window_id, expected_templates, deadline):
        deadline.check(self.clock())
        if not isinstance(world, GameWorld) or not world.strict or world.authoring:
            raise ValueError('existing strict trusted GameWorld required; no visual defaults')
        if (not world.card_rules or not isinstance(expected_templates, Mapping)
                or set(expected_templates) != set(world.players)
                or any(not isinstance(t, str) or not t for t in expected_templates.values())):
            raise ValueError('exact expected template IDs required for all four players')
        version = self.capabilities.ruleset_version
        revision = len(world.commands)
        observation = world.observe(actor)
        deadline.check(self.clock())
        for pid, player in observation['players'].items():
            tid = expected_templates[pid]
            if player['template_id'] != tid:
                raise ValueError('template identity mismatch: ' + pid)
            rows = self.capabilities.query(template_id=tid, executable_only=True)
            if not rows or any(not r['executable'] for r in rows):
                raise ValueError('template not installed: ' + tid)
            if content_digest(world.templates[tid]) != rows[0]['runtime_evidence']['sha256']:
                raise ValueError('world template differs from capability snapshot: ' + tid)
            deadline.check(self.clock())
        actions = tuple(world.legal_actions(actor))
        if (observation['revision'] != revision or len(world.commands) != revision
                or any(a['revision'] != revision or a['actor'] != actor for a in actions)
                or self.capabilities.ruleset_version != version
                or content_digest(world.observe(actor)) != content_digest(observation)):
            raise ValueError('world changed during snapshot')
        # This is an algorithm-world snapshot, explicitly not a visual state.
        state = ObservedState(session_id=session_id, revision=revision,
            frame_id=f'world-observation:{revision}', players=observation['players'],
            ruleset_version=version, turn=observation['turn'], phase=observation['phase'],
            window={'instance_id': window_id, 'decision': observation.get('decision_window'),
                    'responses': observation['response_windows'], 'dying': observation['dying']},
            card_constraints=({'source': 'TRUSTED_RULE_WORLD',
                'observation_sha256': content_digest(observation),
                'expected_templates': dict(expected_templates)},))
        context = PlanningContext(state=state, actor=actor, window_id=window_id,
            planner_version=self.planner_version, legal_actions=actions, conditions={},
            invalidation_keys=('WORLD_OBSERVATION', 'WORLD_REVISION', 'RULESET',
                               'EXACT_TEMPLATES', 'CANONICAL_ACTION_CONTENT'))
        deadline.check(self.clock())
        return context, freeze(observation)

    def begin(self, world, *, session_id, actor, window_id, expected_templates, deadline):
        context, observation = self._capture(world, session_id=session_id, actor=actor,
            window_id=window_id, expected_templates=expected_templates, deadline=deadline)
        token = self.scheduler.begin(context, deadline)
        return PolicyTask(token, observation, freeze(expected_templates))

    def evaluate(self, task: PolicyTask):
        token, observation = task.token, to_dict(task.observation)
        actions = to_dict(token.context.legal_actions)
        audit = {'schema_version': 'local-policy-audit/1.0', 'evaluation': None,
            'failure_reason': None, 'root_rows': [], 'model_api_calls': 0,
            'guaranteed_profit': False, 'global_optimum_proven': False}
        prepared, scores = False, {}

        def score(action, work):
            nonlocal prepared
            work.check()
            if not prepared:
                if (observation['phase'].get('phase') != 'PLAY'
                        or observation.get('decision_window') or observation['response_windows']
                        or observation['dying']):
                    audit['failure_reason'] = 'UNSUPPORTED_WINDOW'
                    raise UnsupportedEvaluation('active PLAY only')
                packet = evaluate_play(observation, actions)
                audit['evaluation'] = packet  # Keep late/unsupported detail as audit only.
                work.check()
                rows = packet.get('candidates', [])
                by_id = {}
                for row in rows:
                    work.check()
                    cid = row.get('action_id')
                    if cid in by_id:
                        audit['failure_reason'] = 'DUPLICATE_EVALUATION_ROW'
                        raise UnsupportedEvaluation('duplicate canonical action ID')
                    by_id[cid] = row
                canonical_ids = [a['action_id'] for a in actions]
                if len(set(canonical_ids)) != len(actions) or set(by_id) != set(canonical_ids):
                    audit['failure_reason'] = 'EVALUATION_ROOT_SET_MISMATCH'
                    raise UnsupportedEvaluation('missing or extra evaluation roots')
                ranks = {cid: index for index, cid in enumerate(sorted(canonical_ids))}
                unsupported = []
                for canonical in actions:
                    work.check()
                    aid = action_id(canonical)
                    row = by_id[canonical['action_id']]
                    audit['root_rows'].append({'content_action_id': aid,
                        'canonical_action': canonical, 'assessment': row})
                    if (row.get('status') != 'ASSESSED' or row.get('score') is None
                            or row.get('unprojected_skill_nodes')
                            or row.get('skill_chain_projection_complete') is False):
                        unsupported.append(aid)
                    else:
                        scores[aid] = (row['score'], int(row['type'] == 'END_PLAY_PHASE'),
                                       -len(row['unknowns']), ranks[row['action_id']])
                if (unsupported or not packet.get('complete_comparison')
                        or packet.get('complete_skill_chain_projection') is False):
                    audit['failure_reason'] = 'UNASSESSED_OR_UNPROJECTED_ROOTS'
                    audit['unsupported_ids'] = unsupported
                    raise UnsupportedEvaluation('whole-root evaluation is incomplete')
                prepared = True
            work.check()
            return scores[action_id(action)]

        decision = self.scheduler.evaluate(token, score)
        audit['scheduler_stop_reason'] = decision.coverage['stop_reason']
        # If preparation never finished, retain an explicit row for every root.
        known = {r['content_action_id'] for r in audit['root_rows']}
        for canonical in actions:
            aid = action_id(canonical)
            if aid not in known:
                audit['root_rows'].append({'content_action_id': aid,
                    'canonical_action': canonical, 'assessment': {'status': 'UNASSESSED',
                        'terms': [], 'unknowns': ['PREPARATION_NOT_COMPLETED'], 'score': None}})
        return PolicyResult(decision, freeze(audit))

    def commit(self, task, result, world, *, session_id, actor, window_id, expected_templates):
        try:
            current, _ = self._capture(world, session_id=session_id, actor=actor,
                window_id=window_id, expected_templates=expected_templates, deadline=task.token.deadline)
        except (ValueError, DeadlineExpired, WorkCancelled):
            task.token.cancel('CURRENT_WORLD_REJECTED')
            return False
        return self.scheduler.commit(task.token, result.decision, current)

    def selected_action(self, task, result, world, *, session_id, actor, window_id, expected_templates):
        """Return a detached current canonical step; this does not execute it."""
        if not self.commit(task, result, world, session_id=session_id, actor=actor,
                           window_id=window_id, expected_templates=expected_templates):
            return None
        selected = next(to_dict(a) for a in task.token.context.legal_actions
                        if action_id(a) == result.decision.selected_action_id)
        try:
            task.token.check()
        except (DeadlineExpired, WorkCancelled):
            return None
        return selected
