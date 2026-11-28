"""Compact decision observation: retain complete skills and legal candidates."""
from copy import deepcopy

def compact_decision_packet(packet):
    keys=('decision_knowledge','conditional_route_context','visible_state','card_rules','skill_dossiers','legal_candidates',
          'teammate_intents','previous_team_intent','confirmed_rule_supplements',
          'response_focus','hand_combo_context','attack_risk_context','action_evaluation','team_benefit_accounts','key_resource_context','hand_utilization_context')
    out={k:deepcopy(packet[k]) for k in keys if k in packet}
    for dossier in out.get('skill_dossiers',[]):dossier.pop('strategy_hints',None)
    if 'action_evaluation' in out:out['action_evaluation']=compact_evaluation(out['action_evaluation'])
    if 'hand_utilization_context' in out:out['hand_utilization_context']=compact_hand_accounts(out['hand_utilization_context'])
    return out


def compact_evaluation(evaluation):
    """Deduplicate equal consequences; keep every legal identity and target."""
    import json
    out={k:deepcopy(v) for k,v in evaluation.items() if k!='candidate_evaluations'}
    identities=[];groups={}
    for row in evaluation['candidate_evaluations']:
        identities.append({k:row[k] for k in ('candidate_id','action_id','action_type','target_ids')})
        consequence={k:deepcopy(v) for k,v in row.items() if k not in {'candidate_id','action_id','direct_exchange','resource_accounts'}}
        key=json.dumps(consequence,sort_keys=True,ensure_ascii=False)
        if key not in groups:groups[key]={'candidate_ids':[],**consequence}
        groups[key]['candidate_ids'].append(row['candidate_id'])
    out['candidate_identities']=identities;out['consequence_groups']=list(groups.values())
    return out

def compact_hand_accounts(context):
    import json
    out={k:deepcopy(v) for k,v in context.items() if k!='candidate_hand_accounts'}
    groups={}
    for row in context['candidate_hand_accounts']:
        facts={k:deepcopy(v) for k,v in row.items() if k!='candidate_id'}
        key=json.dumps(facts,sort_keys=True,ensure_ascii=False)
        if key not in groups:groups[key]={'candidate_ids':[],**facts}
        groups[key]['candidate_ids'].append(row['candidate_id'])
    out['candidate_account_groups']=list(groups.values())
    return out
