"""LLM boundary for the unified world: observations in, canonical actions out."""
from copy import deepcopy
import json
import time
from .model_policy import AIError
from world_model.action_context import action_facts

SYSTEM = '''你是三国杀2v2玩家，以己方团队获胜为目标。只根据可见状态和给定合法动作选择。
card_rules中的contract是当前模式规则。target_roles明确目标职责，不得交换响应者、受害者和费用支付者。
fact_tables集中提供可见卡牌属性及目标状态；observation各区域里的UID和候选selected_cards.card_ref引用这些牌，targets里的玩家ID引用fact_tables.players。省略的候选字段使用candidate_fact_defaults；属性传导角色见fact_tables.living_chained_players。
优先可靠结束对局，避免无收益的己方死亡；考虑装备防御、属性传导、技能转化、次数限制和回血。
identity和seat_layout明确给出自己、队友、敌人；player_id和team_id固定，seat随换座变化。同名武将不是同一玩家，不能靠座号推断阵营。
敌方手牌只知道公开数量；数量为0可确定没有手牌。己方与队友手牌按模式可见。
候选动作是当前世界的唯一合法动作集合，不能发明动作。卡牌规则和角色模型用于解释效果。
技能按event_branches逐分支读取：节点、是否可拒绝、条件/成本/效果的IR位置独立绑定；顶层timing是汇总，不能把内部监听节点当成主动发动入口。resolution_links引用通用后续结算流程。
角色card_needs是代码化技能用牌依赖，供递牌和保留牌判断；不是发动许可或必须递牌命令。区分转化材料、响应/触发牌、判定配合和条件性装备联动，结合当前合法动作及防御需求判断。
每个候选的rule_facts是已知规则事实；targets中的relation为准。NOT_RESOLVED表示尚未结算，不代表命中或收益。没有横置角色就没有属性传导；不要把条件效果说成确定收益。
play_value提供结构化策略估算，points是启发式比较分而非规则或命中概率；优先实际获胜、生存，再比较团队净收益与保留资源。score=null的动作仍合法，必须结合完整IR评估，不能直接排除。酒杀followup_action_reference只表示条件路线，结算后重新选择；不得将未来摸牌或条件伤害视为已经兑现。
reason_short必须描述所选candidate_id的实际目标和牌；技能成本以当前窗口card_selection_costs及技能IR为准，不要臆造弃牌成本。
只输出JSON：{"candidate_id":"A000","reason_short":"一句中文说明选择原因"}。不输出长推理或动作对象。'''


def packet(observation, actions):
    if not actions:
        raise AIError('no_legal_actions')
    # Authoring text/provenance stay on disk. All 43 current rule contracts remain.
    from world_model.card_models import registry
    from .context_projection import project
    rules=[]
    for name,r in registry().items():
        contract={k:deepcopy(v) for k,v in r.items() if k not in ('executor','virtual_template_id')}
        rules.append({'name':name,'contract':contract})
    data=project(observation,actions,rules)
    from world_model.lifecycle_contracts import FLOWS
    from world_model.card_models import model_bundle
    lifecycles=deepcopy(model_bundle()['lifecycles'])
    data['world_flows']=deepcopy(FLOWS)
    data['card_lifecycles']=lifecycles
    data['virtual_card_policy']={'same_rule_as_name':True,'suit':'NONE_UNLESS_SOURCE_OVERRIDES',
        'rank':'UNRESOLVED_UNLESS_SOURCE_OVERRIDES','material_color':'SAME_RED_OR_BLACK_RETAINS_MIXED_IS_COLORLESS',
        'no_material_color':None,'requires_source_permission':True,'cost_cards_are_subcards':False,
        'equipment_execution':'UNSUPPORTED_PERSISTENT_CARRIER','delayed_execution':'REQUIRES_ONE_PHYSICAL_CARRIER'}
    value = None
    if (observation.get('phase', {}).get('phase') == 'PLAY'
            and not observation.get('decision_window') and not observation.get('response_windows')
            and not observation.get('dying') and any(a['type'] == 'END_PLAY_PHASE' for a in actions)):
        from .play_policy import evaluate_play
        value = evaluate_play(observation, actions)
    elif observation.get('viewer') in observation.get('players', {}):
        from .play_interactions import evaluate_interactions
        from .play_policy import WEIGHTS
        value = evaluate_interactions(observation, actions, WEIGHTS)
    if value is not None:
        aliases = {a['action_id']: f'A{i:03d}' for i, a in enumerate(actions)}
        for row in value['candidates']:
            row['candidate_id'] = aliases[row['action_id']]
            row.pop('facts')  # Same identities and facts already in the complete candidate table.
        data['play_value'] = value
    return data


class WorldModelAgent:
    def __init__(self, provider, mode='fast',max_output_tokens=512):
        if mode not in ('fast', 'low'):
            raise AIError('unsupported_world_runtime_mode')
        self.provider, self.mode = provider, mode
        self.max_output_tokens=max_output_tokens
        self.last_result = {}

    def choose(self, observation, actions):
        started = time.perf_counter()
        data = packet(observation, actions)
        messages = [{'role':'system','content':SYSTEM},
                    {'role':'user','content':json.dumps(data,ensure_ascii=False,separators=(',',':'))}]
        result = self.provider.complete(messages, max_output_tokens=self.max_output_tokens, reasoning=self.mode == 'low')
        if not isinstance(result,dict) or not isinstance(result.get('candidate_id'),str):
            raise AIError('invalid_action_schema')
        ids = {f'A{i:03d}':a for i,a in enumerate(actions)}
        if result['candidate_id'] not in ids:
            raise AIError('candidate_not_legal')
        self.last_result = {'candidate_id':result['candidate_id'],
                            'action_id':ids[result['candidate_id']].get('action_id'),
                            'selected_rule_facts':action_facts(observation,ids[result['candidate_id']]),
                            'reason_short':str(result.get('reason_short',''))[:500],
                            'reason_verified':False,
                            'input_to_action_ms':round((time.perf_counter()-started)*1000,2),
                            'provider':deepcopy(self.provider.last_metadata)}
        return deepcopy(ids[result['candidate_id']])
