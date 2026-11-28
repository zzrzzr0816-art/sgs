"""Readiness report only. Never construct a GameWorld from visual defaults."""
from .pipeline_contracts import to_dict


def assess_world_readiness(state):
    required = ('hp', 'max_hp', 'alive', 'general_id', 'team', 'seat_id',
                'hand_count', 'equipment', 'judge_zone')
    missing = []
    for pid, fields in state.players.items():
        for key in required:
            field = fields.get(key, {})
            if field.get('status') != 'CONFIRMED' or field.get('value') is None:
                missing.append(f'{pid}.{key}')
    for key in ('turn', 'phase', 'window'):
        field = getattr(state, key)
        if field.get('status') != 'CONFIRMED' or field.get('value') is None:
            missing.append(key)
    contradictions = [to_dict(c) for c in state.card_constraints if c.get('status') == 'CONTRADICTION']
    return {'status': 'REJECTED' if missing or contradictions else 'PREPARED',
        'session_id': state.session_id, 'state_revision': state.revision,
        'ruleset_version': state.ruleset_version, 'missing': missing,
        'contradictions': contradictions, 'world_constructed': False,
        'reason': 'MISSING_OR_CONTRADICTORY_FACTS' if missing or contradictions else 'REQUIRES_RULES_AND_HIDDEN_STATE_ADAPTER'}
