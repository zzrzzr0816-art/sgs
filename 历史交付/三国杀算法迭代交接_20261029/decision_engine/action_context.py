"""Describe resource exchanges using visible facts, without ranking legal choices."""
def exchange_context(visible,candidates):
    actor=visible['actor'];team=visible['team'];window=visible['response_window']
    cards={c['uid']:c for h in visible['visible_hands'].values() for c in h}
    cards.update({c['uid']:c for p in visible['players'].values() for zone in ('equipment','judgment') for c in p.get(zone,[])})
    def side(pid):return '自己' if pid==actor else '队友' if pid in team else '敌方'
    rows=[]
    for a in candidates:
        targets=a.get('targets',[])
        if window.get('active') and not targets and window.get('target'):targets=[window['target']]
        uids=a.get('subcards') or ([a['card_uid']] if a.get('card_uid') else [])
        row={'candidate_id':a['candidate_id'],'actor':actor,
             'affected_players':[{'id':p,'relation':side(p)} for p in targets],
             'paid_cards':[{'uid':uid,'name':cards[uid]['name']} for uid in uids if uid in cards],
             'resource_exchange':[]}
        facts=row['resource_exchange'];name=a.get('effective_card_name');skill=a.get('source_skill')
        if window.get('trick_choice')=='fire_show':
            facts.append('仅展示手牌，不弃置展示牌；随后火攻使用者选择是否支付同花色手牌。')
        elif window.get('trick_choice')=='fire_pay':
            row['damage_recipient']=window['target'];row['damage_recipient_relation']=side(window['target'])
            facts.append('放弃不造成伤害；支付一张同花色手牌才对原火攻目标造成火伤，目标不会因进入选牌窗口而改变。')
        elif skill=='standard.sun_quan.skill_1':
            facts.append('制衡弃所选牌后等量摸牌；换牌不净增牌数，装备成本还可能改变防御或触发失去装备效果。')
        elif skill=='standard.huang_gai.skill_1':
            facts.append('苦肉先失去一血，存活才摸两张；濒死先求救。两张新牌未知，血线和后续可利用资源决定是否值得。')
        elif skill=='annual.陈宫.skill_1' and len(a.get('targets',[]))==2:
            from .rules import distance
            from .equipment import attack_range
            recipient,victim=a['targets'];d=distance(visible,recipient,victim);r=attack_range(visible,recipient)
            row['mingce_branches']={'recipient':recipient,'attack_target':victim,'distance':d,'attack_range':r,
                                    'virtual_slash_option_available':d<=r,'draw_option':1}
            facts.append('交出杀或装备给受益者，受益者决定额外虚拟杀或摸一；给出的实体牌仍留在受益者区域，不作为额外杀成本。虚拟杀仍检查实际距离，超范围时只有摸一可选。')
        elif skill=='annual.曹冲.skill_2' and a['type']=='activate_skill':
            row['damage_recipient']=actor;row['damage_recipient_relation']='自己'
            row['protected_player']=window.get('target');row['transferred_damage']=window.get('pending_damage')
            facts.append('仁心弃一张牌，把整次待结算伤害转给自己，原目标本次不受伤；不是回血或抵消伤害。自己可能濒死，须先算救援，再算未失效的称象收益；每轮仅一次。')
        elif a['type']=='recast_card':facts.append('弃一张铁索摸一张未知牌，不净增牌数；可观察新牌再规划。')
        elif name=='顺手牵羊':facts.append('消耗顺手，生效获得目标区域一张牌，目标同时少一张；取得手牌可能削弱其闪/救援，但牌名未知。')
        elif name=='过河拆桥':facts.append('消耗拆，生效令目标区域少一张牌；可破坏防御或解除判定区控制，隐藏手牌牌名未知。')
        elif name=='无中生有':facts.append('消耗无中，生效摸两张未知牌，手牌净增一张；摸完再根据新牌规划，不预知摸牌。')
        elif name=='火攻':
            row['damage_recipient']=targets[0];row['damage_recipient_relation']=side(targets[0])
            facts.append('先消耗火攻；目标展示牌后，自己还需弃同花色手牌才能对该目标造成火伤。展示不减少目标手牌。')
        elif name in {'杀','火杀','雷杀'}:facts.append('支付杀或虚拟杀成本，目标可能响应或有防具；酒增伤只用于下一张杀，不能把预期命中当确定收益。')
        elif a['type'] in {'choose_cards','choose_option'} and window.get('trick_choice')=='zone_pick':
            facts.append('取敌方手牌只选随机隐藏牌；公开装备/判定牌可明确选择，取牌后再判断下一步。')
        if skill in {'limited.谋刘赪.skill_1','limited.谋刘赪.skill_2'} and a.get('virtual'):
            facts.append('此技能牌不消耗实体手牌；每个角色目标仍增加一枚椎，结算结束满两枚仍触发对应技能。')
            if name=='杀':facts.append('莺舞杀使用时忽略次数上限，但自己的出牌阶段仍把杀次数加一；之后普通杀能否使用需重新核对次数。')
        if name in {'过河拆桥','顺手牵羊'}:
            for p in a.get('targets',[]):
                if p in team and any(c['name']=='乐不思蜀' for c in visible['players'][p].get('judgment',[])):
                    facts.append('目标是我方且判定区有乐不思蜀：可在后续合法选牌窗口选择解除，通常优先保护其出牌阶段的团队转化收益，不能只记作少一张牌。')
        if window.get('trick_choice')=='zone_pick' and a.get('selected_uid') in cards:
            selected=cards[a['selected_uid']]
            if selected['name']=='乐不思蜀' and window.get('target') in team:
                facts.append('此选择移除我方乐不思蜀，保护尚未跳过的出牌阶段；已有跳过结果不会被恢复。')
        rows.append(row)
    return rows
