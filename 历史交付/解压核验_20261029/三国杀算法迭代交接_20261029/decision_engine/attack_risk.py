"""Counterattack facts from public observations, never hidden opponent hands."""
JIAO='boundary.界张角'

def attack_risk_context(visible,candidates,dossiers):
    actor=visible['actor'];team=visible['team'];players=visible['players']
    rows=[]
    for dossier in dossiers:
        pid=dossier['player'];p=players[pid]
        if pid in team or dossier.get('general_id')!=JIAO or not dossier.get('execution_supported'):
            continue
        attacks=[a['candidate_id'] for a in candidates if pid in a.get('targets',[]) and
                 a.get('effective_card_name') in {'杀','火杀','雷杀'}]
        if not attacks:continue
        recent=visible.get('public_history',[])
        leiji=sum(e.get('actor')==pid and e.get('source_skill')==JIAO+'.skill_1' and
                  e.get('timing_id')=='skill_triggered' for e in recent)
        replacements=sum(e.get('actor')==pid and e.get('source_skill')==JIAO+'.skill_2' and
                         e.get('timing_id')=='card_played' for e in recent)
        equipment=p.get('equipment',[])
        armor=any(c.get('name')=='八卦阵' for c in equipment)
        black_equipment=[c['name'] for c in equipment if c.get('suit') in {'spade','club'}]
        count=p.get('hand_count')
        disabled=bool(p.get('turn_disabled_nonlocked'))
        vulnerable=[s for s in team if players[s].get('alive') and players[s]['hp']<=2]
        other_attacks={other:[a['candidate_id'] for a in candidates if other in a.get('targets',[]) and
                             a.get('effective_card_name') in {'杀','火杀','雷杀'}]
                       for other in players if other not in team and other!=pid and players[other].get('alive')}
        rows.append({'target':pid,'slash_candidates':attacks,
            'attacker_hp':players[actor]['hp'],'our_team_hp':{s:players[s]['hp'] for s in team},
            'enemy_public_hand_count':count,'enemy_has_bagua':armor,
            'enemy_public_black_equipment':black_equipment,'nonlocked_skills_disabled':disabled,
            'recent_observed_leiji':leiji,'recent_observed_guidao':replacements,
            'resource_uncertainty':'敌方手牌身份未知；观察到一次出闪或改判不能认定已无其他闪或黑牌。记录仅覆盖近期公开历史，不能当完整次数上限。',
            'conditional_consequence':('当前公开状态标注非锁定技能失效，不把雷击当可发动；防御仍按实际状态核验。' if disabled else
                '杀被闪后，张角可雷击我方任一合法角色；黑桃2雷伤，梅花回复张角1并造成1雷伤，红色无此收益。合法鬼道可用黑色手牌或装备改判并获得原判定牌。雷击不能用闪或无懈抵消。八卦生成的闪也能触发；手牌为0也不能据此忽略八卦。'),
            'lethal_counter_risk':not disabled and bool(vulnerable),
            'our_team_in_two_damage_dying_range':vulnerable if not disabled else [],
            'other_enemy_attack_candidates':{s:ids for s,ids in other_attacks.items() if ids},
            'team_survival_check':'雷击不一定打出杀者，也可选其队友。若我方有人不超过2血，首次出杀被闪就可能令其濒死；桃等救援另算，不能因出杀者满血而认为试探安全，也不能假定受反击后总能停手止损。必须先比较攻击其他敌人会不会避免这一反击。',
            'compare_before_attacking':'先比较杀可能命中带来的收益、被闪后的团队反伤与敌方回复／换牌收益，再比较先拆顺、攻击另一敌将或停手。已经触发过雷击后重新评估，不把咆哮或逼闪本身当正收益。装备强制命中也不自动消除已经出闪触发的技能。若仍选杀张角，摘要须说明为何这次收益足以承担反击。'})
    return {'enemy_counterattack_checks':rows,
            'scope':'公开条件的风险说明，没有虚构闪概率，没有禁止任何合法目标。'}
