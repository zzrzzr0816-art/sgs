"""Local lineup condition inventory; no fabricated synergy/win-rate scores."""
from collections.abc import Mapping
from copy import deepcopy

from .skill_chains import SkillChainCache


MATERIAL_ROLES = frozenset({'ACTIVE_SELECTION', 'ACTIVE_PRECONDITION',
    'CONVERSION_MATERIAL', 'TRIGGER_SELECTION', 'JUDGMENT_REPLACEMENT',
    'SKILL_PAYOFF_RESOURCE'})


def analyze_lineup(capabilities, assignments, team_by_actor, *, cache=None,
                   planner_version='local-planner/1.0'):
    """Partial draft assignments allowed. Unknown picks/hands remain unknown.

    Transfer links express only a potential resource channel, not gift commands
    or proof that a transfer/skill is legal in this window. Current IR is retained
    for each side of a link; exact target legality stays with GameWorld.
    """
    if not isinstance(assignments, Mapping) or not assignments:
        raise ValueError('explicit draft assignments required')
    if any(actor not in team_by_actor for actor in assignments):
        raise ValueError('explicit team for every assigned actor required')
    catalog = (cache or SkillChainCache()).build(capabilities, assignments.values(),
                                                planner_version=planner_version)
    actors = {actor: [c for c in catalog['chains'] if c['template_id'] == tid]
              for actor, tid in assignments.items()}
    transfers, counters = [], []
    for actor, own_chains in actors.items():
        for other, other_chains in actors.items():
            if actor == other:
                continue
            if team_by_actor[actor] != team_by_actor[other]:
                counters.append({'actor': actor, 'opponent': other,
                    'own_chain_ids': [c['chain_id'] for c in own_chains],
                    'opponent_chain_ids': [c['chain_id'] for c in other_chains],
                    'status': 'UNKNOWN_COUNTERPLAY', 'response_branches_pruned': False,
                    'requires': ['CURRENT_WINDOW', 'CURRENT_LEGAL_ACTIONS',
                                 'VISIBLE_RESOURCES', 'OPPONENT_RESPONSE_BRANCHES'],
                    'payoff_evaluation': 'NOT_IMPLEMENTED'})
                continue
            for source in own_chains:
                for need in source['material_conditions']:
                    if need['role'] != 'TRANSFER_RESOURCE':
                        continue
                    for target in other_chains:
                        for material in target['material_conditions']:
                            if material['role'] not in MATERIAL_ROLES:
                                continue
                            # Transfer here is HAND only; equipment-only costs
                            # cannot become an asserted immediate hand payoff.
                            zones = material['selector'].get('zones', ['HAND'])
                            if 'HAND' not in zones:
                                continue
                            transfers.append({'source_actor': actor, 'recipient_actor': other,
                                'source_chain_id': source['chain_id'],
                                'recipient_chain_id': target['chain_id'],
                                'transfer_requirement': deepcopy(need),
                                'recipient_requirement': deepcopy(material),
                                'status': 'CONDITIONAL_RESOURCE_CHANNEL',
                                'requires': ['VISIBLE_MATCHING_HAND_MATERIAL',
                                    'LEGAL_TRANSFER_TARGET_AND_TIMING', 'DEFENSE_RESERVE',
                                    'RECIPIENT_FUTURE_LEGAL_WINDOW'],
                                'mandatory': False, 'gift_command': False,
                                'net_team_card_gain': None, 'payoff_evaluation': 'NOT_IMPLEMENTED'})
    return {'schema_version': 'local-lineup/1.0', 'ruleset_version': capabilities.ruleset_version,
        'planner_version': planner_version, 'assignments': dict(assignments),
        'team_by_actor': {a: team_by_actor[a] for a in assignments}, 'catalog': catalog,
        'conditional_resource_channels': transfers, 'counterplay_branches': counters,
        'unknown': ['UNREVEALED_PICKS', 'INITIAL_HANDS', 'FUTURE_DRAWS', 'OPPONENT_RESPONSES'],
        'selected_assignment': None, 'strategy_payoff_evaluation': 'NOT_IMPLEMENTED',
        'model_api_calls': 0}
