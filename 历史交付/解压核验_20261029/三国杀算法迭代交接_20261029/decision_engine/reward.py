"""Victory objectives and settled public outcome accounting, not learned Q values."""
from copy import deepcopy

REWARD_CONTRACT={
    'version':'team-victory/1',
    'terminal_reward':{'team_win':1,'team_loss':-1,'ongoing':0},
    'priority_order':[
        {'tier':1,'objective':'团队最终获胜','meaning':'敌方两人均确认死亡且我方至少一人存活；我方全灭为失败。终局结果不可被摸牌/伤害抵消。'},
        {'tier':2,'objective':'敌方减员与我方保全','meaning':'击杀减少敌方后续行动和救援；须扣除我方死亡、核心暴露与被反杀风险，不能为减员葬送获胜机会。'},
        {'tier':3,'objective':'推进胜利的过程收益','meaning':'伤害、净牌差、有效过牌、回复、救援、控制、装备、距离与队友接续，按当下能否兑现判断；不规定伤害一定高于摸牌，也不做固定血牌兑换。'}],
    'accounting_rules':[
        'ongoing=0仅表示尚无终局信号，不表示摸牌/伤害无价值；过程收益按层级和局势比较，不加进终局奖励。',
        '濒死/体力<=0不等于死亡；救援结算完并确认alive=false才计减员。',
        '毛摸牌与净手牌变化分开；制衡弃n摸n、铁索重铸不计净增n或1；队内递牌是内部转移。',
        '牌差包括减少敌方资源，但要扣己方消耗；装备替换、解除判定和关键牌价值需单独说明。',
        '伤害、减员和终局有因果重叠，不累加成能刷高的统一总分；过程指标不能超过终局奖励。',
        '受伤触发摸牌/回血也要记自己掉血、救援牌与行动时机；自伤不是无成本收益。',
        '未发生的结果是模型预测，命中、救援、反制分支分别写，不伪装成已结算奖励或胜率。',
        '若暂时不能赢，比较哪条路线让下一次击杀或团队存活更可靠；并非每一步都要直接攻击。'],
    'learning_status':'这是提示、结构化目标与结算审计；尚未用奖励训练/微调模型，也没有经对局校准的Q值或胜率。'}

def reward_contract():return deepcopy(REWARD_CONTRACT)

def public_snapshot(state):
    """Do not read hand identities, deck, histories or private intents."""
    return {pid:{'alive':p['alive'],'hp':p['hp'],'hand_count':p.get('hand_count'),
        'equipment_count':len(p.get('equipment',[]))} for pid,p in state['players'].items()}

def settled_reward(before,after,team,events=()):
    if set(before)!=set(after) or not set(team)<=set(after) or not team:raise ValueError('invalid_reward_players')
    enemy=[p for p in after if p not in team]
    ours=[p for p in team if after[p]['alive']];theirs=[p for p in enemy if after[p]['alive']]
    # An impossible double-elimination requires the executor's winner; do not invent a tie rule.
    outcome='unresolved' if not ours and not theirs else 'team_loss' if not ours else 'team_win' if not theirs else 'ongoing'
    def deaths(group):return [p for p in group if before[p]['alive'] and not after[p]['alive']]
    def total(snapshot,group,key):
        values=[snapshot[p].get(key) for p in group if snapshot[p]['alive']]
        return None if any(v is None for v in values) else sum(values)
    def delta(group,key):
        a=total(after,group,key);b=total(before,group,key)
        return None if a is None or b is None else a-b
    facts={side:{'damage_taken':0,'hp_lost':0,'hp_recovered':0,'gross_drawn':0} for side in ('our_team','enemy_team')}
    keys={'damage_after':'damage_taken','hp_lost':'hp_lost','hp_recovered':'hp_recovered','cards_drawn':'gross_drawn'}
    for e in events:
        kind=e.get('timing_id');pid=e.get('actor') if kind=='cards_drawn' else e.get('target')
        if kind not in keys or pid not in after:continue
        value=len(e.get('card_uids',[])) if kind=='cards_drawn' else e.get('amount',0)
        facts['our_team' if pid in team else 'enemy_team'][keys[kind]]+=value
    return {'outcome':outcome,'terminal_reward':REWARD_CONTRACT['terminal_reward'].get(outcome),
        'enemy_eliminated':deaths(enemy),'our_eliminated':deaths(team),
        'net_public_resources':{side:{'hp_delta':delta(group,'hp'),'hand_delta':delta(group,'hand_count'),
            'equipment_delta':delta(group,'equipment_count')} for side,group in (('our_team',team),('enemy_team',enemy))},
        'events':facts,'note':'终局奖励独立；过程指标不相加成总分。仅记录此次实际结算，未结算救援不计击杀。死亡的血牌清除会体现在资源变化中，不另叠加死亡奖励。'}
