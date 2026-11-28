"""Versioned pre-window IR cache; declarative conditions, never action scripts."""
from copy import deepcopy
from threading import RLock

from screen_bridge.pipeline_contracts import freeze, to_dict
from .precompute_scheduler import content_digest


class SkillChainCache:
    def __init__(self):
        self._entries = {}
        self._lock = RLock()

    def build(self, capabilities, template_ids, *, planner_version='local-planner/1.0'):
        templates = tuple(sorted(set(template_ids)))
        key = (capabilities.ruleset_version, planner_version, templates)
        with self._lock:
            if key in self._entries:
                return to_dict(self._entries[key])
        chains, unsupported = [], []
        for tid in templates:
            rows = capabilities.query(template_id=tid, executable_only=True)
            if not rows:
                unsupported.append(tid)
            for row in rows:
                if not row.get('executable') or row.get('execution_status') != 'EXECUTABLE':
                    raise ValueError('non-installed capability cannot enter executable chain')
                # Preserve the WHOLE reviewed record: costs, timing, branches,
                # counts, expiry and suspension links cannot be lost to compaction.
                chains.append({'chain_id': 'chain:' + content_digest(row),
                    'template_id': tid, 'skill_id': row['skill_id'],
                    'capability': deepcopy(row),
                    'material_conditions': deepcopy(row['card_needs']['requirements']),
                    'stage': 'PRE_WINDOW_CONDITIONAL', 'current_legal_action_ids': [],
                    'payoff_evaluation': 'NOT_IMPLEMENTED',
                    'opponent_information': {'status': 'UNKNOWN', 'response_assumed_absent': False},
                    'executable_script': False, 'legality_authority': 'GameWorld.legal_actions'})
        payload = {'schema_version': 'local-skill-chains/1.0',
            'ruleset_version': capabilities.ruleset_version, 'planner_version': planner_version,
            'templates': list(templates), 'unsupported_templates': unsupported, 'chains': chains,
            'semantics': 'CONDITIONAL_IR_NOT_LEGALITY_OR_PROVEN_PAYOFF',
            'model_api_calls': 0, 'window_first_seen_monotonic_ns': None}
        with self._lock:
            self._entries[key] = freeze(payload)
        return to_dict(freeze(payload))
