"""Visible skill resources and opportunity costs; no scores or mandatory keeps."""
from .boundary_skills import JIAO,ZHEN

SP='limited.SP赵云'
SP_HASH='26c027c231b1dbda13b442f2a95377c6149f5cf09f0a0361dece25c577bbb06d'

def resource_groups(gid,hand,equipment):
    groups=[]
    def add(key,purpose,cards):
        groups.append({'resource':key,'purpose':purpose,'card_uids':[c['uid'] for c in cards],'count':len(cards)})
    if gid==JIAO:
        add('leiji_trigger','自己的闪可触发雷击；不能替队友出闪。',[c for c in hand if c['name']=='闪'])
        black=[c for c in hand+equipment if c.get('suit') in {'spade','club'}]
        add('guidao_black','鬼道黑牌改判资源，手牌和装备均可；梅花雷击回复1并伤害1。',black)
        spades=[c for c in black if c.get('suit')=='spade']
        add('leiji_two_damage','黑桃鬼道可将雷击判定改为2点雷伤，点数不限；须先有合法闪触发。',spades)
        add('lightning_three_damage','黑桃2～9可使闪电命中3点雷伤；须实际存在闪电判定，不能直接造成伤害。',
            [c for c in spades if type(c.get('rank')) is int and 2<=c['rank']<=9])
    elif gid==ZHEN:
        add('qingguo_black_hand','黑色手牌可倾国当闪；黑色装备不在手牌时不能倾国。',
            [c for c in hand if c.get('suit') in {'club','spade'}])
    elif gid==SP:
        add('longdan_slash','杀类手牌是龙胆转闪、防御并触发冲阵的资源。',[c for c in hand if c['name'] in {'杀','火杀','雷杀'}])
        add('longdan_dodge','闪可龙胆转杀并触发冲阵，也能保留普通防御用途。',[c for c in hand if c['name']=='闪'])
    add('rescue_peach','桃可自回复或合法救援；按队友血线和接续前的威胁判断。',[c for c in hand if c['name']=='桃'])
    add('counterspell','无懈可保护关键锦囊效果或队友出牌阶段，不能反制杀或雷击。',[c for c in hand if c['name']=='无懈可击'])
    return groups

def key_resource_context(visible,candidates,dossiers):
    profiles=[];costs=[];actor=visible['actor'];own_profile=None
    for d in dossiers:
        pid=d['player']
        if pid not in visible['visible_hands']:continue
        p=visible['players'][pid];gid=d['general_id']
        # SP remains descriptive until its execution adapter is implemented.
        if not d.get('execution_supported') and gid!=SP:continue
        if gid==SP and d.get('source_sha256')!=SP_HASH:continue
        hand=visible['visible_hands'][pid];equipment=p.get('equipment',[])
        groups=resource_groups(gid,hand,equipment)
        row={'player':pid,'general_id':gid,'execution_supported':d['execution_supported'],
             'skills_temporarily_disabled':bool(p.get('turn_disabled_nonlocked')),
             'resources':groups}
        if gid==JIAO:
            row['leiji_control_bundle_available']=all(g['count'] for g in groups if g['resource'] in {'leiji_trigger','leiji_two_damage'})
            row['lightning_judgments']=[{'player':x,'relation':'ally' if x in visible['team'] else 'enemy'}
                for x,q in visible['players'].items() if q['alive'] and any(c['name']=='闪电' for c in q.get('judgment',[]))]
            row['caution']='黑桃2～9用于我方闪电会使我方遭雷伤；保护我方要改成不命中的牌。八卦阵可能提供虚拟闪，但须判红且不被无视，不能当确定闪。'
        if gid==SP:row['caution']='冲阵只在发动龙胆转换手牌时触发，普通直接用杀或闪不触发；对方无手牌无牌可拿，敌方取得的手牌牌名未知。未实现时只说明保牌用途，不承诺转换候选存在。'
        profiles.append(row)
        if pid==actor:own_profile=row
    if own_profile:
        gid=own_profile['general_id'];hand=visible['visible_hands'][actor];equipment=visible['players'][actor].get('equipment',[])
        from .equipment import EQUIPMENT
        for a in candidates:
            uids=set(a.get('subcards') or ([a['card_uid']] if a.get('card_uid') else []))
            projection='after_known_costs'
            selecting=visible['response_window'].get('equipment_choice')=='zhiheng_select'
            if selecting:
                selected=set(visible['response_window'].get('selected_cards',[]))
                if a.get('selected_uid'):
                    selected.symmetric_difference_update({a['selected_uid']});uids=selected
                elif a.get('option')=='confirm':uids=selected
                projection='if_selected_costs_confirmed'
            if a.get('context',{}).get('operation')=='discard_card':
                uids.update(a['context'].get('selected_cards',[]))
            is_cost=(a['type'] in {'use_card','play_card','recast_card','activate_skill','activate_equipment'}
                or a.get('context',{}).get('operation')=='discard_card'
                or (a['type']=='choose_cards' and visible['response_window'].get('trick_choice')=='fire_pay'))
            is_cost=is_cost or (selecting and a.get('type') in {'choose_cards','choose_option'})
            if not is_cost or not uids:continue
            removed=(set(c['uid'] for c in hand+equipment)&uids)
            if not removed:continue
            remaining_hand=[c for c in hand if c['uid'] not in removed]
            remaining_equipment=[c for c in equipment if c['uid'] not in removed]
            name=a.get('effective_card_name')
            if a['type']=='use_card' and name in EQUIPMENT:
                from .equipment import slot
                remaining_equipment=[c for c in remaining_equipment if slot(c['name'])!=slot(name)]
                remaining_equipment += [c for c in hand if c['uid'] in removed]
            if a.get('source_skill')==JIAO+'.skill_2' and visible['response_window'].get('judge_card'):
                remaining_hand.append(visible['response_window']['judge_card'])
            after={g['resource']:g for g in resource_groups(gid,remaining_hand,remaining_equipment)}
            changed=[{'resource':g['resource'],'before':g['count'],'after':after[g['resource']]['count'],
                      'last_resource_removed':bool(g['count'] and not after[g['resource']]['count'])}
                     for g in own_profile['resources'] if g['count']!=after[g['resource']]['count']]
            if changed:costs.append({'candidate_id':a['candidate_id'],'projection':projection,'resource_changes':changed})
    return {'visible_player_resources':profiles,'candidate_opportunity_costs':costs,
        'instructions':'这是部分已核对技能的用途和已知资源变化，不是全库资源名单、固定评分或禁止动作。其他角色也须结合skill_dossiers原文推导关键牌与组合，未实现技能不能当合法候选。比较使用、留存和换牌；同一张牌跨多个用途只算一张实体牌。新牌未知，不假设补回关键牌。缺失资源不等于未来必输，保留也不保证触发。可靠终局、必要救命和更高团队收益可优先消耗关键牌；消耗最后资源时在简短理由中解释当前收益与风险。按敌方可能拆顺、禁闪、无视防具和回合顺序重新核对。'}
