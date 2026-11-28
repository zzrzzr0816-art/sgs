"""Source-pinned equipment synergies: inference, never executable skill rules."""
from copy import deepcopy

PROFILES = {
    'myriad.刘焉': {
        'source_sha256': 'fe04f1195b2e6ec2708e0a5db626ce68fb07640aa92f1f70d0f89b56905f0f6b',
        'priority_resources': ['丈八蛇矛', '方块立牧材料', '可消耗的基本牌', '防御与救援'],
        'analysis': [
            '丈八可消耗两张手牌当杀；支付后在指定目标时没有基本牌，才可图射摸实际目标数的牌。单目标两牌换杀再摸一牌，净手牌减少一，不是无限净增牌。',
            '持续出杀还须立牧判定区有牌等次数条件；丈八与诸葛连弩占同一武器栏，不能同时享受两把武器。',
            '检查剩余基本牌是否能耗尽，以及新摸基本牌是否打断图射；决斗或南蛮中打出杀不能直接当作使用非装备牌指定目标触发图射。',
            '方块可启动立牧，但乐不思蜀对自己的后续判定风险、材料机会成本与当前判定区状态必须核对。整手刷新会失去丈八，不能因缺少理想材料就机械刷掉。'
        ]},
    'annual.徐盛': {
        'source_sha256': '49840a5834a7ad5481f16d503de67c7bc413e1eb572aa7677498f362c6381e59',
        'priority_resources': ['古锭刀', '杀', '酒', '距离与防御'],
        'analysis': [
            '破军合法扣牌数量至多为目标当前体力，须实际扣空其手牌才可能触发古锭刀。扣牌回合结束归还，不算永久拆除。',
            '普通徐盛破军没有伤害加一；普通杀命中且伤害时目标无手牌，古锭刀合计二伤，酒杀合计三伤。',
            '目标手牌未知不能保证扣空；无手牌仍可能有八卦、防伤、转移或救援，不能保证一刀击杀。'
        ]},
    'boundary.界徐盛': {
        'source_sha256': '3b3457e174252f65471905227e1ffbb164b1b82948ac3ccd72236981ebd0c7c1',
        'priority_resources': ['古锭刀', '杀', '酒', '自身装备与防御'],
        'analysis': [
            '破军扣牌预算至多目标当前体力，须比较扣空手牌与压低装备数量的分配；不能用同一扣牌预算同时虚构两个已满足条件。扣牌回合结束归还。',
            '伤害时目标无手牌才有古锭加一；界破军另要求目标手牌数与装备数分别均不大于自己，须按付出杀、酒之后的实际数量检查。',
            '普通杀命中且古锭与界破军条件同时满足为三伤，加酒为四伤；这是条件性伤害，不是保证命中或保证秒杀。额外增减伤另行结算。',
            '起手古锭、杀、酒是爆发候选，但须比较出手座次、距离、队友拆顺、防御缺口与敌方技能反制；不可只按伤害数字刷牌。'
        ]}
}

def hand_combo_hints(entry):
    profile = PROFILES.get(entry['general_id'])
    if not profile or entry.get('source_sha256') != profile['source_sha256']:
        return None
    return dict(evidence='local_source_strategy_inference', execution_supported=entry.get('execution_supported', False), **deepcopy(profile))
