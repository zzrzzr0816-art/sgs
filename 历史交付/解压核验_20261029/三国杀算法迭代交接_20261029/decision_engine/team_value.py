"""Observable team accounts, in native units; never guess hands or select actions."""
from .action_context import exchange_context

def team_accounts(visible,candidates):
    actor=visible['actor'];friends=visible['team'];players=visible['players']
    living=[p for p in visible['seat_order'] if players[p]['alive']]
    current=visible['current_player']
    if current in living:
        at=living.index(current);upcoming=living[at+1:]+living[:at+1]
    else:upcoming=living
    def side(p):return 'our_team' if p in friends else 'enemy_team'
    totals={s:{'hp':0,'hand_cards':0,'equipment_cards':0,'living_players':0} for s in ('our_team','enemy_team')}
    for p in living:
        row=totals[side(p)];row['hp']+=players[p]['hp']
        count=players[p].get('hand_count')
        if count is None and p in visible['visible_hands']:count=len(visible['visible_hands'][p])
        if count is None:row['hand_cards']=None
        elif row['hand_cards'] is not None:row['hand_cards']+=count
        row['equipment_cards']+=len(players[p].get('equipment',[]));row['living_players']+=1
    exchanges=[]
    contexts={r['candidate_id']:r for r in exchange_context(visible,candidates)}
    for a in candidates:
        row={'candidate_id':a['candidate_id'],'paid_cards':len(contexts[a['candidate_id']]['paid_cards'])}
        name=a.get('effective_card_name');target=(a.get('targets') or [None])[0]
        skill=a.get('source_skill')
        if name=='无中生有':
            row['branches']={'resolves':{'our_team_hand_delta':1},'nullified':{'our_team_hand_delta':-1}}
        elif name=='顺手牵羊' and target:
            row['branches']={'resolves':{'source_hand_delta':0,'target_zone_cards_delta':-1,'target_team':side(target)},
                             'nullified':{'source_hand_delta':-1}}
            row['note']='源方消耗顺手并获得一张牌；目标损失区域可能是手牌、装备或判定牌。同队转移不能计作团队净增牌。'
        elif name=='过河拆桥' and target:
            row['branches']={'resolves':{'source_hand_delta':-1,'target_zone_cards_delta':-1,'target_team':side(target)},
                             'nullified':{'source_hand_delta':-1}}
            row['note']='拆队友判定牌虽减少我方区域牌数，但可能解除控制；不能用牌数直接判断收益。'
        elif skill=='standard.huang_gai.skill_1':
            row['branches']={'survives':{'our_team_hp_delta':-1,'our_team_hand_delta':2},
                             'dies':'不摸两张；损失队员，救援和死亡效果须另计。'}
        elif skill=='standard.sun_quan.skill_1':
            row['note']='弃n摸n，所选区域总牌数净变化0；若弃装备，手牌增加与装备减少分别记账；不把n张新牌计作净赚n牌。'
        elif a['type']=='recast_card':row['branches']={'resolves':{'our_team_hand_delta':0}}
        exchanges.append(row)
    control_risks=[{'player':p,'team':side(p),'card':'乐不思蜀','next_normal_turn_index':upcoming.index(p),
                   'visible_hand_cards':len(visible['visible_hands'][p]) if p in visible['visible_hands'] else None,
                   'consequence':'若判定非红桃且未被解除或无懈，跳过出牌阶段；损失本回合手牌、技能及摸牌的转化机会，可能增加弃牌损失。解除高优先级，但不保证完整回合；已确定跳过的阶段不会被追溯恢复。'}
                  for p in living if any(c['name']=='乐不思蜀' for c in players[p].get('judgment',[]))]
    return {'public_totals':totals,'next_normal_turn_order':upcoming,'play_phase_control_risks':control_risks,
            'visible_teammate_hands':{p:h for p,h in visible['visible_hands'].items() if p!=actor},
            'candidate_accounts':exchanges,
            'comparison_dimensions':['团队存活与确定击杀','我方与敌方血量变化','双方手牌和装备变化',
                '控制解除或关键回合被跳过','队友出手前的敌方行动','救援成本与剩余防御','连环对双方的伤害'],
            'instructions':'账目保留血、牌、回合等原单位，不求固定兑换分。对每条方案分别核算成功与被响应两种团队后果；未知概率不填写数字。公开合计仅供记账，不能代替逐人血线和技能分析。队友可见牌并不等于可由当前玩家使用。'}
