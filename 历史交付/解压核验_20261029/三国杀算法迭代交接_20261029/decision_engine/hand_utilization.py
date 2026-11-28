"""Experimental hand conversion score: native facts and provisional comparison weights."""
from .key_resources import resource_groups

TRIAL_INSTRUCTION='''\n本次启用手牌利用规则试验。先比较团队获胜，再比较确认减员和己方生存风险，最后比较过程积分。过程参考：对敌有效伤害+3/血，我方有效回复+3/血，双方净牌差改善+1/牌，我方受伤或失血-3/血；减员在更高层比较，不与摸牌混成总分。有效过牌只按换掉当前无用途牌、改善可兑现资源加分，弃n摸n不能按n净赚。手牌兑现率只作同层辅助：打出不等于兑现，保留防御、救援、组合资源也有价值。不得为刷兑现率连续攻击反击目标或自伤再回复。hand_utilization_context给出已知成本、剩余用途、合法可用牌覆盖率；覆盖率不是实际兑现率。未知命中、抽牌和救援按分支比较，不凭空赋概率。'''


def hand_utilization_context(visible,candidates):
    actor=visible['actor'];hand=visible['visible_hands'].get(actor,[])
    owned={c['uid']:c for c in hand};usable=set();rows=[]
    for a in candidates:
        ids=set(a.get('subcards') or ([a['card_uid']] if a.get('card_uid') else [])) & set(owned)
        spends=a['type'] in {'use_card','play_card','recast_card','activate_skill','activate_equipment'} or a.get('context',{}).get('operation')=='discard_card' or (a['type']=='choose_cards' and visible['response_window'].get('trick_choice')=='fire_pay')
        paid=ids if spends else set()
        if spends and a.get('context',{}).get('operation')!='discard_card':usable.update(paid)
        remaining=[c for c in hand if c['uid'] not in paid]
        groups=resource_groups(visible['players'][actor].get('general_id'),remaining,[])
        retention={'dodge_cards':sum(c['name']=='闪' for c in remaining),
                   'rescue_peaches':sum(c['name']=='桃' for c in remaining),
                   'slash_cards':sum(c['name'] in {'杀','火杀','雷杀'} for c in remaining),
                   'alcohol_cards':sum(c['name']=='酒' for c in remaining),
                   'skill_resources':[{k:g[k] for k in ('resource','count')} for g in groups if g['count']]}
        row={'candidate_id':a['candidate_id'],'known_hand_cost':len(paid),'remaining_hand_count':len(remaining),
             'remaining_uses':retention,'realized_utilization':None,'conditional_process_points':[]}
        name=a.get('effective_card_name');targets=a.get('targets',[])
        if name in {'杀','火杀','雷杀'} and targets:
            sign=1 if targets[0] not in visible['team'] else -1
            damage=1+int(bool(visible.get('drunk',{}).get(actor)))
            row['conditional_process_points']=[{'condition':'命中，无额外伤害修正或技能收益','points':sign*3*damage-len(paid)},
                {'condition':'实体闪抵消，无其他触发','points':(1 if sign==1 else -1)-len(paid)}]
        elif name=='桃' and targets:
            p=visible['players'][targets[0]];healed=min(1,max(0,p['max_hp']-p['hp']))
            row['conditional_process_points']=[{'condition':'回复生效，无额外触发','effective_recovery':healed,'points':(3 if targets[0] in visible['team'] else -3)*healed-len(paid)}]
        elif name=='无中生有':row['conditional_process_points']=[{'condition':'生效摸两张，净增一牌','points':1},{'condition':'被无懈','points':-len(paid)}]
        elif a.get('source_skill')=='standard.sun_quan.skill_1' or a['type']=='recast_card':
            row['conditional_process_points']=[{'condition':'等量换牌，尚不知道牌质','net_card_points':0,'quality_points':None}]
        if retention['slash_cards'] and retention['alcohol_cards']:retention['alcohol_slash_bundle']=True
        rows.append(row)
    return {'version':'hand-utilization-trial/1','weights':{'effective_enemy_damage':3,'effective_ally_recovery':3,'net_card_advantage':1,'ally_hp_cost':-3},
            'priority_order':['团队获胜','确认减员与生存风险','过程积分','有效兑现率与剩余用途'],
            'hand_count_now':len(hand),'legal_cost_coverage':len(usable)/len(hand) if hand else 0,
            'candidate_hand_accounts':rows,'scope':'试验权重未经校准；仅一步条件账目，不是完整拓扑模拟或实际兑现率。'}
