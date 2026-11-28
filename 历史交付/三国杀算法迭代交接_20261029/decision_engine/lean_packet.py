"""Lossless candidate table plus focused visible rules for tactical model calls."""
from copy import deepcopy


def lean_decision_packet(packet):
    out={k:deepcopy(packet[k]) for k in ('decision_knowledge','conditional_route_context','visible_state','card_rules','confirmed_rule_supplements','response_focus','hand_combo_context','teammate_intents','previous_team_intent') if k in packet}
    out['skill_dossiers']=[{k:deepcopy(d[k]) for k in ('player','general_id','general','relation','skills','mechanism_notes','execution_supported') if k in d} for d in packet.get('skill_dossiers',[])]
    choices=packet['legal_candidates'];columns=sorted({k for a in choices for k in a})
    # Presence is explicit: absent and null values remain distinguishable.
    out['legal_candidate_table']={'columns':columns,'rows':[[[i,deepcopy(a[k])] for i,k in enumerate(columns) if k in a] for a in choices]}
    risk=packet.get('attack_risk_context',{})
    out['attack_risk_context']=deepcopy(risk)
    out['packet_scope']='候选表每行是一个完整合法动作；键缺失与null不同。技能原文与可见状态完整保留；收益由模型推理。'
    return out


def decode_candidate_table(table):
    return [{table['columns'][i]:deepcopy(v) for i,v in row} for row in table['rows']]
