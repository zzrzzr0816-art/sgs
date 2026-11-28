"""Visible-only conditional consequences, with no scalar utility or guessed odds."""
from hashlib import sha256
import json
from .action_context import exchange_context
from .team_value import team_accounts
from .attack_risk import attack_risk_context


def semantic_action_id(action):
    identity={k:v for k,v in action.items() if k not in {'candidate_id','context'}}
    return 'ACTION_'+sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:20]


def evaluate_actions(visible,candidates,dossiers):
    exchanges={r['candidate_id']:r for r in exchange_context(visible,candidates)}
    accounts={r['candidate_id']:r for r in team_accounts(visible,candidates)['candidate_accounts']}
    risks=attack_risk_context(visible,candidates,dossiers)['enemy_counterattack_checks']
    rows=[]
    for action in candidates:
        cid=action['candidate_id'];name=action.get('effective_card_name')
        row={'candidate_id':cid,'action_id':semantic_action_id(action),
             'action_type':action['type'],'target_ids':action.get('targets',[]),
             'direct_exchange':exchanges[cid],'resource_accounts':accounts[cid],
             'branches':[],'risk_level':'UNASSESSED','safer_comparisons':[],
             'unknown_dimensions':['击杀概率','死亡概率','下一回合爆发','未覆盖技能链']}
        if name in {'杀','火杀','雷杀'}:
            damage=1+int(bool(visible.get('drunk',{}).get(visible['actor'])))
            row['branches']=[{'condition':'命中且无其他伤害修正','target_hp_delta':-damage},
                             {'condition':'被闪且无额外触发','target_hp_delta':0,'defense_consumed':'实体闪或防具虚拟闪，不能统一计为损失一牌'}]
            for risk in risks:
                if cid not in risk['slash_candidates'] or risk['nonlocked_skills_disabled']:continue
                # Empty hand with no Bagua cannot produce a dodge in this supported chain.
                if risk['enemy_public_hand_count']==0 and not risk['enemy_has_bagua']:continue
                row['branches'].append({'condition':'张角出闪后发动雷击，判定或改判为黑色',
                    'consequence':risk['conditional_consequence'],
                    'our_players_in_dying_range':risk['our_team_in_two_damage_dying_range'],
                    'rescue_cost':'另计可见救援；濒死不等于确定死亡','probability':None})
                row['risk_level']='HIGH_RISK' if risk['lethal_counter_risk'] else 'CONDITIONAL_COUNTERATTACK'
                row['safer_comparisons']=[c for ids in risk['other_enemy_attack_candidates'].values() for c in ids]
        elif action['type']=='end_play_phase':
            row['branches']=[{'condition':'结束出牌','consequence':'保留当前资源，随后按体力弃牌；放弃本轮主动压力'}]
            row['risk_level']='NO_NEW_ATTACK_CHAIN'
        rows.append(row)
    return {'candidate_evaluations':rows,'dominance':[],
            'scope':'一至两层条件展开；未覆盖的技能与伤害修正保持未知。HIGH_RISK是条件濒死风险，不是死亡概率。',
            'safety_gate':'HIGH_RISK选择必须说明承担风险的收益并比较替代动作；未知命中率和不同目标技能不支持硬判支配。'}


def validate_consistency(result,action,visible,evaluation):
    """Reject mechanically detectable contradictions; prose is not a semantic oracle."""
    extended={'chosen_action_id','action_type','target_ids','avoid_actions'}
    if extended & set(result):
        if not extended <= set(result):raise ValueError('incomplete_action_confirmation')
        if (result['chosen_action_id']!=semantic_action_id(action) or
            result['action_type']!=action['type'] or result['target_ids']!=action.get('targets',[])):
            raise ValueError('decision_action_mismatch')
        if not isinstance(result['avoid_actions'],list) or any(not isinstance(x,str) for x in result['avoid_actions']):
            raise ValueError('invalid_avoid_actions')
        aliases={key:r['action_id'] for r in evaluation['candidate_evaluations'] for key in (r['action_id'],r['candidate_id'])}
        if any(x not in aliases for x in result['avoid_actions']):raise ValueError('invalid_avoid_action_id')
        if result['chosen_action_id'] in [aliases[x] for x in result['avoid_actions']]:raise ValueError('decision_self_contradiction')
    if action.get('effective_card_name') in {'杀','火杀','雷杀'}:
        reason=result['reason_short'].replace(' ','')
        for target in action.get('targets',[]):
            aliases=[target,visible['players'][target].get('general_id','').split('.')[-1]]
            aliases+=['张角'] if any('张角' in a for a in aliases) else []
            if any(prefix+alias in reason for alias in aliases if alias for prefix in ('不要杀','不杀','避免杀','不攻击','不要攻击','避免攻击','不应杀')):
                raise ValueError('decision_reason_action_contradiction')
